"""Point submissions: members post a filled-in template with a
screenshot in a submission channel; the bot checks it and either tells the member what to fix (early stop) or
sends it to the Staff approvals channel with Approve / Deny buttons. Approved points go to Point Submissions.
Everything the bot says to the member goes into a thread on the post (replies looked clunky).

Some submissions are denied automatically without Staff (kill-count combat achievements).

The review message keeps what's needed for the decision in its (invisible) embed link, so the buttons
keep working after a restart. A review nobody decided on for 2 days is posted again (hourly check)."""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

import discord
from discord.ext import tasks

from . import point_logic as pl
from . import weekly_logic as wl
from .combat_achievements import CaListUnavailable, CombatAchievements
from .config import Config, has_staff_role
from .hiscores import Hiscores, HiscoresUnavailable, PlayerNotFound
from .prices import Prices, PriceUnavailable
from .names import display_name, normalize
from .sheets import Sheet
from . import naming

log = logging.getLogger("clanbot.points")

STATE_URL = naming.state_url("points")  # fake address; only used to store the review's state
# test mode (TEST_SUBMISSIONS=on): the bot's own posts that act as a member or as a Staff click
TEST_AS = re.compile(r"^🧪 test as:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
TEST_DECISION = re.compile(r"^🧪 test (approve|deny) (\d+)\s*(.*)$", re.IGNORECASE | re.DOTALL)
TEST_REPOST = "🧪 test repost"
TEST_DROP = re.compile(r"^🧪 test drop (\d+) (.+)$", re.IGNORECASE)  # test mode: Staff choose a BoTW drop
DROP_MENUS = 4  # BoTW drop lists per review (one per boss, 25 drops each); the buttons take the fifth row
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
DUPLICATE_DAYS = 30         # how far back the "possible duplicate" check looks
SCREENSHOT_WAIT = 60        # seconds to wait for a screenshot posted separately after the form
SCREENSHOT_WINDOW = timedelta(minutes=10)
REPOST_AFTER = timedelta(days=2)  # an open review is posted again at the bottom of the channel
# under every automatic denial
MISTAKE_NOTE = "If you think the bot made a mistake by denying this, reach out to Staff."

FORM_TITLES = {pl.LOOT: "Loot submission", pl.KIT_DUST: "Kit/Dust submission", pl.CA: "Combat Achievement",
               pl.LEARNER: "Learner submission", pl.BOTW: "Boss of the Week"}
ROLE_LINES = {"receiver": "Drop receiver", "split": "Split", "member": "Members", "teacher": "Teachers",
              "team": "Team (half)"}


_BACKGROUND: set[asyncio.Task] = set()  # running background tasks (kept so they aren't garbage-collected)


def background(coro) -> asyncio.Task:
    """Run a coroutine in the background (e.g. the rank check after points) without waiting for it."""
    task = asyncio.create_task(coro)
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
    return task


def only(discord_id: str) -> discord.AllowedMentions:
    """Pings allowed in a message that repeats a member's own text: only that member, nobody else, no roles."""
    return discord.AllowedMentions(everyone=False, roles=False,
                                   users=[discord.Object(int(discord_id))] if str(discord_id).isdigit() else False)


def now_text() -> str:
    """Date and time (UTC) as written in the date column of Point Submissions."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def encode_state(message: discord.Message, submitter: str, calc: pl.Calculation) -> str:
    """Everything the Approve / Deny buttons need, packed into the review's invisible embed link: the post
    (channel c, message m), submitter s, form f, point type t, awards a (id:role), points p (role=amount)
    and the summary r."""
    return state_url({"c": message.channel.id, "m": message.id, "s": submitter, "f": calc.form,
                      "t": calc.point_type, "awards": [(a.person.discord_id, a.role) for a in calc.awards],
                      "amounts": calc.amounts, "r": calc.summary, "w": calc.week, "o": calc.wrote})


def state_url(state: dict) -> str:
    """The review's invisible link from a state (as decode_state gives it back); "w" is the Boss of the Week
    week the drop counts for."""
    raw = {"c": state["c"], "m": state["m"], "s": state["s"], "f": state["f"], "t": state["t"],
           "a": ",".join(f"{person}:{role}" for person, role in state["awards"]),
           "p": ",".join(f"{role}={amount}" for role, amount in state["amounts"].items()),
           "r": state["r"][:300]}
    for key in ("w", "o"):  # o: the Loot field as the member wrote it (loot and BoTW)
        if state.get(key):
            raw[key] = state[key][:200]
    return f"{STATE_URL}?{urlencode(raw)}"


def decode_state(url: str | None) -> dict | None:
    """Read back what encode_state stored; None if the message isn't a points review."""
    if not url or not url.startswith(STATE_URL + "?"):
        return None
    raw = dict(parse_qsl(urlsplit(url).query))
    raw["awards"] = [tuple(a.split(":", 1)) for a in raw.get("a", "").split(",") if ":" in a]
    raw["amounts"] = {k: round(float(v)) for k, v in (p.split("=", 1) for p in raw.get("p", "").split(",")
                                                      if "=" in p)}
    return raw


class Points:
    """The point submissions: watches the submission channels, sends checked submissions to Staff and
    handles their Approve / Deny decisions."""

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, hiscores: Hiscores, prices: Prices,
                 combat_achievements: CombatAchievements):
        self.client = client
        self.config = config
        self.sheet = sheet
        self.hiscores = hiscores                        # learner kc check
        self.after_points = None                        # ranks.py: automatic rank check after an approval
        self.prices = prices                            # loot price check
        self.combat_achievements = combat_achievements  # kill-count CA check
        self._deciding = asyncio.Lock()  # two Staff clicking at once must not write the points twice
        self._processing: set[int] = set()  # submission posts being checked right now
        # every hour: reviews nobody handled for 2 days are posted again (started by the bot at start-up)
        self.repost_loop = tasks.loop(hours=1)(self.repost_open_reviews)
        self.repost_loop.before_loop(self.client.wait_until_ready)

    def register_views(self):
        """At start-up: the Approve / Deny buttons of older reviews and the template buttons keep working."""
        self.client.add_view(ReviewView(self, register=True))
        self.client.add_view(TemplateView(list(pl.TEMPLATES) + ["rank"]))

    async def repost_open_reviews(self, older_than: timedelta = REPOST_AFTER) -> int:
        """Reviews nobody handled for 2 days are posted again as a new message; the old one is deleted.
        Runs every hour, so an open review comes back to the bottom of the approvals channel where Staff see it."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            return 0
        before = datetime.now(timezone.utc) - older_than
        # the bot's own review messages that still have buttons (= not decided yet), the 500 newest before the cut-off
        # (oldest_first would read from the channel's very first message), oldest of them first
        try:
            old = [m async for m in channel.history(limit=500, before=before)
                   if m.author.id == self.client.user.id and m.components and m.embeds
                   and decode_state(m.embeds[0].url) is not None][::-1]
        except discord.HTTPException:
            log.exception("Open reviews not read; tried again in an hour")
            return 0
        count = 0
        for review in old:
            try:
                count += await self._repost(channel, review)
            except Exception:  # one review that fails doesn't stop the hourly loop
                log.exception("Open review %s not posted again", review.id)
        if count:
            log.info("Posted %d open points review(s) again", count)
        return count

    async def _repost(self, channel: discord.TextChannel, review: discord.Message) -> int:
        """Post one open review again at the bottom and delete the old one; 1 if done."""
        async with self._deciding:  # not while a Staff member is deciding on it
            try:
                review = await channel.fetch_message(review.id)
            except discord.NotFound:
                return 0
            if not review.components:
                return 0  # decided in the meantime
            embed = review.embeds[0]
            state = decode_state(embed.url)
            source = await self._source(state)
            if source:
                # image links from Discord expire: take the screenshot from the post again
                image, _ = await self._screenshot(source, state["s"])
                if image:
                    embed.set_image(url=image.url)
                embed.set_footer(text=f"Submitted {source.created_at:%Y-%m-%d}; posted again after "
                                      f"{REPOST_AFTER.days} days without a decision")
            await channel.send(embed=embed, view=await self.review_view(state))
            await review.delete()
            return 1

    def channel_forms(self) -> dict[int, list[str]]:
        """Submission channel -> its forms (for the pinned messages)."""
        on = self.config.on  # FEATURES_OFF: no pinned form in the channels of a part that is switched off
        found = {**({self.config.loot_channel_id: [pl.LOOT], self.config.community_channel_id: [pl.KIT_DUST, pl.CA],
                     self.config.learner_channel_id: [pl.LEARNER]} if on("points") else {}),
                 **({self.config.botw_channel_id: [pl.BOTW]} if on("weekly") else {}),
                 **({self.config.rankup_channel_id: ["rank"]} if on("ranks") else {})}
        return {channel: forms for channel, forms in found.items() if channel}

    async def pin_forms(self) -> list[str]:
        """At start-up: every submission channel has the bot's pinned message with its
        form(s) and copy buttons. An existing one is edited when a form changed, else left alone; a missing one is
        posted and pinned (needs the Pin Messages permission). Returns what was done, for the log."""
        done = []
        for channel_id, forms in self.channel_forms().items():
            channel = self.client.get_channel(channel_id)
            if channel is None:
                continue
            try:
                embed = forms_embed(forms)

                def mine(m: discord.Message) -> bool:
                    return m.author.id == self.client.user.id and bool(m.embeds) and m.embeds[0].title == PIN_TITLE
                pinned = next((m for m in await channel.pins() if mine(m)), None)
                if pinned is None:  # posted before but not pinned (e.g. the permission was missing): reuse it
                    pinned = next(iter([m async for m in channel.history(limit=100) if mine(m)]), None)
                if pinned is None:
                    pinned = await channel.send(embed=embed, view=TemplateView(forms))
                    done.append(f"#{channel.name}: posted")
                elif pinned.embeds[0].to_dict().get("fields") != embed.to_dict().get("fields"):
                    await pinned.edit(embed=embed, view=TemplateView(forms))
                    done.append(f"#{channel.name}: updated")
                if not pinned.pinned:
                    await pinned.pin(reason="The submission form(s) of this channel")
                    done.append(f"#{channel.name}: pinned")
            except discord.HTTPException as e:
                log.warning("Forms not pinned in #%s: %s", channel.name, e)
                done.append(f"#{channel.name}: not pinned ({e})")
        return done

    async def _week_scores(self, week: str, people: list[str], members: dict[str, dict]) -> list[str]:
        """After a Boss of the Week approval: each awarded member's BoTW score so far this week,
        with the threshold it reaches and the next one. Nothing when the sheet can't be read (the drop is saved)."""
        try:
            day = wl.parse_date(week)
            scores = wl.tally(await self.sheet.botw_entries(), day) if day else {}
            thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
        except Exception:
            log.exception("BoTW score for the approval message not read")
            return []
        return [wl.score_line(members.get(p, {}).get("rsn") or f"<@{p}>", scores.get(p, 0), thresholds)
                for p in dict.fromkeys(people)]

    async def week_drops(self, week: str) -> list[wl.Drop]:
        """The drop list of a Boss of the Week week (its first Wednesday as YYYY-MM-DD)."""
        found = wl.parse_weeks(await self.sheet.botw_weeks()).get(wl.parse_date(week))
        return wl.drops_of(found, wl.parse_drops(await self.sheet.botw_drops())) if found else []

    async def review_view(self, state: dict) -> "ReviewView":
        """The buttons (and for Boss of the Week the drop list, with the chosen drop selected) for a review."""
        if state["f"] != pl.BOTW:
            return ReviewView(self)
        return ReviewView(self, botw=True, drops=await self.week_drops(state.get("w", "")),
                          selected=drop_value_of(state["r"]))

    async def choose_drop(self, review: discord.Message, value: str) -> str | None:
        """Staff chose the drop in a BoTW review's list (members rarely use the exact wording): the
        review's points follow that drop (recipient all, team half). Edits the review; returns a message when it
        couldn't. Under the same lock as Approve / Deny, on a fresh copy, so it can't undo a decision."""
        async with self._deciding:
            try:
                review = await review.channel.fetch_message(review.id)
            except discord.NotFound:
                return "This review is gone."
            result = await self._drop_embed(review, value)
            if isinstance(result, str):
                return result
            await review.edit(embed=result, view=await self.review_view(decode_state(result.url)))
            return None

    async def _drop_embed(self, review: discord.Message, value: str) -> discord.Embed | str:
        embed = review.embeds[0]
        state = decode_state(embed.url)
        if state is None or state["f"] != pl.BOTW:
            return "This is not a Boss of the Week review."
        if any(f.name.startswith(("✅", "❌")) for f in embed.fields):
            return "Already handled by another Staff member."
        boss, _, item = value.partition("|")
        drop = next((d for d in await self.week_drops(state.get("w", "")) if d.boss == boss and d.item == item), None)
        if drop is None:
            return "That drop isn't on this week's list anymore."
        state["r"] = f"{drop.boss} · {drop.item}"
        state["amounts"] = {role: drop.points if role == "receiver" else wl.team_points(drop.points)
                            for role in state["amounts"]}
        embed.url = state_url(state)
        jump = f"https://discord.com/channels/{review.guild.id}/{state['c']}/{state['m']}"
        people = {state["s"], *(p for p, _ in state["awards"])}
        embed.description = review_description(state["r"], state["s"], jump, state["amounts"], state["awards"],
                                               state["t"], {p: display_name(review.guild, p) for p in people})
        return embed

    async def open_botw_reviews(self, week: str) -> list[tuple[str, str]]:
        """(link, "boss · item") of the Boss of the Week reviews of this week that nobody approved or denied yet
        (the weekly BoTW points wait until this is empty). It reads the review messages in the Staff approvals
        channel: a review of that week that still has its buttons is open."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            return []
        open_reviews = []
        async for m in channel.history(limit=1000):
            if m.author.id == self.client.user.id and m.components and m.embeds:
                state = decode_state(m.embeds[0].url)
                if state and state.get("f") == pl.BOTW and state.get("w") == week:
                    open_reviews.append((m.jump_url, state.get("r", "")))
        return open_reviews

    def form_of(self, channel_id: int) -> str | None:
        """Which submission channel this is (loot, community or learner), or None for any other channel."""
        form = {self.config.loot_channel_id: pl.LOOT, self.config.community_channel_id: "community",
                self.config.learner_channel_id: pl.LEARNER,
                self.config.botw_channel_id: pl.BOTW}.get(channel_id) if channel_id else None
        # FEATURES_OFF: posts in the channels of a part that is switched off are left alone
        return form if self.config.on("weekly" if form == pl.BOTW else "points") else None

    def is_staff(self, user) -> bool:
        return has_staff_role(user, self.config.staff_role_id)

    # ---------- new posts and edits ----------

    async def on_message(self, message: discord.Message, wait_for_screenshot: bool = True):
        """Every new message: a post in a submission channel that looks like a filled-in form is checked and
        sent to Staff (or the member is told what to fix). Test mode also handles the bot's test posts here.
        The start-up catch-up (catch_up.py) passes wait_for_screenshot=False: a later screenshot is already there."""
        # test mode: the bot's own posts in the approvals channel act as Staff clicks
        if self.config.test_submissions and message.author.id == self.client.user.id:
            if message.channel.id == self.config.points_review_channel_id:
                if message.content == TEST_REPOST:  # test mode: re-post all open reviews now
                    await message.delete()
                    await self.repost_open_reviews(timedelta(0))
                    return
                if (m := TEST_DROP.match(message.content)):  # test mode: choose a BoTW drop on a review
                    review = await message.channel.fetch_message(int(m.group(1)))
                    state = decode_state(review.embeds[0].url)
                    drop = next((d for d in await self.week_drops(state.get("w", ""))
                                 if normalize(d.item) == normalize(m.group(2))), None)
                    await self.choose_drop(review, f"{drop.boss}|{drop.item}" if drop else "|")
                    await message.delete()
                    return
                await self._test_decision(message)
                return
        kind = self.form_of(message.channel.id)
        if kind is None:
            return
        if message.type == discord.MessageType.thread_created:
            # Discord's "… started a thread" notice for a feedback thread: clutter in the submission channels
            if message.author.id == self.client.user.id:
                await message.delete()
            return
        submitter, text = await self._submitter(message)
        if submitter is None or not pl.has_form_fields(text, kind):
            return  # chat or a screenshot posted on its own: not a submission
        await self.back_from_break(submitter, message)
        await self.process(message, submitter, text, kind, wait_for_screenshot=wait_for_screenshot)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """A post in a submission channel was edited. Edits only count while the post has an error reply (not yet
        sent to Staff): then the post is checked again and, if it's fixed now, sent to Staff."""
        kind = self.form_of(payload.channel_id)
        if kind is None:
            return
        channel = self.client.get_channel(payload.channel_id)
        if channel is None:
            return
        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.NotFound:
            return
        reply = await self._open_error(message)
        if reply is None:
            await self.after_review_edit(message, kind)  # already with Staff
            return
        submitter, text = await self._submitter(message)
        if submitter is not None:
            await self.process(message, submitter, text, kind, reply)

    async def after_review_edit(self, message: discord.Message, kind: str) -> str:
        """A post edited after it went to Staff approvals. Already approved: the member is told
        in the post's thread that the edit changes nothing and to contact Staff (once, not on every edit). Boss of the
        Week and still open: the review follows the edit. Otherwise (other forms, denied) the edit is ignored."""
        if message.edited_at is None:  # not the member's edit: e.g. Discord adding a link preview
            return "not an edit"
        review = await self._review_of(message)
        if review is None:
            return "no review"
        if any(f.name == "✅ Approved" for f in review.embeds[0].fields):
            return await self._tell_already_approved(message)
        if kind == pl.BOTW and review.components:
            return await self.update_open_review(message, kind, review)
        return "ignored"

    async def _review_of(self, message: discord.Message) -> discord.Message | None:
        """The review in Staff approvals of a submission post (the newest 300 messages are searched)."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            return None
        async for m in channel.history(limit=300):
            state = decode_state(m.embeds[0].url) if m.author.id == self.client.user.id and m.embeds else None
            if state and state.get("m") == str(message.id) and state.get("c") == str(message.channel.id):
                return m
        return None

    async def _tell_already_approved(self, message: discord.Message) -> str:
        """The note in the thread of an approved post that was edited; not again while it's the bot's last message."""
        submitter, _ = await self._submitter(message)
        if submitter is None:
            return "not a submission"
        thread = await self.thread_for(message)
        async for last in thread.history(limit=10):
            if last.author.id == self.client.user.id:
                if last.content.startswith(EDITED_AFTER_APPROVAL):
                    return "already told"
                break
        await thread.send(f"{EDITED_AFTER_APPROVAL} <@{submitter}> You edited your post after Staff approved it, so "
                          "the edit doesn't change your points. If something needs to change, please contact Staff.",
                          allowed_mentions=only(submitter))
        return "member told"

    async def update_open_review(self, message: discord.Message, kind: str,
                                 review: discord.Message | None = None) -> str:
        """A Boss of the Week post edited after it went to Staff approvals, before anyone approved or denied it
        (e.g. people added under In attendance): the post is checked again and its review is
        rewritten with the new people and points. A drop Staff already chose in the list stays chosen. An edit that
        changes nothing (e.g. Discord adding a link preview) leaves the review alone; a decided review too.
        Returns what happened (for the log and the tests)."""
        review = review or await self._review_of(message)
        if review is None or not review.components:
            return "no open review"
        submitter, text = await self._submitter(message)
        if submitter is None:
            return "not a submission"
        try:
            calc = await self.calculate(message, submitter, text, kind)
        except (pl.WrongTemplate, pl.AutoDeny, pl.EarlyStop) as e:
            problem = str(e)[:900]
            calc = None
        async with self._deciding:  # not while Staff approve or deny it
            try:
                review = await review.channel.fetch_message(review.id)
            except discord.NotFound:
                return "review gone"
            old_embed = review.embeds[0]
            if not review.components or any(f.name.startswith(("✅", "❌")) for f in old_embed.fields):
                return "already decided"
            stamp = discord.utils.format_dt(datetime.now(timezone.utc), "R")
            if calc is None:  # the edit broke the form: tell Staff on the review, keep the points as they were
                embed = _with_edit_note(old_embed, f"The member edited the post {stamp}; it now has a problem: "
                                                   f"{problem}\nThe points above are from before the edit.")
                await review.edit(embed=embed)
                return "edit has a problem"
            old = decode_state(old_embed.url)
            await self._keep_chosen_drop(calc, old)
            calc.notes += await self._duplicate_notes(submitter, calc)
            new_url = encode_state(message, submitter, calc)
            if new_url == old_embed.url:
                return "nothing changed"
            people = {submitter, *(a.person.discord_id for a in calc.awards)}
            embed = review_embed(calc, submitter, message.jump_url,
                                 {p: display_name(message.guild, p) for p in people if p})
            embed.url = new_url
            image = self._images(message)
            if image:
                embed.set_image(url=image[0].url)
            elif old_embed.image and old_embed.image.url:
                embed.set_image(url=old_embed.image.url)
            embed = _with_edit_note(embed, f"Updated {stamp}: the member edited the post.")
            await review.edit(embed=embed, view=await self.review_view(decode_state(embed.url)))
            return "review updated"

    async def _keep_chosen_drop(self, calc: pl.Calculation, old: dict | None):
        """After an edit: when the bot doesn't recognise the drop but Staff had chosen one in the review's list,
        that choice stays (with its points for the receiver and half for the team)."""
        if calc.item or not old or drop_value_of(old.get("r", "")) == "" or old.get("w") != calc.week:
            return
        boss, _, item = old["r"].partition(" · ")
        drop = next((d for d in await self.week_drops(calc.week) if d.boss == boss and d.item == item), None)
        if drop is None:
            return
        calc.summary, calc.item = old["r"], drop.item
        calc.amounts = {role: drop.points if role == "receiver" else wl.team_points(drop.points)
                        for role in calc.amounts}
        calc.notes = [n for n in calc.notes if not n.startswith("❓")]

    async def back_from_break(self, submitter: str, message: discord.Message):
        """A member "on break" (told Staff they stopped playing for a while) who posts a submission is active again;
        Staff are told in Staff notifications. Runs before the post is checked, so it counts."""
        row = next((r for r in await self.sheet.members_cached() if r.get("discord_id") == submitter), None)
        if row is None or row.get("status") != "on break" or not self.config.sheet_writes:
            return
        await self.sheet.save_member(int(submitter), {"status": "active",
                                                      "status_date": datetime.now(timezone.utc).date().isoformat()})
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel:
            await channel.send(embed=discord.Embed(
                title="Back from a break", colour=discord.Colour.green(),
                description=f"**{row.get('rsn')}** (<@{submitter}>) posted a [submission]({message.jump_url}): "
                            "status **on break** → **active** in the sheet."),
                allowed_mentions=discord.AllowedMentions.none())

    async def _submitter(self, message: discord.Message) -> tuple[str | None, str]:
        """(discord id of the member who submits, text). Bot posts only count in test mode: as the member named on
        a "🧪 test as" line, or as the bot itself (then only the people named in the form get points)."""
        if not message.author.bot:
            return str(message.author.id), message.content
        if not (self.config.test_submissions and message.author.id == self.client.user.id):
            return None, ""
        m = TEST_AS.match(message.content)
        if not m:
            return str(message.author.id), message.content  # the bot submits itself; the form names the members
        row = pl.find_member(m.group(1).strip(), await self.sheet.members_cached())
        return (row["discord_id"] if row else "0"), message.content[m.end():].lstrip("\n")

    def _existing_thread(self, message: discord.Message) -> discord.Thread | None:
        # a thread started from a message has the message's id
        return message.thread or message.guild.get_thread(message.id)

    def thread_kind(self, channel_id: int) -> str:
        """What a submission channel's threads are called after."""
        return {self.config.loot_channel_id: "Loot", self.config.community_channel_id: "Community",
                self.config.learner_channel_id: "Learner", self.config.botw_channel_id: "Boss of the Week",
                self.config.rankup_channel_id: "Rank request"}.get(channel_id) or "Submission"

    async def thread_for(self, message: discord.Message) -> discord.Thread:
        """The feedback thread on a submission post, created the first time it's needed."""
        thread = self._existing_thread(message)
        if thread is None:
            try:
                thread = await message.guild.fetch_channel(message.id)  # not in the cache (archived)
            except (discord.NotFound, discord.Forbidden):
                name = pl.thread_name(self.thread_kind(message.channel.id), message.author.display_name,
                                      message.created_at.date().isoformat())
                thread = await message.create_thread(name=name, auto_archive_duration=1440)
        return thread

    async def _open_error(self, message: discord.Message) -> discord.Message | None:
        """The bot's "what to fix" message, while it's still the last thing the bot said in the thread."""
        thread = self._existing_thread(message)
        if thread is None:
            try:
                thread = await message.guild.fetch_channel(message.id)
            except (discord.NotFound, discord.Forbidden):
                return None
        async for reply in thread.history(limit=20):
            if reply.author.id == self.client.user.id:
                return reply if reply.content.startswith("❗") else None
        return None

    async def process(self, message: discord.Message, submitter: str, text: str, kind: str,
                      error_reply: discord.Message | None = None, wait_for_screenshot: bool = False):
        """Check one submission post (new or edited) and act on the result: automatic deny, "what to fix"
        message in the post's thread, or send it to Staff with the screenshot. A post is checked once at a time
        (two quick edits must not send it to Staff twice); an unexpected error is told to the member."""
        if message.id in self._processing:
            return
        self._processing.add(message.id)
        try:
            await self._process(message, submitter, text, kind, error_reply, wait_for_screenshot)
        except Exception:
            log.exception("Submission %s not processed", message.jump_url)
            try:
                await (await self.thread_for(message)).send(
                    f"⚠️ <@{submitter}> Something went wrong while checking your post. Staff can see it in the "
                    "bot's log; please ask a Staff member.", allowed_mentions=only(submitter))
            except discord.HTTPException:
                pass
        finally:
            self._processing.discard(message.id)

    async def _process(self, message: discord.Message, submitter: str, text: str, kind: str,
                       error_reply: discord.Message | None, wait_for_screenshot: bool):
        try:
            calc = await self.calculate(message, submitter, text, kind)
        except pl.WrongTemplate as e:
            # the template wasn't followed: ❌ and the right template(s) in the thread, with a button to copy them
            await message.add_reaction("❌")
            thread = await self.thread_for(message)
            await thread.send(f"❌ <@{submitter}> Not approved (automatic check): your post doesn't follow the "
                              "template.", embed=template_embed(str(e), e.forms), view=TemplateView(e.forms),
                              allowed_mentions=only(submitter))
            if error_reply:
                await error_reply.edit(content="Checked again after your edit: see below.")
            return
        except pl.AutoDeny as e:
            # denied without Staff: ❌ on the post and the reason in its thread (edits aren't checked again)
            await message.add_reaction("❌")
            thread = await self.thread_for(message)
            await thread.send(f"❌ <@{submitter}> Not approved (automatic check): {e}\n{MISTAKE_NOTE}",
                              allowed_mentions=only(submitter))
            if error_reply:
                await error_reply.edit(content="Checked again after your edit: see below.")
            return
        except pl.EarlyStop as e:
            # something to fix: one "❗" message in the thread, updated on every edit instead of a new one
            text = f"❗ <@{submitter}> {e}\nEdit your post to fix it; I'll check it again."
            if error_reply:
                await error_reply.edit(content=text)
            else:
                thread = await self.thread_for(message)
                await thread.send(text, allowed_mentions=only(submitter))
            return
        if error_reply:
            await error_reply.edit(content="✅ Fixed: sent to Staff for review.")
        if wait_for_screenshot and not self._images(message):
            await asyncio.sleep(SCREENSHOT_WAIT)  # members sometimes post the screenshot right after the form
        image, _ = await self._screenshot(message, submitter)
        if image is None:
            calc.notes.append("⚠️ No screenshot found in the post or a separate post: check with the member.")
        await self.send_to_review(message, submitter, calc, image)

    @staticmethod
    def _images(message: discord.Message) -> list[discord.Attachment]:
        """The image attachments of a message (the screenshots)."""
        return [a for a in message.attachments if a.filename.lower().endswith(IMAGE_EXTENSIONS)]

    async def _screenshot(self, message: discord.Message,
                          submitter: str) -> tuple[discord.Attachment | None, discord.Message | None]:
        """The post's own image, or one the same member posted in the channel within 10 minutes."""
        if self._images(message):
            return self._images(message)[0], message
        # otherwise the closest image post of the same member, up to 15 messages before or after
        nearby = [m async for m in message.channel.history(limit=15, before=message)]
        nearby += [m async for m in message.channel.history(limit=15, after=message)]
        nearby.sort(key=lambda m: abs(m.created_at - message.created_at))
        for other in nearby:
            if abs(other.created_at - message.created_at) > SCREENSHOT_WINDOW or not self._images(other):
                continue
            if (await self._submitter(other))[0] == submitter:
                return self._images(other)[0], other
        return None, None

    async def calculate(self, message: discord.Message, submitter: str, text: str, kind: str) -> pl.Calculation:
        """Read the form and calculate the points (point_logic), plus the extra checks for Staff: GE price for
        loot, hiscores kc for learners, the Wiki list for combat achievements. Raises EarlyStop or AutoDeny."""
        members = await self.sheet.members_cached()
        me = next((r for r in members if r.get("discord_id") == submitter), None)
        if me is None and submitter != str(self.client.user.id):  # test mode: the bot may submit for the members
            raise pl.EarlyStop("You're not registered as a clan member, so I can't give points.")
        # the Point Rules tab overrides the defaults
        rules = {**pl.DEFAULT_RULES, **await self.sheet.point_rules()}
        form = kind if kind != "community" else pl.community_form(text)  # the community channel has two forms
        try:
            if form == pl.LOOT:
                calc = pl.calc_loot(text, members, submitter, rules)
            elif form == pl.LEARNER:
                calc = pl.calc_learner(text, members, submitter, rules,
                                       await self.sheet.learner_caps() or pl.DEFAULT_CAPS)
            elif form == pl.BOTW:
                # the week and the drop's BoTW points come from the BoTW Weeks and BoTW Drops tabs
                calc = pl.calc_botw(text, members, submitter, message.created_at,
                                    wl.parse_weeks(await self.sheet.botw_weeks()),
                                    wl.parse_drops(await self.sheet.botw_drops()))
            else:
                calc = (pl.calc_ca if form == pl.CA else pl.calc_kit_dust)(text, members, submitter, rules)
        except pl.WrongTemplate as e:
            e.forms = e.forms or [form]  # a field is missing: send this form's template
            raise
        if form == pl.LOOT:
            calc.notes.append(await self._price_note(calc))
        elif form == pl.LEARNER:
            calc.notes += await self._learner_kc_notes(calc)
        elif form == pl.CA:
            calc.notes += await self._ca_notes(calc)  # may deny a kill-count CA right away
        if not calc.awards:
            raise pl.EarlyStop("None of the people in this submission is an active clan member.")
        return calc

    async def _price_note(self, calc: pl.Calculation) -> str:
        """Compare the sold price with the Grand Exchange price (a note, never a stop)."""
        try:
            found = await self.prices.price(calc.item)
        except PriceUnavailable:
            return "GE prices not reachable: sold price not checked."
        if found is None:
            return f"No GE price for `{calc.item}` (untradeable or spelled differently): sold price not checked."
        return pl.price_note(calc.sold, found[0], found[1])

    async def _ca_notes(self, calc: pl.Calculation) -> list[str]:
        """Kill-count CAs are denied automatically; other checks are notes for Staff."""
        try:
            match = await self.combat_achievements.lookup(calc.item)
        except CaListUnavailable:
            return ["Wiki CA list not reachable: check that it isn't a kill-count CA."]
        return pl.ca_notes(calc.item, calc.tier, match)

    async def _learner_kc_notes(self, calc: pl.Calculation) -> list[str]:
        """Check the learner's kc on the hiscores (a note for Staff, never a stop)."""
        notes = []
        for learner in calc.learners[:3]:
            try:
                activities = await self.hiscores.activities(learner)
            except PlayerNotFound:
                activities = None
            except HiscoresUnavailable:
                notes.append("Hiscores not reachable: learner kc not checked.")
                break
            notes.append(pl.kc_note(learner, activities, calc.raid, calc.kc_end))
        return notes

    # ---------- Staff review ----------

    async def send_to_review(self, message: discord.Message, submitter: str, calc: pl.Calculation,
                             image: discord.Attachment | None):
        """Post the review in the Staff approvals channel: the points per person, notes, the screenshot and the
        Approve / Deny buttons."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            log.warning("POINTS_REVIEW_CHANNEL_ID not set or not found; submission %s not sent", message.jump_url)
            return
        calc.notes += await self._duplicate_notes(submitter, calc)
        people = {submitter, *(a.person.discord_id for a in calc.awards)}
        embed = review_embed(calc, submitter, message.jump_url,
                             {p: display_name(message.guild, p) for p in people if p})
        embed.url = encode_state(message, submitter, calc)
        if image:
            embed.set_image(url=image.url)
        await channel.send(embed=embed, view=await self.review_view(decode_state(embed.url)))

    async def _duplicate_notes(self, submitter: str, calc: pl.Calculation) -> list[str]:
        """Suggestion: warn Staff when the same member had the same kind of entry with the same text recently."""
        if calc.form == pl.BOTW:  # Boss of the Week: the same drop for the same recipient in the same week
            if not calc.item:
                return []
            receiver = calc.awards[0].person.discord_id
            for row in await self.sheet.botw_entries():
                if (row.get("week_start") == calc.week and row.get("discord_id") == receiver
                        and row.get("role") == "receiver" and normalize(row.get("item", "")) == normalize(calc.item)):
                    return [f"⚠️ Possible duplicate: {calc.item} for this recipient was already approved this week "
                            f"({row.get('entry_id')})."]
            return []
        since = (datetime.now(timezone.utc) - timedelta(days=DUPLICATE_DAYS)).strftime("%Y-%m-%d")
        category = pl.CATEGORY[(calc.form, calc.awards[0].role)]
        for row in await self.sheet.point_entries():
            if (row.get("discord_id") == submitter and row.get("category") == category
                    and row.get("date", "") >= since and normalize(row.get("reason", "")) == normalize(calc.summary)):
                return [f"⚠️ Possible duplicate: same submission approved on {row.get('date')} "
                        f"({row.get('entry_id')})."]
        return []

    async def decide(self, review: discord.Message, staff_id: int, approve: bool, amounts: dict[str, int] | None = None,
                     reason: str = "") -> str:
        """Approve or deny a review message (Staff clicked a button, or a test post). Returns a short answer for
        the Staff member. One decision at a time, so two Staff clicking together can't both write points."""
        async with self._deciding:
            try:
                review = await review.channel.fetch_message(review.id)  # the latest version: maybe decided already
            except discord.NotFound:
                return "This review was posted again further down the channel: use that one."
            if any(f.name.startswith(("✅", "❌")) for f in review.embeds[0].fields):
                if review.components:  # buttons left on a decided review: take them off now
                    await review.edit(view=None)
                return "Already handled by another Staff member."
            state = decode_state(review.embeds[0].url)
            if approve and state and state["f"] == pl.BOTW and not any(state["amounts"].values()):
                return "Choose the drop in the list first; deny it if it isn't on the list."
            return await self._decide(review, staff_id, approve, amounts, reason)

    async def _decide(self, review: discord.Message, staff_id: int, approve: bool, amounts: dict[str, int] | None,
                      reason: str) -> str:
        """Approve: write one Point Submissions row per person, mark the review green, ✅ on the post and tell the
        member in its thread. Deny: mark the review red, ❌ on the post and send the reason in its thread.
        Either way the review is marked and its buttons are removed before the member is told, so a problem
        reaching the member's post never leaves the buttons on a decided review."""
        embed = review.embeds[0]
        state = decode_state(embed.url)
        if state is None:
            return "This is not a points review message."
        source = await self._source(state)
        if approve and source is None and state.get("m"):
            # a member deleted the post and posted it again; the old review must not count too
            await self.close_review(review, "The member deleted this post, so it can't be approved.")
            return "The member deleted this post: the review is closed, nothing was written."
        if approve:
            # Boss of the Week drops always get the points of the drop list (no "other points")
            amounts = state["amounts"] if state["f"] == pl.BOTW else (amounts or state["amounts"])
            members = {r.get("discord_id"): r for r in await self.sheet.members_cached()}
            point_type = state["t"]
            # one row per person; roles set to 0 points by Staff are left out
            entries = [{"date": now_text(), "discord_id": person, "rsn": members.get(person, {}).get("rsn", ""),
                        "type": point_type, "amount": amounts.get(role, 0),
                        "category": pl.CATEGORY[(state["f"], role)], "reason": state["r"],
                        "source": source.jump_url if source else "", "staff_id": str(staff_id)}
                       for person, role in state["awards"] if amounts.get(role, 0) > 0]
            if state["f"] == pl.BOTW:
                # Boss of the Week: the drop counts for the weekly score; clan points follow after the week
                boss, _, item = state["r"].partition(" · ")
                entries = [{"week_start": state.get("w", ""), "date": e["date"], "discord_id": e["discord_id"],
                            "rsn": e["rsn"], "boss": boss, "item": item, "role": role, "botw_points": e["amount"],
                            "source": e["source"], "staff_id": e["staff_id"]}
                           for e, (_, role) in zip(entries, [a for a in state["awards"] if amounts.get(a[1], 0) > 0])]
                ids = await self.sheet.add_botw_entries(entries) if entries else []
                botw_scores = await self._week_scores(state.get("w", ""), [e["discord_id"] for e in entries],
                                                      members)
            else:
                ids = await self.sheet.add_point_entries(entries) if entries else []
                if self.after_points and entries:  # rank check (Corporal, Sergeant) for the people who got points
                    background(self.after_points({e["discord_id"] for e in entries}))
            embed.colour = discord.Colour.green()
            granted = granted_lines(state, amounts, members)
            scores = []
            if state["f"] == pl.BOTW:  # the member sees which drop Staff counted, and their score so far this week
                granted.insert(0, f"Drop: **{state['r']}**")
                # the weekly BoTW totals only in the member's thread, not in Staff approvals
                scores = [f"📊 {line}" for line in botw_scores]
            embed.add_field(name="✅ Approved", inline=False,
                            value=(f"by **{display_name(review.guild, staff_id)}** "
                                   f"{discord.utils.format_dt(datetime.now(timezone.utc), 'R')}\n"
                                   + "\n".join(granted)
                                   + (f"\nSheet rows {ids[0]}–{ids[-1]}" if ids else "")
                                   + _changed_amounts(state["amounts"], amounts))[:1024])
            # ACCEPTED_EMOJI: the clan's own emoji if set (e.g. <:accepted:123>), else ✅
            feedback = (naming.accepted_reaction(),
                        f"{naming.ACCEPTED_EMOJI} <@{state['s']}> **Approved** by <@{staff_id}>\n"
                        + "\n".join(granted + scores))
            answer = "Approved: " + "; ".join(granted)
        else:
            embed.colour = discord.Colour.red()
            embed.add_field(name="❌ Denied", inline=False,
                            value=f"by **{display_name(review.guild, staff_id)}**: {reason}"[:1024])
            feedback = ("❌", f"❌ <@{state['s']}> Not approved by <@{staff_id}>: {reason}")
            answer = "Denied; the member got your reason."
        # mark the review as decided and take its buttons off first, so it can't be decided twice
        await review.edit(embed=embed, view=None)
        if source:
            # feedback for the member: ✅/❌ on the post, and in its thread who decided and the points or reason
            try:
                await source.add_reaction(feedback[0])
                thread = await self.thread_for(source)
                await thread.send(feedback[1],
                                  allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(state["s"]))]))
            except discord.HTTPException:
                log.exception("Couldn't send the decision to the member's post %s", source.jump_url)
                answer += "\n❗ Couldn't reach the member's post: tell them yourself."
        return answer

    async def close_review(self, review: discord.Message, why: str):
        """Close a review whose post is gone: grey, "❌ Post deleted" (so it counts as decided) and no buttons."""
        embed = review.embeds[0]
        embed.colour = discord.Colour.dark_grey()
        embed.add_field(name="❌ Post deleted by the member", value=why[:1024], inline=False)
        await review.edit(embed=embed, view=None)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        """A member deleted a submission post (often to post it again): its open review in Staff
        approvals is closed right away, so the same drop can't be approved twice."""
        if not self.form_of(payload.channel_id):
            return
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            return
        async for review in channel.history(limit=300):
            if review.author.id != self.client.user.id or not review.embeds:
                continue
            state = decode_state(review.embeds[0].url)
            if state and state.get("m") == str(payload.message_id):
                async with self._deciding:  # not while a Staff member is deciding it
                    review = await channel.fetch_message(review.id)
                    if not any(f.name.startswith(("✅", "❌")) for f in review.embeds[0].fields):
                        await self.close_review(review, "Closed before a decision: the post was deleted.")
                        log.info("Review %s closed: submission %s was deleted", review.id, payload.message_id)
                return

    async def _source(self, state: dict) -> discord.Message | None:
        """The member's submission post of a review, or None if it was deleted."""
        channel = self.client.get_channel(int(state["c"]))
        try:
            return await channel.fetch_message(int(state["m"])) if channel else None
        except discord.NotFound:
            return None

    async def _test_decision(self, message: discord.Message):
        """Test mode: the bot's own "🧪 test approve <id> [role=points ...]" / "🧪 test deny <id> <reason>"."""
        m = TEST_DECISION.match(message.content)
        if not m:
            return
        action, review_id, rest = m.group(1).lower(), int(m.group(2)), m.group(3).strip()
        review = await message.channel.fetch_message(review_id)
        if action == "approve":
            amounts = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", rest)}
            state = decode_state(review.embeds[0].url) if review.embeds else None
            merged = {**state["amounts"], **amounts} if state else None
            answer = await self.decide(review, self.client.user.id, True, merged)
        else:
            answer = await self.decide(review, self.client.user.id, False, reason=rest or "no reason given")
        log.info("Test decision on %s: %s", review_id, answer)
        await message.delete()  # keep the approvals channel clean


# ---------- review message, buttons and pop-ups ----------

def review_embed(calc: pl.Calculation, submitter: str, jump_url: str, names: dict[str, str] | None = None
                 ) -> discord.Embed:
    """The review Staff see, kept short for a quick overview: what it is, who submitted it, the points per
    role with the people, warnings only when something needs a look, and the screenshot."""
    description = review_description(calc.summary, submitter, jump_url, calc.amounts,
                                     [(a.person.discord_id, a.role) for a in calc.awards], calc.point_type, names)
    # no title: the embed's link holds the state and stays invisible
    embed = discord.Embed(description=description, colour=discord.Colour.blue())
    embed.set_author(name=review_label(calc.form, calc.point_type))
    warnings = review_notes(calc.notes)
    if warnings:
        embed.add_field(name="Check", value="\n".join(f"• {n}" for n in warnings)[:1024], inline=False)
    return embed


EDIT_FIELD = "✏️ Post edited"
EDITED_AFTER_APPROVAL = "✏️"  # start of the thread note for a post edited after its approval


def _with_edit_note(embed: discord.Embed, text: str) -> discord.Embed:
    """The review with one "✏️ Post edited" field (replaced on every edit, so it doesn't grow)."""
    for i, field in enumerate(embed.fields):
        if field.name == EDIT_FIELD:
            embed.set_field_at(i, name=EDIT_FIELD, value=text[:1024], inline=False)
            return embed
    embed.add_field(name=EDIT_FIELD, value=text[:1024], inline=False)
    return embed


def review_notes(notes: list[str]) -> list[str]:
    """The notes worth showing Staff: a check that passed (✅) is left out, only what needs a look stays."""
    return [n for n in notes if not n.startswith("✅")]


def review_description(summary: str, submitter: str, jump_url: str, amounts: dict[str, int],
                       awards: list[tuple[str, str]], point_type: str, names: dict[str, str] | None = None) -> str:
    """The review's text: summary, who submitted it with a link to the post, and the points per role with the
    people, by their Discord nickname (no mentions in Staff approvals; `names`: id -> nickname)."""
    def name(person: str) -> str:
        return (names or {}).get(person) or f"<@{person}>"
    lines = [f"**{summary}**", f"Submitted by **{name(submitter)}** · [go to the post]({jump_url})"]
    for role, amount in amounts.items():
        people = [person for person, r in awards if r == role]
        each = " each" if len(people) > 1 else ""
        lines.append(f"**{ROLE_LINES[role]}** – {amount} {point_type}{each}: {', '.join(name(p) for p in people)}")
    return "\n".join(lines)


def drop_value_of(summary: str) -> str:
    """The drop list's value ("boss|item") for a BoTW review's summary ("boss · item"); "" when none is chosen."""
    boss, _, item = summary.partition(" · ")
    return "" if item.startswith(pl.NO_DROP) or not item else f"{boss}|{item}"[:100]


def review_label(form: str, point_type: str) -> str:
    """Top line of a review: the kind of submission and whether its points are for an event or regular,
    e.g. "Boss of the Week event · BoTW points" / "Loot submission · regular PvM points"."""
    if form == pl.BOTW:
        return "⚔️ Boss of the Week event · BoTW points"
    return f"{FORM_TITLES[form]} · regular {point_type} points (not an event)"


def granted_lines(state: dict, amounts: dict[str, int], members: dict[str, dict]) -> list[str]:
    """'Drop receiver: 85 PvM – bert bandos' / 'Per split member: 21 PvM each – iron ingrid, nex noor'."""
    lines = []
    for role in state["amounts"]:
        names = [members.get(person, {}).get("rsn") or f"<@{person}>" for person, r in state["awards"] if r == role]
        if names and amounts.get(role, 0) > 0:
            each = " each" if len(names) > 1 else ""
            lines.append(f"{pl.ROLE_LABELS[role]}: **{amounts[role]} {state['t']}**{each} – {', '.join(names)}")
    return lines


def _changed_amounts(calculated: dict[str, int], used: dict[str, int]) -> str:
    """A line for the approved review when Staff changed the bot's points, e.g. "Drop receiver 85 → 80"."""
    changes = [f"{pl.ROLE_LABELS[r]} {calculated[r]} → {used[r]}" for r in calculated if used.get(r) != calculated[r]]
    return f"\nChanged by Staff: {', '.join(changes)}" if changes else ""


class AmountsModal(discord.ui.Modal):
    """Approve pop-up: the calculated points, editable per role."""

    def __init__(self, points: Points, review: discord.Message, amounts: dict[str, int]):
        super().__init__(title="Approve points")
        self.points, self.review = points, review
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for role, amount in amounts.items():
            field = discord.ui.TextInput(label=f"{pl.ROLE_LABELS[role]} (points)", default=str(amount), max_length=4)
            self.inputs[role] = field
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction):
        """Staff clicked Submit in the pop-up: check the numbers, then approve with them."""
        values = {}
        for role, field in self.inputs.items():
            if not field.value.strip().isdigit():
                await interaction.response.send_message(f"`{field.value}` is not a whole number.", ephemeral=True)
                return
            values[role] = int(field.value.strip())
        await interaction.response.defer()  # the review message itself shows the result
        answer = await self.points.decide(self.review, interaction.user.id, True, values)
        if not answer.startswith("Approved") or "❗" in answer:
            await interaction.followup.send(answer, ephemeral=True)


class DenyModal(discord.ui.Modal, title="Deny submission"):
    """Deny pop-up: Staff type the reason, which the member gets in the post's thread."""
    reason = discord.ui.TextInput(label="Reason (sent to the member)", style=discord.TextStyle.paragraph,
                                  max_length=500)

    def __init__(self, points: Points, review: discord.Message):
        super().__init__()
        self.points, self.review = points, review

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()  # the review message itself shows the result
        answer = await self.points.decide(self.review, interaction.user.id, False, reason=self.reason.value)
        if not answer.startswith("Denied") or "❗" in answer:
            await interaction.followup.send(answer, ephemeral=True)


def template_embed(reason: str, forms: list[str]) -> discord.Embed:
    """The reply to a post that doesn't follow its template: what's wrong and the template(s) to use."""
    embed = discord.Embed(title="Use the template", colour=discord.Colour.red(),
                          description=f"{reason}\nPost your submission again as a **new message**, using the "
                                      "template below and a screenshot. The button gives you the template to copy.")
    for form in forms:
        embed.add_field(name=f"{pl.TEMPLATE_NAMES[form]} template", value=f"```\n{pl.TEMPLATES[form]}\n```",
                        inline=False)
    embed.add_field(name="Bot made a mistake?", value=MISTAKE_NOTE, inline=False)
    return embed


class TemplateView(discord.ui.View):
    """"Copy template" buttons under that reply. Discord doesn't let a bot put text on someone's clipboard, so the
    button answers with the bare template (only the clicker sees it), ready for Copy Text / select and copy.
    Fixed custom_ids and no timeout, so the buttons keep working after a restart."""

    def __init__(self, forms: list[str]):
        super().__init__(timeout=None)
        for form in forms:
            button = discord.ui.Button(label=f"📋 Copy {pl.TEMPLATE_NAMES[form]} template",
                                       style=discord.ButtonStyle.primary, custom_id=f"tpl:{form}")
            button.callback = self._sender(form)
            self.add_item(button)

    @staticmethod
    def _sender(form: str):
        async def send(interaction: discord.Interaction):
            await interaction.response.send_message(form_text(form), ephemeral=True)
        return send


def form_text(form: str) -> str:
    """The bare form members copy (point forms and the rank-up request)."""
    return pl.RANK_TEMPLATE if form == "rank" else pl.TEMPLATES[form]


PIN_TITLE = "📌 How to submit here"


def forms_embed(forms: list[str]) -> discord.Embed:
    """The pinned message of a submission channel: the channel's form(s) to copy."""
    embed = discord.Embed(title=PIN_TITLE, colour=discord.Colour.dark_red(),
                          description="Copy the form (or press the button: only you see the answer), fill it in and "
                                      "post it here as a **new message** with your **screenshot**. The bot checks it "
                                      "and sends it to Staff.")
    for form in forms:
        embed.add_field(name=f"{pl.TEMPLATE_NAMES[form]} form", value=f"```\n{form_text(form)}\n```", inline=False)
    return embed


def drop_groups(drops: list[wl.Drop]) -> list[list[wl.Drop]]:
    """The week's drops per boss, at most 25 per list (Discord's limit)."""
    groups = []
    for boss in dict.fromkeys(d.boss for d in drops):
        mine = [d for d in drops if d.boss == boss]
        groups += [mine[i:i + 25] for i in range(0, len(mine), 25)]
    return groups


class ReviewView(discord.ui.View):
    """The three buttons under a review. Fixed custom_ids and no timeout, so they keep working after a restart.
    A Boss of the Week review has no "Approve with other points": its points come from the drop list."""

    def __init__(self, points: Points, botw: bool = False, drops: list[wl.Drop] | None = None, selected: str = "",
                 register: bool = False):
        """botw: a Boss of the Week review, with the week's drops in lists (one per boss) to choose from and the
        chosen drop selected. register: the copy the bot registers at start-up, so the lists work after a
        restart."""
        super().__init__(timeout=None)
        self.points = points
        if botw:
            self.remove_item(self.manual)
        groups = drop_groups(drops or []) if botw else ([[]] * DROP_MENUS if register else [])
        for n, group in enumerate(groups[:DROP_MENUS]):
            several = len(groups) > 1
            options = [discord.SelectOption(label=f"{d.item} – {d.points} points"[:100],
                                            value=f"{d.boss}|{d.item}"[:100], description=d.boss if several else None,
                                            default=f"{d.boss}|{d.item}"[:100] == selected) for d in group]
            # with a list per boss, each list shows its boss while nothing is chosen in it
            label = group[0].boss if several and group else ("Drop" if selected else "")
            menu = discord.ui.Select(custom_id=f"pts:drop:{n}", row=n, min_values=1, max_values=1,
                                     placeholder=(f"❓ {label}: choose the drop" if not selected and label else
                                                  label or "❓ Choose the drop")[:150],
                                     options=options or [discord.SelectOption(label="-", value="-")])
            menu.callback = self._drop_chosen(menu)
            self.add_item(menu)

    def _drop_chosen(self, menu: discord.ui.Select):
        async def chosen(interaction: discord.Interaction):
            """Staff picked a drop: the review shows that drop's points (approve or deny afterwards)."""
            if not await self._allowed(interaction):
                return
            await interaction.response.defer()  # reading the drop list can take longer than Discord's 3 s
            problem = await self.points.choose_drop(interaction.message, menu.values[0])
            if problem:
                await interaction.followup.send(problem, ephemeral=True)
        return chosen

    async def _allowed(self, interaction: discord.Interaction) -> bool:
        """Only Staff may click; anyone else gets a message only they can see."""
        if self.points.is_staff(interaction.user):
            return True
        await interaction.response.send_message("Only Staff can use this button.", ephemeral=True)
        return False

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success, custom_id="pts:approve", row=4)
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Approve with the points shown on the review, no pop-up."""
        if not await self._allowed(interaction):
            return
        await interaction.response.defer()  # the review message itself shows the result
        answer = await self.points.decide(interaction.message, interaction.user.id, True)
        if not answer.startswith("Approved") or "❗" in answer:
            await interaction.followup.send(answer, ephemeral=True)

    @discord.ui.button(label="Approve with other points", style=discord.ButtonStyle.secondary, custom_id="pts:manual",
                       row=4)
    async def manual(self, interaction: discord.Interaction, button: discord.ui.Button):
        """In case the bot got it wrong: the pop-up with the points per role, editable."""
        if not await self._allowed(interaction):
            return
        state = decode_state(interaction.message.embeds[0].url if interaction.message.embeds else None)
        if state is None:
            await interaction.response.send_message("This is not a points review message.", ephemeral=True)
            return
        if state["f"] == pl.BOTW:  # an older BoTW review still has this button
            await interaction.response.send_message("Boss of the Week drops get the points of the drop list: use "
                                                    "Approve or Deny.", ephemeral=True)
            return
        await interaction.response.send_modal(AmountsModal(self.points, interaction.message, state["amounts"]))

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger, custom_id="pts:deny", row=4)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Opens the pop-up for the reason; the deny happens when Staff submit it."""
        if await self._allowed(interaction):
            await interaction.response.send_modal(DenyModal(self.points, interaction.message))
