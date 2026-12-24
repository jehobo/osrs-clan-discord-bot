"""Rank-ups. Rules are in rank_logic.py.
- Corporal and Sergeant: given by the bot as soon as an active member's points reach them (after an approval, a
  Staff points change and in the weekly check).
- Lieutenant and higher: the member posts "Rank requested: <rank>" with screenshots in the rank-up channel; the
  bot checks points and hiscores (total level, kill counts, Infernal cape / Dizana's quiver), Staff check the
  screenshots and approve or deny in Staff approvals. A member may skip ranks.
- On a rank-up the bot sets the rank in the Members tab, swaps the Discord role (Recruit and the old rank role go)
  and asks Staff to set it in game: on the approved request itself, or for the automatic ranks
  in Staff notifications. The member is congratulated only after Staff press "Done in-game".
- Once a month (the 1st, 03:30 UTC) active members whose points reach Lieutenant or higher get a
  private message with the requirements of those ranks; a message Discord refuses is ignored.
The Staff rank is set by hand only (/clan-staff rank set) and never checked."""
import asyncio
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

import discord

from . import point_logic as pl
from . import rank_logic as rl
from .config import Config, has_staff_role
from .names import display_name
from .hiscores import Hiscores, HiscoresUnavailable, PlayerNotFound
from .milestones import maxed_in
from .points import only, IMAGE_EXTENSIONS, SCREENSHOT_WAIT, SCREENSHOT_WINDOW, Points
from .sheets import Sheet
from .weekly_logic import _number, split_message
from . import naming

log = logging.getLogger("clanbot.ranks")

STATE_URL = naming.state_url("rank")  # fake address; holds a review's or reminder's state, invisible
RANK_FIELDS = {"rank": r"rank( requested)?", "screenshot": r"screenshots?"}
TEMPLATE = pl.RANK_TEMPLATE
TEST_RANK = re.compile(r"^🧪 test rank (approve|deny|done) (\d+)\s*(.*)$", re.IGNORECASE | re.DOTALL)
MONTHLY_STEP = "rank_reminders"  # Weekly Log: the month's reminders were sent (week_start = YYYY-MM-01)
CONGRATS_STEP = "rankups_posted"  # Weekly Log: the month's congratulations were posted in general chat


def encode(**state) -> str:
    return f"{STATE_URL}?{urlencode({k: v for k, v in state.items() if v not in (None, '')})}"


def decode(url: str | None) -> dict | None:
    if not url or not url.startswith(STATE_URL + "?"):
        return None
    return dict(parse_qsl(urlsplit(url).query))


INGAME_FIELD = "🎮 Set the rank in game"
DONE_FIELD = "✅ Done in-game"


def decided(embed: discord.Embed) -> bool:
    return any(f.name.startswith(("✅", "❌")) for f in embed.fields)


def approved(embed: discord.Embed) -> bool:
    return any(f.name == "✅ Approved" for f in embed.fields)


def waiting_in_game(embed: discord.Embed) -> bool:
    """An approved request whose rank isn't set in game yet: it must keep its "Done in-game" button. Only requests
    with the in-game step on the review itself (since 1.3.0); older ones had a separate reminder."""
    return approved(embed) and any(f.name == INGAME_FIELD for f in embed.fields) and not done_in_game(embed)


def done_in_game(embed: discord.Embed) -> bool:
    """Staff already pressed "Done in-game" on this message (a reminder or an approved request)."""
    return any(f.name == DONE_FIELD for f in embed.fields)


class Ranks:
    """Rank-ups: automatic ranks, requests, Staff reviews, the in-game reminder, roles and the monthly message."""

    _lock = asyncio.Lock()  # Staff decisions on rank requests and reminders, one at a time

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, hiscores: Hiscores, points: Points):
        self.client, self.config, self.sheet, self.hiscores, self.points = client, config, sheet, hiscores, points
        self._checking = asyncio.Lock()  # one automatic check at a time, so nobody is promoted twice

    def register_views(self):
        self.client.add_view(ReviewView(self))
        self.client.add_view(DoneView(self))

    # ---------- shared helpers ----------

    async def ranks(self) -> list[rl.Rank]:
        return rl.parse_ranks(await self.sheet.ranks())

    @staticmethod
    def points_of(totals_row: dict | None) -> tuple[float, float]:
        row = totals_row or {}
        return _number(row.get("pvm_total")) or 0, _number(row.get("community_total")) or 0

    async def profile(self, rsn: str) -> tuple[int | None, dict[str, int] | None, str]:
        """(total level, kill counts, note) from the hiscores; None when they can't be read."""
        try:
            levels, activities = await self.hiscores.profile(rsn)
            total = levels.get("Overall") or 0
            if total <= 0:  # not ranked overall: the total level isn't known (left to Staff)
                return None, activities, "Total level not on the hiscores (not ranked overall)."
            return total, activities, ""
        except PlayerNotFound:
            return None, None, f"`{rsn}` isn't on the hiscores: total level and kill counts not checked."
        except HiscoresUnavailable:
            return None, None, "Hiscores not reachable: total level and kill counts not checked."

    def guild(self) -> discord.Guild:
        return self.client.get_guild(self.config.guild_id)

    def is_staff(self, user) -> bool:
        return has_staff_role(user, self.config.staff_role_id)

    async def set_rank(self, row: dict, rank_name: str, rank: rl.Rank | None) -> str:
        """Write the rank in the Members tab and swap the Discord role: the new rank's role in, Recruit and the
        other rank roles out. Ranks without a role id and Staff leave the roles alone.
        Returns a line about the roles for Staff."""
        await self.sheet.save_member(int(row["discord_id"]), {"rank": rank_name})
        if rank is None or not rank.role_id:
            return "Discord role: none set for this rank in the Ranks tab, roles unchanged."
        guild = self.guild()
        member = guild.get_member(int(row["discord_id"]))
        new_role = guild.get_role(rank.role_id)
        if member is None or new_role is None:
            return "Discord role: member or role not found, roles unchanged."
        others = {r.role_id for r in await self.ranks() if r.role_id and r.role_id != rank.role_id}
        # the Recruit role goes out on a rank-up, but stays when the rank set is Recruit itself
        if rank.role_id != self.config.recruit_role_id and rl.normalize(rank.name) != rl.normalize(rl.DEFAULT_RANK):
            others.add(self.config.recruit_role_id)
        old = [r for r in member.roles if r.id in others]
        try:
            await member.add_roles(new_role, reason=f"Rank-up to {rank.name}")
            if old:
                await member.remove_roles(*old, reason=f"Rank-up to {rank.name}")
        except discord.HTTPException as e:
            return f"⚠️ Discord role not changed: {e}"
        return f"Discord role: {new_role.mention}" + (f" (removed {', '.join(r.mention for r in old)})" if old else "")

    async def record(self, row: dict, to_rank: str, how: str, staff_id: int | str = ""):
        """Rank History: one row per rank change (for the monthly congratulations)."""
        try:
            await self.sheet.add_rank_history([datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                                               row["discord_id"], row.get("rsn", ""),
                                               row.get("rank") or rl.DEFAULT_RANK, to_rank, how, str(staff_id)])
        except Exception:
            log.exception("Rank History not written for %s", row.get("rsn"))

    async def remind_in_game(self, row: dict, rank: str, why: str, post: discord.Message | None = None):
        """Staff notifications: set the rank in game, with "Done in-game"; the member is congratulated after that."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None:
            log.warning("Staff notifications channel not found; in-game reminder for %s not posted", row.get("rsn"))
            return
        embed = discord.Embed(title="Set the rank in game", colour=discord.Colour.gold(),
                              description=f"Give **{row.get('rsn')}** (<@{row['discord_id']}>) the **{rank}** rank "
                                          f"in game.\n{why}")
        embed.url = encode(m=row["discord_id"], r=rank, c=post.channel.id if post else "", p=post.id if post else "")
        await channel.send(embed=embed, view=DoneView(self), allowed_mentions=discord.AllowedMentions.none())

    # ---------- Corporal and Sergeant: automatic ----------

    async def check_auto(self, ids: set[str] | None = None) -> list[str]:
        """Give the automatic ranks to active members who reach them (Corporal, Sergeant: points; Captain: points
        and the total level on the hiscores, only from Lieutenant); `ids` limits it to these members (after an
        approval). The hiscores are only asked when the points already reach such a rank. Returns a line each."""
        async with self._checking:
            ranks = await self.ranks()
            if not any(r.automatic for r in ranks):
                return []
            totals = {r.get("discord_id"): r for r in await self.sheet.totals()}
            done = []
            for row in await self.sheet.members():
                if ids is not None and row.get("discord_id") not in ids:
                    continue
                points = self.points_of(totals.get(row.get("discord_id")))
                rank, lookup = rl.automatic_rankup(ranks, row, *points)
                if lookup:
                    total, activities, _ = await self.profile(row.get("rsn", ""))
                    rank, _ = rl.automatic_rankup(ranks, row, *points, total, activities)
                if rank is None:
                    continue
                why = "their points reach" if not rl.needs_hiscores(rank) else "their points and the hiscores reach"
                roles = await self.set_rank(row, rank.name, rank)
                await self.record(row, rank.name, "automatic")
                await self.remind_in_game(row, rank.name, f"Automatic: {why} {rank.name}.\n{roles}")
                done.append(f"{row.get('rsn')} → {rank.name}")
                log.info("Automatic rank-up: %s -> %s", row.get("rsn"), rank.name)
            return done

    async def after_points(self, ids: set[str]):
        """Called after points were written for these members (approval, Staff command)."""
        try:
            await self.check_auto(ids)
        except Exception:
            log.exception("Automatic rank check after points failed")

    # ---------- requests in the rank-up channel ----------

    async def on_message(self, message: discord.Message, wait_for_screenshot: bool = True):
        if self.config.test_submissions and message.author.id == self.client.user.id:
            if (m := TEST_RANK.match(message.content)):
                await self._test(message, m.group(1).lower(), int(m.group(2)), m.group(3).strip())
                return
        if message.channel.id != self.config.rankup_channel_id or not self.config.rankup_channel_id:
            return
        if message.type == discord.MessageType.thread_created:
            if message.author.id == self.client.user.id:
                await message.delete()
            return
        submitter, text = await self.points._submitter(message)
        if submitter is None or "rank" not in pl.parse_form(text, RANK_FIELDS):
            return  # chat or a screenshot posted on its own
        await self.points.back_from_break(submitter, message)
        await self.process(message, submitter, text, wait_for_screenshot=wait_for_screenshot)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """An edited request counts while it still has a "what to fix" reply (like the point submissions)."""
        if payload.channel_id != self.config.rankup_channel_id or not self.config.rankup_channel_id:
            return
        try:
            message = await self.client.get_channel(payload.channel_id).fetch_message(payload.message_id)
        except discord.NotFound:
            return
        reply = await self.points._open_error(message)
        if reply is not None:
            submitter, text = await self.points._submitter(message)
            if submitter is not None:
                await self.process(message, submitter, text, reply)

    async def process(self, message: discord.Message, submitter: str, text: str,
                      error_reply: discord.Message | None = None, wait_for_screenshot: bool = False):
        try:
            row, target, checks, notes = await self._check_request(submitter, text)
        except pl.AutoDeny as e:
            await message.add_reaction("❌")
            thread = await self.points.thread_for(message)
            await thread.send(f"❌ <@{submitter}> {e}", allowed_mentions=only(submitter))
            if error_reply:
                await error_reply.edit(content="Checked again after your edit: see below.")
            return
        except pl.EarlyStop as e:
            text = f"❗ <@{submitter}> {e}\nEdit your post to fix it; I'll check it again."
            if error_reply:
                await error_reply.edit(content=text, allowed_mentions=only(submitter))
            else:
                await (await self.points.thread_for(message)).send(text, allowed_mentions=only(submitter))
            return
        if error_reply:
            await error_reply.edit(content="✅ Fixed: sent to Staff for review.")
        manual = [c for c in checks if c.status == rl.SCREENSHOT]
        if wait_for_screenshot and manual and not self._images(message):
            await asyncio.sleep(SCREENSHOT_WAIT)  # members sometimes post the screenshots right after the form
        images = await self._screenshots(message, submitter)
        if manual and not images:
            notes.append("⚠️ No screenshots found: check with the member.")
        await self._send_review(message, row, target, checks, notes, images)
        if not error_reply:  # tell the member it's with Staff now (an edit already says so)
            try:
                await (await self.points.thread_for(message)).send(
                    f"📨 <@{submitter}> Your request for **{target.name}** was handed to Staff for approval. They "
                    "check your screenshots and process it; you'll get the answer here.",
                    allowed_mentions=only(submitter))
            except discord.HTTPException:
                log.exception("Rank request confirmation not sent for %s", message.id)

    async def _check_request(self, submitter: str, text: str):
        """(member row, rank, checks, notes) for a request, or EarlyStop / AutoDeny with the reason."""
        values = pl.parse_form(text, RANK_FIELDS)
        wanted = values.get("rank", "").strip()
        ranks = await self.ranks()
        if not ranks:
            raise pl.EarlyStop("The Ranks tab in the clan sheet is empty: ask Staff.")
        requestable = [r.name for r in ranks if r.order > ranks[0].order and not (r.automatic and not
                                                                                  rl.needs_hiscores(r))]
        if not wanted:
            raise pl.EarlyStop(f"**Rank requested** is empty. Ranks you can request: {', '.join(requestable)}.")
        row = await self.sheet.member_by_discord_id(int(submitter)) if submitter.isdigit() else None
        if row is None:
            raise pl.EarlyStop("You're not registered as a clan member.")
        if (hand := rl.hand_rank(wanted)):
            raise pl.AutoDeny(f"The {hand} rank is appointed by the clan leaders, not requested.")
        if row.get("status") != "active":
            raise pl.AutoDeny("Only active clan members can request a rank-up (not during the trial).")
        # a low hand rank (below the Ranks tab) ranks up like a normal member below the lowest rank
        reachable = rl.ranks_above(ranks, row)
        if reachable is None:
            raise pl.AutoDeny(f"Your rank in the sheet is **{row.get('rank')}**, which can't be ranked up this way. "
                              "Ask Staff.")
        target = rl.find_rank(ranks, wanted)
        if target is None:
            raise pl.EarlyStop(f"I don't know the rank `{wanted}`. Ranks you can request: {', '.join(requestable)}.")
        if target.automatic and all(rl.given_automatically(r, row) for r in reachable if r.order <= target.order):
            raise pl.AutoDeny(f"**{target.name}** is given automatically as soon as you reach it.")
        current = rl.current_rank(ranks, row)
        if current is not None and target.order <= current.order:
            raise pl.AutoDeny(f"You already have **{current.name}**, which is the same or higher than "
                              f"**{target.name}**.")
        pvm, community = self.points_of(await self.sheet.totals_for(row["discord_id"]))
        total, activities, note = await self.profile(row.get("rsn", ""))
        checks = rl.check(rl.requirements_for(ranks, target), pvm, community, total, activities)
        missing = [c for c in checks if c.status == rl.MISSING]
        if missing:
            raise pl.EarlyStop(f"Not yet for **{target.name}**:\n" + "\n".join(c.line() for c in missing)
                               + "\nYou can ask for a lower rank by editing the post. "
                               + f"`{naming.command('rank')}` shows what you're missing for each rank.")
        notes = [note] if note else []
        skipped = len([r for r in reachable if r.order < target.order])  # ranks between theirs and the target
        if skipped:
            notes.append(f"Skips {skipped} rank(s): everything up to {target.name} was checked.")
        if current is None:  # a low hand rank: not in the Ranks tab
            notes.append(f"Currently **{row.get('rank')}**: ranks up from below the lowest rank.")
        return row, target, checks, notes

    @staticmethod
    def _images(message: discord.Message) -> list[discord.Attachment]:
        return [a for a in message.attachments if a.filename.lower().endswith(IMAGE_EXTENSIONS)]

    async def _screenshots(self, message: discord.Message, submitter: str) -> list[discord.Attachment]:
        """The post's images and those the same member posted in the channel within 10 minutes."""
        images = self._images(message)
        nearby = [m async for m in message.channel.history(limit=15, before=message)]
        nearby += [m async for m in message.channel.history(limit=15, after=message)]
        for other in nearby:
            if abs(other.created_at - message.created_at) <= SCREENSHOT_WINDOW and self._images(other) \
                    and (await self.points._submitter(other))[0] == submitter:
                images += self._images(other)
        return images

    async def _send_review(self, message, row, target, checks, notes, images):
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            log.warning("POINTS_REVIEW_CHANNEL_ID not set; rank request %s not sent", message.jump_url)
            return
        current = row.get("rank") or rl.DEFAULT_RANK
        embed = discord.Embed(colour=discord.Colour.purple(), description=(
            f"**{row.get('rsn')}** ({display_name(message.guild, row['discord_id'])}): **{current} → {target.name}**\n"
            f"[go to the request]({message.jump_url})"))
        embed.set_author(name=f"Rank-up request · {target.name}")
        embed.url = encode(m=row["discord_id"], r=target.name, c=message.channel.id, p=message.id)
        checked = [c.line() for c in checks if c.status == rl.OK]
        manual = [c.line() for c in checks if c.status == rl.SCREENSHOT]
        embed.add_field(name="Checked by the bot", value="\n".join(checked)[:1024] or "-", inline=False)
        if manual:
            embed.add_field(name="Check on the screenshots", value="\n".join(manual)[:1024], inline=False)
        if notes:
            embed.add_field(name="Notes", value="\n".join(f"• {n}" for n in notes)[:1024], inline=False)
        if images:
            embed.set_image(url=images[0].url)
            if len(images) > 1:
                embed.add_field(name="More screenshots", inline=False,
                                value=" · ".join(f"[{i}]({a.url})" for i, a in enumerate(images[1:], start=2))[:1024])
        await channel.send(embed=embed, view=ReviewView(self))

    # ---------- Staff: approve, deny, done in-game ----------

    async def _fresh(self, message: discord.Message) -> discord.Message | None:
        """The message as it is now (another Staff member may have decided since the click)."""
        try:
            return await message.channel.fetch_message(message.id)
        except discord.NotFound:
            return None

    async def approve(self, review: discord.Message, staff_id: int) -> str:
        """Approve a request: one decision at a time, on a fresh copy, so two clicks don't rank up twice."""
        async with self._lock:
            review = await self._fresh(review)
            if review is None:
                return "This request is gone."
            return await self._approve(review, staff_id)

    async def _approve(self, review: discord.Message, staff_id: int) -> str:
        embed = review.embeds[0]
        state = decode(embed.url)
        if state is None:
            return "This is not a rank-up request."
        if decided(embed):
            # a second Approve click (double click, or a Staff app that still showed the old buttons) must not take
            # "Done in-game" away from an approved request
            await review.edit(view=DoneView(self) if waiting_in_game(embed) else None)
            return "Already handled by another Staff member."
        if state.get("p") and await self._post(state) is None:  # the member deleted the request
            await self._close_deleted(review)
            return "The member deleted this request: the review is closed, nothing was changed."
        row = await self.sheet.member_by_discord_id(int(state["m"]))
        if row is None:
            return "The member isn't in the Members tab anymore."
        rank = rl.find_rank(await self.ranks(), state["r"])
        roles = await self.set_rank(row, state["r"], rank)
        await self.record(row, state["r"], "request", staff_id)
        embed.colour = discord.Colour.green()
        embed.add_field(name="✅ Approved", inline=False, value=f"by **{display_name(review.guild, staff_id)}** "
                        f"{discord.utils.format_dt(datetime.now(timezone.utc), 'R')}\n{roles}")
        # the in-game step stays on this same message (Done in-game replaces Approve / Deny),
        # instead of a separate reminder in Staff notifications
        embed.add_field(name=INGAME_FIELD, inline=False,
                        value=f"Give **{row.get('rsn')}** the **{state['r']}** rank in game, then press "
                              "**Done in-game**: only then is the member congratulated.")
        await review.edit(embed=embed, view=DoneView(self))
        post = await self._post(state)
        if post:
            try:
                await post.add_reaction(naming.accepted_reaction())  # ACCEPTED_EMOJI, default ✅
            except discord.HTTPException:
                pass
        return "Approved"

    async def deny(self, review: discord.Message, staff_id: int, reason: str) -> str:
        """Deny a request; on a fresh copy, so a Deny pop-up opened before someone approved can't undo it."""
        async with self._lock:
            review = await self._fresh(review)
            if review is None:
                return "This request is gone."
            return await self._deny(review, staff_id, reason)

    async def _deny(self, review: discord.Message, staff_id: int, reason: str) -> str:
        embed = review.embeds[0]
        state = decode(embed.url)
        if state is None or decided(embed):
            return "Already handled by another Staff member."
        embed.colour = discord.Colour.red()
        embed.add_field(name="❌ Denied", inline=False,
                        value=f"by **{display_name(review.guild, staff_id)}**: {reason}"[:1024])
        await review.edit(embed=embed, view=None)
        post = await self._post(state)
        if post:
            try:
                await post.add_reaction("❌")
                await (await self.points.thread_for(post)).send(
                    f"❌ <@{state['m']}> Rank-up to **{state['r']}** not approved by <@{staff_id}>: {reason}",
                    allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(state["m"]))]))
            except discord.HTTPException:
                return "Denied, but I couldn't reach the member's post: tell them yourself."
        return "Denied"

    async def done(self, reminder: discord.Message, staff_id: int) -> str:
        """Staff set the rank in game: mark the reminder and congratulate the member (only now)."""
        async with self._lock:
            reminder = await self._fresh(reminder)
            if reminder is None:
                return "This reminder is gone."
            return await self._done(reminder, staff_id)

    async def _done(self, reminder: discord.Message, staff_id: int) -> str:
        embed = reminder.embeds[0]
        state = decode(embed.url)
        if state is None:
            return "This is not a rank reminder."
        if done_in_game(embed):
            await reminder.edit(view=None)
            return "Already done."
        embed.colour = discord.Colour.green()
        when = discord.utils.format_dt(datetime.now(timezone.utc), "R")
        by = f"by **{display_name(reminder.guild, staff_id)}** {when}"
        # on an approved request the "press Done in-game" instruction is replaced by who did it
        step = next((n for n, f in enumerate(embed.fields) if f.name == INGAME_FIELD), None)
        if step is None:
            embed.add_field(name=DONE_FIELD, inline=False, value=by)
        else:
            embed.set_field_at(step, name=DONE_FIELD, inline=False, value=f"**{state['r']}** rank set in game {by}")
        await reminder.edit(embed=embed, view=None)
        rank = rl.with_icon(await self.ranks(), state["r"])
        text = f"🎉 Congratulations <@{state['m']}>, you're now **{rank}** in {naming.CLAN_NAME}!"
        mention = discord.AllowedMentions(users=[discord.Object(int(state["m"]))])
        post = await self._post(state)
        try:
            if post:
                await (await self.points.thread_for(post)).send(text, allowed_mentions=mention)
            elif (channel := self.client.get_channel(self.config.rankup_channel_id or 0)) is not None:
                await channel.send(text, allowed_mentions=mention)
        except discord.HTTPException:
            return "Done, but I couldn't post the congratulations."
        return "Done"

    async def _close_deleted(self, review: discord.Message):
        """Close a request review whose post the member deleted: grey, "❌ Post deleted" (decided), no buttons."""
        embed = review.embeds[0]
        embed.colour = discord.Colour.dark_grey()
        embed.add_field(name="❌ Post deleted by the member", inline=False,
                        value="Closed before a decision: the request was deleted.")
        await review.edit(embed=embed, view=None)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        """A member deleted a rank request (often to post it again): its open review is closed right away."""
        if payload.channel_id != self.config.rankup_channel_id or not self.config.rankup_channel_id:
            return
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        if channel is None:
            return
        async for review in channel.history(limit=300):
            if review.author.id != self.client.user.id or not review.embeds:
                continue
            state = decode(review.embeds[0].url)
            if state and state.get("p") == str(payload.message_id):
                async with self._lock:
                    review = await self._fresh(review)
                    if review is not None and not decided(review.embeds[0]):
                        await self._close_deleted(review)
                return

    async def _post(self, state: dict) -> discord.Message | None:
        channel = self.client.get_channel(int(state["c"])) if state.get("c") else None
        try:
            return await channel.fetch_message(int(state["p"])) if channel else None
        except discord.NotFound:
            return None

    async def _test(self, message: discord.Message, action: str, message_id: int, reason: str):
        """Test mode: "🧪 test rank approve|deny <review id> [reason]" / "🧪 test rank done <reminder id>"."""
        target = await message.channel.fetch_message(message_id)
        if action == "approve":
            answer = await self.approve(target, self.client.user.id)
        elif action == "deny":
            answer = await self.deny(target, self.client.user.id, reason or "no reason given")
        else:
            answer = await self.done(target, self.client.user.id)
        log.info("Test rank %s on %s: %s", action, message_id, answer)
        await message.delete()

    # ---------- weekly check: do the sheet, Discord and Wise Old Man agree? ----------

    async def differences(self, wom_members) -> list[str]:
        """Active members whose rank in the sheet, their Discord rank role and their WOM role differ. Discord
        is only compared when the Ranks tab has role ids; alts and Staff are left out."""
        ranks = await self.ranks()
        members = await self.sheet.members()
        role_rank = {r.role_id: r.name for r in ranks if r.role_id}
        if not role_rank.get(self.config.recruit_role_id) and any(r.name == rl.DEFAULT_RANK for r in ranks):
            role_rank.setdefault(self.config.recruit_role_id, rl.DEFAULT_RANK)
        discord_ranks: dict[str, str | None] = {}
        if any(r.role_id for r in ranks):  # Discord rank roles set up: compare them too
            guild = self.guild()
            for row in members:
                member = guild.get_member(int(row["discord_id"])) if str(row.get("discord_id", "")).isdigit() else None
                if member is not None:
                    held = [role_rank[r.id] for r in member.roles if r.id in role_rank]
                    discord_ranks[row["discord_id"]] = held[-1] if held else None
        wom_roles = {rl.normalize(m.display_name): m.role for m in wom_members}
        return rl.rank_differences(members, ranks, discord_ranks, wom_roles, ignored_roles=await self.ignored_roles())

    async def ignored_roles(self) -> set[str]:
        """WOM roles that are a special in-game icon, not a rank: WOM_IGNORED_ROLES, the Boss of
        the Week winner's rank and the SoTW skill icons from the SoTW Rotation tab (column icon_rank)."""
        roles = set(naming.WOM_IGNORED_ROLES) | ({naming.BOTW_WINNER_RANK} if naming.BOTW_WINNER_RANK else set())
        try:
            roles |= {str(r.get("icon_rank", "")).strip() for r in await self.sheet.sotw_rotation()}
        except Exception:
            log.exception("SoTW Rotation not read for the skill icons")
        return {r for r in roles if r}

    async def pin_requirements(self) -> str:
        """The pinned "Rank requirements" message in the rank-up channel, from the Ranks tab:
        posted and pinned once, edited when the Ranks tab changed. Runs at start-up and with the weekly check."""
        channel = self.client.get_channel(self.config.rankup_channel_id or 0)
        ranks = await self.ranks()
        if channel is None or len(ranks) < 2:
            return "No rank-up channel or Ranks tab: requirements not pinned."
        embed = discord.Embed(title=rl.REQUIREMENTS_TITLE, colour=discord.Colour.purple(), description=(
            "What each rank needs. A rank also needs everything of the ranks below it. Request a rank by posting "
            "`Rank requested: <rank>` here with screenshots (form above); you can ask for the highest rank you "
            f"qualify for directly. `{naming.command('rank')}` shows what you still miss."))
        for name, value in rl.requirements_fields(ranks):
            embed.add_field(name=name, value=value, inline=False)

        def mine(m: discord.Message) -> bool:
            return (m.author.id == self.client.user.id and bool(m.embeds)
                    and m.embeds[0].title == rl.REQUIREMENTS_TITLE)
        try:
            pinned = next((m for m in await channel.pins() if mine(m)), None)
            if pinned is None:
                pinned = next(iter([m async for m in channel.history(limit=100) if mine(m)]), None)
            if pinned is None:
                pinned = await channel.send(embed=embed)
                done = "posted"
            elif pinned.embeds[0].to_dict() != embed.to_dict():
                await pinned.edit(embed=embed)
                done = "updated"
            else:
                done = "unchanged"
            if not pinned.pinned:
                await pinned.pin(reason="The rank requirements")
                done += ", pinned"
            return f"Rank requirements {done}."
        except discord.HTTPException as e:
            log.warning("Rank requirements not pinned: %s", e)
            return f"Rank requirements not pinned ({e})."

    # ---------- /clan rank ----------

    async def overview(self, row: dict) -> discord.Embed:
        """For /clan rank: the member's rank and, for every rank their points reach (or the next one), what's
        met and what's missing."""
        ranks = await self.ranks()
        higher = rl.ranks_above(ranks, row)  # every rank for a low hand rank (below the Ranks tab)
        pvm, community = self.points_of(await self.sheet.totals_for(row["discord_id"]))
        now_rank = rl.with_icon(ranks, row.get("rank") or rl.DEFAULT_RANK)
        embed = discord.Embed(title=f"Ranks for {row.get('rsn')}", colour=discord.Colour.purple(),
                              description=f"Current rank: **{now_rank}** · "
                                          f"{pvm:g} PvM · {community:g} Community")
        if higher is None:
            embed.description += "\nThis rank isn't part of the rank-up system."
            return embed
        shown = [r for r in higher if pvm >= r.pvm and community >= r.community] or higher[:1]
        if not shown:
            embed.description += "\nYou have the highest rank. 🎉"
            return embed
        total, activities, note = await self.profile(row.get("rsn", ""))
        for rank in shown[:20]:
            # the in-game icon at the start of the field (Discord shows custom emoji in field values)
            icon = f"{rank.icon} " if rank.icon else ""
            if rl.given_automatically(rank, row):
                embed.add_field(name=rank.name, value=f"{icon}Given automatically when your points reach it.",
                                inline=False)
                continue
            checks = rl.check(rl.requirements_for(ranks, rank), pvm, community, total, activities)
            embed.add_field(name=rank.name, value=(icon + "\n".join(c.line() for c in checks))[:1024], inline=False)
        embed.add_field(name="How to request", inline=False, value=(
            f"Post `Rank requested: <rank>` with screenshots of the 📸 items in <#{self.config.rankup_channel_id}>. "
            "You can ask for the highest rank you qualify for directly." + (f"\n{note}" if note else "")))
        return embed

    # ---------- the monthly private message ----------

    async def monthly_reminders(self, now: datetime | None = None) -> str:
        """The 1st of the month (03:30 UTC): active members (not trial, not Staff) whose points reach a rank
        they need to request get a private message with every such rank and its requirements. Members
        with an open request are skipped; a message Discord refuses (privacy settings) is ignored."""
        now = now or datetime.now(timezone.utc)
        month = f"{now:%Y-%m}-01"
        if now.day != 1:
            return "Only on the 1st of the month."
        if any(r.get("week_start") == month and r.get("step") == MONTHLY_STEP for r in await self.sheet.weekly_log()):
            return "Already sent this month."
        ranks = await self.ranks()
        totals = {r.get("discord_id"): r for r in await self.sheet.totals()}
        waiting = await self.open_requests()
        sent = refused = 0
        for row in await self.sheet.members():
            higher = rl.ranks_above(ranks, row)  # every rank for a low hand rank (below the Ranks tab)
            if row.get("status") != "active" or higher is None or row.get("discord_id") in waiting:
                continue
            pvm, community = self.points_of(totals.get(row.get("discord_id")))
            listed = [r for r in rl.reached_by_points(ranks, pvm, community)
                      if r in higher and r.order > ranks[0].order and not rl.given_automatically(r, row)]
            if not listed:
                continue
            member = self.guild().get_member(int(row["discord_id"])) if row["discord_id"].isdigit() else None
            if member is None:
                continue
            lines = [f"**{rl.with_icon(ranks, r.name)}**: {', '.join(rl.own_requirements(r))}" for r in listed]
            text = (f"Hi {row.get('rsn')}! Your {naming.CLAN_NAME} clan points reach these ranks, so you might be "
                    "eligible for a rank-up:\n" + "\n".join(lines) + "\nEach rank also needs the requirements of "
                    f"the ranks below it. Use `{naming.command('rank')}` to see what you have, and request it in "
                    f"<#{self.config.rankup_channel_id}> with `Rank requested: <rank>` and screenshots. You can ask "
                    "for the highest one directly.")
            try:
                await member.send(text[:2000])
                sent += 1
            except discord.HTTPException:  # private messages off or the bot blocked: ignored
                refused += 1
        await self.sheet.add_weekly_log(month, MONTHLY_STEP, f"{sent} sent, {refused} refused")
        return f"{sent} rank reminder(s) sent privately" + (f", {refused} not delivered (privacy settings)"
                                                             if refused else "") + "."

    async def monthly_congratulations(self, now: datetime | None = None) -> str:
        """The 1st of the month: a message in general chat congratulating everyone who ranked up the month
        before (Rank History; Staff and rank changes downwards aren't listed), with the rank icons, and in a section
        of its own everyone who maxed that month (milestones.py; no section when nobody
        did). The members are pinged."""
        now = now or datetime.now(timezone.utc)
        month = f"{now:%Y-%m}-01"
        if now.day != 1:
            return "Only on the 1st of the month."
        if any(r.get("week_start") == month and r.get("step") == CONGRATS_STEP for r in await self.sheet.weekly_log()):
            return "Already posted this month."
        previous = f"{now.year - (now.month == 1)}-{(now.month - 2) % 12 + 1:02d}"
        lines = rl.monthly_rankups(await self.sheet.rank_history(), await self.ranks(), previous)
        maxed = maxed_in(await self.sheet.members(), previous)
        channel = self.client.get_channel(self.config.general_channel_id or 0)
        if not lines and not maxed:
            return "No rank-ups and nobody maxed last month."
        if channel is None:
            return "GENERAL_CHANNEL_ID isn't set: no congratulations."
        month_name = datetime.strptime(previous, "%Y-%m").strftime("%B")
        sections = []
        if lines:
            sections.append(f"🎖️ **Rank-ups in {month_name}**\nCongratulations to everyone who ranked up last month! "
                            "🎉\n" + "\n".join(lines))
        if maxed:
            sections.append(f"👑 **Maxed in {month_name}**\nCongratulations, you just maxed on OSRS! Now you can "
                            "finally play the game. 🎉\n" + "\n".join(maxed))
        # a busy month doesn't fit in one message (Discord's limit is 2000 characters);
        # it goes over as many messages as needed, split between lines
        for part in split_message("\n\n".join(sections)):
            await channel.send(part, allowed_mentions=discord.AllowedMentions(users=True))
        await self.sheet.add_weekly_log(month, CONGRATS_STEP, f"{len(lines)} rank-up(s), {len(maxed)} maxed")
        return f"Congratulations posted in general chat: {len(lines)} rank-up(s), {len(maxed)} maxed."

    async def restore_done_buttons(self) -> str:
        """At start-up: put "Done in-game" back on approved requests that lost it before the rank was set in game
        (a second Approve click used to take the button away)."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        fixed = 0
        if channel is not None:
            async for m in channel.history(limit=1000):
                if (m.author.id == self.client.user.id and not m.components and m.embeds
                        and decode(m.embeds[0].url) and waiting_in_game(m.embeds[0])):
                    await m.edit(view=DoneView(self))
                    fixed += 1
        return f"Done in-game button restored on {fixed} approved rank request(s)."

    async def open_requests(self) -> set[str]:
        """Discord ids of members whose rank-up request is still waiting in Staff approvals."""
        channel = self.client.get_channel(self.config.points_review_channel_id or 0)
        waiting = set()
        if channel is not None:
            async for m in channel.history(limit=1000):
                # still has buttons and isn't approved yet (an approved one keeps "Done in-game" until it's set)
                if m.author.id == self.client.user.id and m.components and m.embeds and not decided(m.embeds[0]):
                    state = decode(m.embeds[0].url)
                    if state:
                        waiting.add(state["m"])
        return waiting


class ReviewView(discord.ui.View):
    """Approve / Deny under a rank-up request in Staff approvals; fixed custom_ids, so they survive restarts."""

    def __init__(self, ranks: Ranks):
        super().__init__(timeout=None)
        self.ranks = ranks

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.ranks.is_staff(interaction.user):
            return True
        await interaction.response.send_message("Only Staff can use this button.", ephemeral=True)
        return False

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success, custom_id="rank:approve")
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        answer = await self.ranks.approve(interaction.message, interaction.user.id)
        if answer != "Approved":
            await interaction.followup.send(answer, ephemeral=True)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger, custom_id="rank:deny")
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(DenyModal(self.ranks, interaction.message))


class DenyModal(discord.ui.Modal, title="Deny rank-up"):
    reason = discord.ui.TextInput(label="Reason (sent to the member)", style=discord.TextStyle.paragraph,
                                  max_length=500)

    def __init__(self, ranks: Ranks, review: discord.Message):
        super().__init__()
        self.ranks, self.review = ranks, review

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        answer = await self.ranks.deny(self.review, interaction.user.id, self.reason.value)
        if answer != "Denied":
            await interaction.followup.send(answer, ephemeral=True)


class DoneView(discord.ui.View):
    """"Done in-game" under an approved request in Staff approvals, or under a reminder in Staff notifications."""

    def __init__(self, ranks: Ranks):
        super().__init__(timeout=None)
        self.ranks = ranks

    @discord.ui.button(label="Done in-game", style=discord.ButtonStyle.success, custom_id="rank:done")
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.ranks.is_staff(interaction.user):
            await interaction.response.send_message("Only Staff can use this button.", ephemeral=True)
            return
        await interaction.response.defer()
        answer = await self.ranks.done(interaction.message, interaction.user.id)
        if answer != "Done":
            await interaction.followup.send(answer, ephemeral=True)
