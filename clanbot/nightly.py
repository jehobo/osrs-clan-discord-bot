"""The weekly check, Monday 03:30 UTC (03:30 UK time in winter, 04:30 in summer), with a
summary for Staff:
1. Point Submissions entries older than `history_days` (Point Rules, default 30) are merged into the Points tab.
2. Wise Old Man name changes are checked further back than the hourly check, to catch missed ones; alt accounts that
   aren't in the WOM group get their own WOM name history checked, so their name in the main's alts column follows.
3. Discord nicknames that don't match the in-game name in the sheet are corrected.
4. Active members in the sheet that aren't in the WOM group are listed (name change or left the clan?).
5. Dates in the sheet that aren't written as YYYY-MM-DD (HH:MM) are listed for Staff to fix.
6. Automatic rank-ups (Corporal, Sergeant) for points that came in another way (weekly events), and on the 1st of
   the month the private rank reminders (ranks.py).
7. Active members whose rank differs between the sheet, their Discord rank role and Wise Old Man.
The inactivity check is weekly, at its own time (offboarding.py). Every week the Members tab's rank and status
dropdowns are brought up to date with the Ranks tab.
The summary starts with the bot's uptime (uptime.py). On the 1st of the month the monthly rank messages (reminders,
congratulations, who maxed) go out at RUN_AT, also when the 1st isn't the check's day.
Staff can also run it right away with /clan-staff maintenance run-check."""
import asyncio
import logging
from datetime import datetime, time, timedelta, timezone

import discord
from discord.ext import tasks

from .applications import Applications
from .config import Config
from .name_changes import NameChanges
from .names import normalize, same_name
from .offboarding import STATUSES
from .sheets import POINT_SUBMISSIONS, Sheet
from .uptime import Uptime
from .wom import Wom, WomError
from . import naming
from . import point_logic as pl
from .weekly_logic import parse_date

log = logging.getLogger("clanbot.nightly")

RUN_AT = time(3, 30, tzinfo=timezone.utc)  # 03:30 UK time in winter, 04:30 in summer
RUN_DAY = 0  # the check runs on Mondays
PERIOD = timedelta(days=7)  # the uptime report covers the week since the last check
CHECK_STEP = "weekly_check"  # Weekly Log: the check ran that day, so a missed Monday is caught up
RATE_LIMIT_ATTEMPTS = 3   # a step that hits the WOM rate limit is tried this often before it shows as failed
RATE_LIMIT_PAUSE = 90     # seconds between those tries (WOM counts its limit per minute)
WOM_PAGES = 4                             # 200 latest name changes of the group
ACTIVE = {"active", "trial"}              # Members-tab statuses that count as in the clan
DATES_SHOWN = 15                          # wrong dates listed in the summary; the rest is counted


class Nightly:
    """The weekly maintenance job; started by the bot at start-up, looks every day at RUN_AT: on RUN_DAY the whole
    check, on the 1st of the month (another day) only the monthly rank messages."""

    summary = None  # the Summary tab (summary.py): rewritten every 15 minutes by its own loop

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, wom: Wom, apps: Applications,
                 names: NameChanges, uptime: Uptime, ranks, offboarding=None):
        self.client, self.config, self.sheet, self.wom, self.apps, self.names = client, config, sheet, wom, apps, names
        self.uptime, self.ranks, self.offboarding = uptime, ranks, offboarding
        self.milestones = None  # the max total level check (__main__ sets it unless switched off)
        self.loop = tasks.loop(time=RUN_AT)(self.daily)
        self.loop.before_loop(self.client.wait_until_ready)

    async def daily(self):
        """Every day at RUN_AT: the whole check on RUN_DAY; on the 1st of the month, when that's another day, only the
        monthly rank messages."""
        now = datetime.now(timezone.utc)
        if now.weekday() == RUN_DAY or await self._missed(now):
            await self.run()
        elif now.day == 1 and self.config.on("ranks"):
            await self.monthly_only(now)

    async def _missed(self, now: datetime) -> bool:
        """The bot was down at RUN_AT on Monday: the check runs on the next day instead of a week later."""
        try:
            runs = [parse_date(r.get("week_start", "")) for r in await self.sheet.weekly_log()
                    if r.get("step") == CHECK_STEP]
        except Exception:
            log.exception("Weekly Log not read; no catch-up of the weekly check")
            return False
        last = max((d for d in runs if d), default=None)
        return last is not None and (now.date() - last).days > 7

    async def monthly_only(self, now: datetime):
        """The 1st of the month on a day without the check: who maxed, the private rank reminders and the
        congratulations in general chat, with a short summary in Staff notifications."""
        text = await self._step("Monthly rank messages", lambda: self._monthly(now))
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is not None:
            await channel.send(embed=discord.Embed(title="Monthly rank messages", description=text,
                                                   colour=discord.Colour.dark_grey()),
                               allowed_mentions=discord.AllowedMentions.none())

    async def run(self) -> discord.Embed:
        """Report the uptime, run the steps and post the summary in the staff notifications channel (also
        returned for the command). A step that fails is shown as failed in the summary; the other steps still run."""
        fields = []
        for name, step in (("Bot uptime", self._uptime), ("Points merged", self._merge),
                           ("Name changes (Wise Old Man)", self._wom_names),
                           ("Alt names outside the WOM group", self.names.check_alts_outside_group),
                           ("Nicknames corrected", self._nicknames),
                           ("Not in the WOM group", self._not_in_wom), ("Dates to fix", self._dates),
                           ("Rank-ups", self._ranks), ("Rank differences", self._rank_differences)):
            fields.append((name, await self._step(name, step)))
        try:  # the Members dropdowns follow the Ranks tab
            await self.update_dropdowns()
        except Exception:
            log.exception("Members dropdowns not updated")
        # Discord allows 6000 characters per message: a long night is split over more than one embed and message
        embeds = [discord.Embed(title="Weekly check", colour=discord.Colour.dark_grey())]
        for name, value in fields:
            if len(embeds[-1]) + len(name) + len(value) > 5800:
                embeds.append(discord.Embed(title="Weekly check (continued)", colour=discord.Colour.dark_grey()))
            embeds[-1].add_field(name=name, value=value or "-", inline=False)
        messages, current = [], []
        for embed in embeds:
            if current and (sum(len(e) for e in current) + len(embed) > 5900 or len(current) == 10):
                messages.append(current)
                current = []
            current.append(embed)
        messages.append(current)
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        for part in messages:
            try:  # a failed post must not stop the loop for good
                if channel is None:
                    log.warning("STAFF_NOTIFY_CHANNEL_ID not set; weekly check not posted")
                    break
                await channel.send(embeds=part, allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                log.exception("Weekly check summary not posted")
        try:
            await self.sheet.add_weekly_log(datetime.now(timezone.utc).date().isoformat(), CHECK_STEP)
        except Exception:
            log.exception("Weekly check not logged")
        return embeds[0]

    async def _step(self, name: str, step) -> str:
        """One step's line for the summary. The summary waits until it has everything, so a
        step that fails on the WOM rate limit (after the WOM client's own retries) is tried again after a pause,
        a few times, before it's shown as failed."""
        for attempt in range(RATE_LIMIT_ATTEMPTS):
            try:
                return (await step())[:1024]
            except Exception as e:
                if "rate limit" in str(e).lower() and attempt < RATE_LIMIT_ATTEMPTS - 1:
                    log.info("Weekly check step %s hit the WOM rate limit; trying again in %ss", name, RATE_LIMIT_PAUSE)
                    await asyncio.sleep(RATE_LIMIT_PAUSE)
                    continue
                log.exception("Weekly check step %s failed", name)
                return f"⚠️ failed: {e}"[:1024]
        return "⚠️ failed"

    async def on_message(self, message: discord.Message):
        """Test mode: the bot's own "🧪 test nightly" post runs the weekly check now, "🧪 test inactivity" the
        weekly inactivity check."""
        if (self.config.test_submissions and message.author.id == self.client.user.id
                and message.content.strip() == "🧪 test nightly"):
            await message.delete()
            await self.run()
        elif (self.config.test_submissions and message.author.id == self.client.user.id
              and message.content.strip() == "🧪 test inactivity" and self.offboarding is not None):
            await message.delete()
            await self.offboarding.weekly_inactivity(force=True)

    # ---------- the steps; each returns its line for the summary ----------

    async def _uptime(self) -> str:
        """First line of the summary: since when the bot runs and its connection drops in the last 24 hours."""
        return self.uptime.report(PERIOD)

    async def _merge(self) -> str:
        """Step 1: move old Point Submissions entries into the merged totals of the Points tab."""
        days = int((await self.sheet.point_rules()).get("history_days", 30))
        merged = await self.sheet.merge_old_entries(days)
        if not merged:
            return f"Nothing older than {days} days."
        pvm = sum(m["PvM"] for m in merged.values())
        community = sum(m["Community"] for m in merged.values())
        return (f"{pvm:g} PvM and {community:g} Community points of {len(merged)} members (entries older than "
                f"{days} days).")

    async def _wom_names(self) -> str:
        """Step 2: the hourly WOM name change check, but looking back further (200 changes)."""
        applied = await self.names._check_wom(pages=WOM_PAGES)
        return f"{applied} missed name change(s) applied (see the notices above)." if applied else "None missed."

    async def _nicknames(self) -> str:
        """Step 3: active and trial members whose Discord nickname isn't their in-game name get it corrected."""
        guild = self.client.get_guild(self.config.guild_id)
        try:  # WOM knows the capitals of in-game names; the sheet stores them in lower case
            group = await self.wom.group(self.config.wom_group_id)
            spelled = {normalize(m.display_name): m.display_name for m in group.members}
        except WomError:
            spelled = {}
        changed = []
        for row in await self.sheet.members():
            rsn = row.get("rsn", "")
            member = guild.get_member(int(row["discord_id"])) if row.get("discord_id", "").isdigit() else None
            if row.get("status") not in ACTIVE or not rsn or member is None or same_name(member.display_name, rsn):
                continue
            target = spelled.get(normalize(rsn), rsn)
            old = member.display_name
            if await self.apps.sync_nickname(member, target):
                changed.append(f"{old} → {target}")
        return ", ".join(changed) if changed else "All nicknames match the sheet."

    async def _not_in_wom(self) -> str:
        """Step 4: list active and trial members of the sheet that WOM doesn't have in the clan's group."""
        group = await self.wom.group(self.config.wom_group_id)
        in_group = {normalize(m.display_name) for m in group.members}
        missing = sorted(r["rsn"] for r in await self.sheet.members()
                         if r.get("status") in ACTIVE and r.get("rsn") and normalize(r["rsn"]) not in in_group)
        if not missing:
            return "Everyone active in the sheet is in the WOM group."
        shown = ", ".join(missing[:30]) + (f" … (+{len(missing) - 30} more)" if len(missing) > 30 else "")
        return f"{len(missing)}: {shown}\nChanged their name, left the clan, or the WOM group isn't up to date."

    async def _ranks(self) -> str:
        """Step 6: automatic ranks, and on the 1st of the month the private rank reminders."""
        if not self.config.on("ranks"):
            return "Switched off (FEATURES_OFF)."
        try:  # the pinned rank requirements follow the Ranks tab
            await self.ranks.pin_requirements()
        except Exception:
            log.exception("Rank requirements not updated")
        done = await self.ranks.check_auto()
        text = ("Automatic: " + ", ".join(done) + " (set them in game: see the reminders).") if done \
            else "No automatic rank-ups."
        now = datetime.now(timezone.utc)
        if now.day == 1:
            text += "\n" + await self._monthly(now)
        return text

    async def _monthly(self, now: datetime) -> str:
        """The 1st of the month: who maxed last month, the private rank reminders, the congratulations."""
        lines = []
        if self.milestones is not None:  # who maxed last month, just before the monthly message (one WOM call)
            last_month = (now.date().replace(day=1) - timedelta(days=1)).isoformat()
            maxed = await self.milestones.check(as_of=last_month)
            lines.append(f"Max total level: {maxed} member(s) maxed last month.")
        lines.append(await self.ranks.monthly_reminders())
        lines.append(await self.ranks.monthly_congratulations())
        return "\n".join(lines)

    async def _rank_differences(self) -> str:
        """Step 7: ranks that differ between the sheet, Discord and Wise Old Man."""
        lines = await self.ranks.differences((await self.wom.group(self.config.wom_group_id)).members)
        if not lines:
            return "Sheet, Discord and Wise Old Man agree."
        shown = "\n".join(lines[:20]) + (f"\n… (+{len(lines) - 20} more)" if len(lines) > 20 else "")
        return f"⚠️ {len(lines)} member(s) with a different rank:\n{shown}\nFix the rank where it's wrong."

    async def update_dropdowns(self):
        """The Members tab's rank and status dropdowns: every rank of the Ranks tab, with Minion (trial) and
        the hand ranks such as Staff (HAND_RANKS, not in the Ranks tab), and every status."""
        ranks = [str(r.get("rank", "")).strip() for r in await self.sheet.ranks() if str(r.get("rank", "")).strip()]
        trial = naming.TRIAL_RANK  # lowest first, like the Ranks tab: Minion, the low hand ranks, the tab, Staff, …
        low, high = list(reversed(naming.LOW_HAND_RANKS)), list(reversed(naming.HIGH_HAND_RANKS))
        ranks = [trial] + low + [r for r in ranks if r not in (trial, *low, *high)] + high
        await self.sheet.set_member_dropdowns({"rank": ranks, "status": STATUSES})
        # Point Submissions' category: every value the bot writes
        await self.sheet.set_dropdowns(POINT_SUBMISSIONS, {"category": pl.POINT_CATEGORIES})

    async def _dates(self) -> str:
        """Step 5: list the dates Staff typed in another form than YYYY-MM-DD, so they can fix them."""
        wrong = await self.sheet.non_iso_dates()
        if not wrong:
            return "All dates are written as YYYY-MM-DD."
        lines = [f"{tab} row {row}, {column}: `{value}`" for tab, row, column, value in wrong[:DATES_SHOWN]]
        if len(wrong) > DATES_SHOWN:
            lines.append(f"… (+{len(wrong) - DATES_SHOWN} more)")
        return (f"⚠️ {len(wrong)} date(s) not written as YYYY-MM-DD:\n" + "\n".join(lines)
                + "\nWrite them as YYYY-MM-DD (Point Submissions: YYYY-MM-DD HH:MM). Point entries with such a date "
                "aren't merged until it's fixed.")
