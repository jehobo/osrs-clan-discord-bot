"""Skill of the Week and Boss of the Week. Every 5
minutes the bot checks which weekly step is due (weekly_logic.due_steps) and runs it:
- Monday 11:30 UK (and Tuesday 09:30 again): ping Staff if next week's Boss of the Week isn't set up.
- Tuesday 11:30 UK, one day before: announce the coming week's SoTW skill and BoTW boss(es) in the weekly
  events channel (a plain message) and create the WOM competitions (XP and KC) and the Discord event.
- Wednesday 11:30 UK (game update): the week starts; the BoTW password is posted as a separate message.
- Wednesday 11:10 UK a week later: ask WOM to update every participant; 12:30 UK: hand out the SoTW points.
- Wednesday 11:30 UK a week later (12:30 with a KC reward), once every BoTW review is decided: hand out BoTW points.
The clan agenda (Google Calendar) has one event per week for the running week and the next 5, kept up to
date every hour. Every step is written to the Weekly Log tab, so it runs once even when the bot restarts. A step
that fails is reported once in the staff notifications channel and tried again 5 minutes later."""
import hashlib
import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone

import discord
from discord.ext import tasks

from . import point_logic as pl
from . import weekly_logic as wl
from .agenda import Agenda
from .config import Config
from .leaderboard import Leaderboard, top_three
from .points import Points, background, now_text
from .sheets import Sheet
from .wom import Wom
from . import naming

log = logging.getLogger("clanbot.weekly")

TEST_WEEKLY = re.compile(r"^🧪 test weekly (\d{4}-\d{2}-\d{2} \d{2}:\d{2})$")  # test mode: run as if it's then (UK)
WOM_COMPETITION_URL = "https://wiseoldman.net/competitions/{}"
DEFAULT_SOTW_POINTS = 40  # 40 Community points; Point Rules "sotw_points" overrides it
LOCATION = "Gielinor"     # location of the Discord and clan agenda events
CALENDAR_EVERY = 3600     # seconds between clan agenda checks
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


class _LookupFailed(Exception):
    """Wise Old Man couldn't tell which competitions the clan's group has (it says nothing about them existing)."""


def _not_created(title: str, error: Exception) -> str:
    """The note for Staff when a week has no WOM competition."""
    return (f"⚠️ WOM competition \"{title}\" not created: {error}. Create it in the clan's group on Wise Old Man by "
            "hand (the bot then finds it and uses it).")


class Weekly:
    """The weekly Skill of the Week / Boss of the Week job; started by the bot at start-up."""

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, wom: Wom, agenda: Agenda,
                 points: Points, leaderboard: Leaderboard):
        self.client, self.config, self.sheet, self.wom, self.agenda, self.points = \
            client, config, sheet, wom, agenda, points
        self.leaderboard = leaderboard
        self._info: dict = {}
        self._botw_rows: list[dict] = []  # the BoTW Weeks tab as read by the last check
        self._tick_lock = asyncio.Lock()  # the loop and /clan-staff weekly run never check at the same time
        self._calendar_checked = 0.0  # when the clan agenda was last brought up to date (time.monotonic)
        self.loop = tasks.loop(minutes=5)(self.tick)
        self.loop.before_loop(self._before_first_tick)

    async def _before_first_tick(self):
        await self.client.wait_until_ready()
        try:
            created = await self.sheet.ensure_weekly_tabs()
            if created:
                log.info("Created the weekly tabs: %s", ", ".join(created))
        except Exception:  # the checks still start; a missing tab shows up as a failed step
            log.exception("Weekly tabs not checked")

    # ---------- the 5-minute check ----------

    async def tick(self, now: datetime | None = None) -> list[str]:
        """Run every weekly step that's due now; returns what was done (for the Staff command and tests). An error
        (sheet or network down) is logged and the next check runs as usual: a loop that raises would stop for good."""
        async with self._tick_lock:
            try:
                return await self._tick(now)
            except Exception as e:
                log.exception("Weekly check failed")
                return [f"check failed ({e}); tried again in 5 minutes"]

    async def _tick(self, now: datetime | None = None) -> list[str]:
        now = now or datetime.now(timezone.utc)
        log_rows = await self.sheet.weekly_log()
        done = {(d, r["step"]) for r in log_rows if (d := wl.parse_date(r.get("week_start", "")))}
        self._info = {(d, r["step"]): r.get("info", "") for r in log_rows
                      if (d := wl.parse_date(r.get("week_start", "")))}
        self._botw_rows = await self.sheet.botw_weeks()
        botw = wl.parse_weeks(self._botw_rows)
        ran = []
        for step, week in wl.due_steps(now, done, set(botw)):
            try:
                result = await getattr(self, f"_{step}")(week, now, botw, done)
                ran.append(f"{step} {week}: {result}")
            except Exception as e:  # report once, try again at the next check
                log.exception("Weekly step %s for %s failed", step, week)
                ran.append(f"{step} {week}: failed ({e})")
                if (week, f"problem:{step}") not in done:
                    try:
                        await self._staff(embed=discord.Embed(
                            title="⚠️ Weekly step failed", colour=discord.Colour.red(),
                            description=f"**{STEP_NAMES.get(step, step)}** for the week of {_day(week, short=True)} "
                                        f"didn't work: {e}\nThe bot tries again every 5 minutes (this message is "
                                        "sent once)."))
                        await self.sheet.add_weekly_log(week.isoformat(), f"problem:{step}", str(e)[:200])
                    except Exception:
                        log.exception("Weekly problem for %s not reported", step)
                    done.add((week, f"problem:{step}"))
        # a Boss of the Week set up after its week was announced: posted now
        announced = {d: info for (d, step), info in self._info.items() if step == "announce"}
        for week in wl.botw_set_later(now, done, announced, botw):
            try:
                ran.append(f"botw_late {week}: {await self._botw_late(week, now, botw)}")
                done.add((week, "botw_late"))
            except Exception:
                log.exception("Late Boss of the Week for %s not posted", week)
        if time.monotonic() - self._calendar_checked >= CALENDAR_EVERY:
            self._calendar_checked = time.monotonic()
            try:
                ran += await self._prune_botw_entries(now, done)
            except Exception:  # tried again an hour later; nothing is deleted before the leaderboard is updated
                log.exception("Old BoTW Entries not removed")
            try:
                ran += await self._sync_calendar(now)
            except Exception as e:  # tried again an hour later; Staff hear about it once a week
                log.exception("Clan agenda not brought up to date")
                current = wl.week_of(now)
                if (current, "problem:calendar") not in done:
                    try:
                        await self._staff(embed=discord.Embed(
                            title="⚠️ Clan agenda not updated", colour=discord.Colour.red(),
                            description=f"The bot couldn't update the Google Calendar events: {e}\nIt tries again "
                                        "every hour."))
                        await self.sheet.add_weekly_log(current.isoformat(), "problem:calendar", str(e)[:200])
                    except Exception:
                        log.exception("Clan agenda problem not reported")
        return ran

    async def on_message(self, message: discord.Message):
        """Test mode: the bot's own "🧪 test weekly 2026-11-04 09:30" post (UK time) runs the check as if it's
        that moment, so a whole week can be tested in minutes."""
        if not (self.config.test_submissions and message.author.id == self.client.user.id):
            return
        m = TEST_WEEKLY.match(message.content.strip())
        if m:
            moment = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=wl.UK)
            ran = await self.tick(moment)
            await message.reply(f"🧪 Weekly check as if it's {m.group(1)} UK:\n" + ("\n".join(ran) or "nothing due"),
                                allowed_mentions=discord.AllowedMentions.none())

    # ---------- the steps (each returns a short result line) ----------

    async def _remind_botw_1(self, week, now, botw, done):
        """Monday 11:30 UK, a day before the announcement: Boss of the Week isn't set up for the coming week."""
        await self._ping_botw_missing(week)
        await self.sheet.add_weekly_log(week.isoformat(), "remind_botw_1")
        return "Staff reminded"

    async def _remind_botw_2(self, week, now, botw, done):
        """Tuesday 09:30 UK, two hours before the announcement, still not set up: remind once more."""
        await self._ping_botw_missing(week)
        await self.sheet.add_weekly_log(week.isoformat(), "remind_botw_2")
        return "Staff reminded again"

    async def _ping_botw_missing(self, week: date):
        announce = wl.announce_at(week)
        await self._staff(content=f"<@&{self.config.staff_role_id}> **Boss of the Week for {_day(week)} isn't "
                                  f"set up yet.** In the sheet tab **BoTW Weeks**, add the **boss(es)** before "
                                  f"**{_day(announce)}, 11:30 UK** (the announcement) and the **BoTW password** "
                                  f"before **{_day(week)}, 11:30 UK** (the bot reads and posts it then). New boss? "
                                  f"Add its drops with `{naming.staff_command('botw drops')}`.", ping=True)

    async def _announce(self, week, now, botw, done):
        """Tuesday 11:30 UK, one day before: set up the WOM competitions and one Discord event for the week
        (BoTW and SoTW together), then post the announcement: title and Staff's message as text, the rest in an
        embed, with the links to the Discord event, the clan agenda event and the WOM competitions."""
        skill = await self._skill_for(week)
        week_botw = botw.get(week)
        all_drops = wl.parse_drops(await self.sheet.botw_drops())
        drops = wl.drops_of(week_botw, all_drops) + wl.kc_rewards(week_botw, all_drops) if week_botw else []
        thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
        rows = self._botw_rows or await self.sheet.botw_weeks()
        message = wl.week_message(rows, week)
        start, end = wl.start_of(week), wl.end_of(week)
        reward = await self._sotw_reward()
        notes, info = [], {"skill": skill.skill if skill else "", "threshold": skill.threshold if skill else ""}
        # set up → in the announcement; "No Boss of the Week" → said so; not set up yet → "decided
        # later", and the bot posts it as soon as it's in the sheet (botw_set_later)
        info["botw"] = "yes" if week_botw and week_botw.bosses else "none" if week_botw else "later"
        links: dict[str, str] = {}
        # Wise Old Man competitions: XP in the skill, KC of the boss(es) (only in the clan's group)
        if skill:
            await self._add_competition("wom", f"Skill of the Week: {skill.skill}", [skill.metric], week, info, links,
                                        notes)
        if week_botw and week_botw.bosses:
            await self._add_competition("botw_wom", f"Boss of the Week: {', '.join(week_botw.bosses)}",
                                        wl.botw_metrics(week_botw.bosses), week, info, links, notes)
        # the week's clan agenda event (normally there for weeks already), so the Discord event can link to it
        try:
            await self._sync_calendar(now, only=week)
            if link := _parse_info(self._info.get((week, "calendar"), "")).get("link"):
                links["agenda"] = link
        except Exception as e:
            notes.append(f"⚠️ Clan agenda event not added: {e}")
        channel = self._events_channel()
        if channel is None:  # checked before anything is created, so a retry doesn't make duplicate events
            raise RuntimeError("WEEKLY_EVENTS_CHANNEL_ID isn't set or the bot can't see that channel")
        title = event_title(skill, week_botw)
        guild = self.client.get_guild(self.config.guild_id)
        existing = next((e for e in guild.scheduled_events if e.name == title and e.end_time == end), None)
        if existing:  # made by an earlier try of this announcement: reuse it
            info["event"], links["event"] = existing.id, existing.url
        elif title:
            try:  # a Discord event can't start in the past: a late announcement starts it in a minute
                event = await guild.create_scheduled_event(
                    name=title, description=event_text(skill, week_botw, reward, message, links),
                    start_time=max(start, datetime.now(timezone.utc) + timedelta(minutes=1)), end_time=end,
                    entity_type=discord.EntityType.external, location=LOCATION,
                    privacy_level=discord.PrivacyLevel.guild_only)
                info["event"], links["event"] = event.id, event.url
            except Exception as e:
                notes.append(f"⚠️ Discord event not created: {e}")
        text, embed = announcement(week, skill, week_botw, drops, thresholds, reward, message, links,
                                   self.config.botw_channel_id, later=info["botw"] == "later")
        await channel.send(text, embed=embed, allowed_mentions=discord.AllowedMentions.none())
        info_text = _info_text(info)
        await self.sheet.add_weekly_log(week.isoformat(), "announce", info_text)
        self._info[(week, "announce")] = info_text
        try:  # the clan agenda event gets the links to the Discord event and the WOM competitions
            await self._sync_calendar(now, only=week)
        except Exception as e:
            notes.append(f"⚠️ Clan agenda event not updated with the links: {e}")
        if notes:
            await self._staff(embed=discord.Embed(title="Weekly announcement: things to fix",
                                                  colour=discord.Colour.orange(), description="\n".join(notes)))
        return "announced" + (f" ({len(notes)} problem(s) reported)" if notes else "")

    async def _start(self, week, now, botw, done):
        """11:30 UK: the week starts; Boss of the Week's password is posted now, not earlier."""
        if (week, "announce") not in done:  # the bot was offline on Tuesday: announce now
            await self._announce(week, now, botw, done)
            done.add((week, "announce"))
            self._info[(week, "announce")] = (await self._log_info(week, "announce"))
        info = _parse_info(self._info.get((week, "announce"), ""))
        week_botw = botw.get(week)
        if week_botw and week_botw.bosses:  # the bosses may have changed since the announcement
            await self._botw_competition(week_botw, info, {})
        ends = discord.utils.format_dt(wl.end_of(week), "F")
        embed = discord.Embed(title="🟢 The week has started!", colour=discord.Colour.green(),
                              description=f"🏁 Ends {ends}")
        if week_botw and week_botw.bosses:
            wom = (f"\n[Wise Old Man competition]({WOM_COMPETITION_URL.format(info['botw_wom'])})"
                   if info.get("botw_wom") else "")
            embed.add_field(name=f"⚔️ Boss of the Week password: {week_botw.password or '(not set!)'}",
                            inline=False, value=f"Boss of the Week: **{', '.join(week_botw.bosses)}**. Show the "
                                                f"password on your screenshot, with the date (clan event plugin).{wom}")
        if info.get("skill"):
            wom = f"\n[Wise Old Man competition]({WOM_COMPETITION_URL.format(info['wom'])})" if info.get("wom") else ""
            embed.add_field(name=f"📈 Skill of the Week · {info['skill']}", inline=False,
                            value=f"Gain **{int(info['threshold']):,} XP** before the end.{wom}")
        if info.get("event"):
            embed.add_field(name="🔗 Links", inline=False, value=f"[{LINK_NAMES['event']}](https://discord.com/"
                                                                  f"events/{self.config.guild_id}/{info['event']})")
        await self._events_channel().send(embed=embed)
        await self.sheet.add_weekly_log(week.isoformat(), "start", _info_text(info))
        if week_botw and week_botw.bosses and not week_botw.password:
            await self._staff(content=f"<@&{self.config.staff_role_id}> Boss of the Week started without a "
                                      f"password: add it with `{naming.staff_command('botw password')}` (it's posted "
                                      "in the events channel right away).", ping=True)
        return "started"

    async def _botw_late(self, week, now, botw) -> str:
        """The week was announced before its Boss of the Week was set up ("decided at a later moment"): post the Boss of
        the Week now in the events channel, with its drops, rewards and how to take part, the password when the week
        already started, make its WOM competition (KC count from then on if the week already started), and give the
        week's Discord event the bosses too."""
        week_botw = botw[week]
        all_drops = wl.parse_drops(await self.sheet.botw_drops())
        drops = wl.drops_of(week_botw, all_drops) + wl.kc_rewards(week_botw, all_drops)
        thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
        message = wl.week_message(self._botw_rows or await self.sheet.botw_weeks(), week)
        info = _parse_info(self._info.get((week, "announce"), ""))
        links = {}
        if info.get("event"):
            links["event"] = f"https://discord.com/events/{self.config.guild_id}/{info['event']}"
        if link := _parse_info(self._info.get((week, "calendar"), "")).get("link"):
            links["agenda"] = link
        if info.get("wom"):
            links["wom"] = WOM_COMPETITION_URL.format(info["wom"])
        await self._botw_competition(week_botw, info, links)
        _, embed = announcement(week, None, week_botw, drops, thresholds, 0, "", links, self.config.botw_channel_id)
        started = now >= wl.start_of(week)
        if started and week_botw.password:
            embed.add_field(name=f"🔑 Password: {week_botw.password}", inline=False,
                            value="Show it on your screenshot, with the date (clan event plugin).")
        text = f"# ⚔️ Boss of the Week: {', '.join(week_botw.bosses)}" + (f"\n{message}" if message else "")
        await self._events_channel().send(text[:2000], embed=embed, allowed_mentions=discord.AllowedMentions.none())
        if info.get("event"):  # the week's Discord event names the bosses too
            try:
                guild = self.client.get_guild(self.config.guild_id)
                event = guild.get_scheduled_event(int(info["event"])) or await guild.fetch_scheduled_event(
                    int(info["event"]))
                skill = next((s for s in wl.parse_rotation(await self.sheet.sotw_rotation())
                              if s.skill == info.get("skill")), None)
                await event.edit(name=event_title(skill, week_botw), description=event_text(
                    skill, week_botw, await self._sotw_reward(), message, links))
            except Exception:
                log.exception("Discord event of %s not updated with the Boss of the Week", week)
        await self.sheet.add_weekly_log(week.isoformat(), "botw_late", ", ".join(week_botw.bosses))
        return "posted"

    async def _sotw_update(self, week, now, botw, done):
        """20 minutes before the end: ask WOM to update everyone, so their last XP and KC count. Both
        competitions have the whole group in them and WOM updates everything of a player at once, so asking it for one
        of them is enough."""
        info = _parse_info(self._info.get((week, "start"), ""))
        wom_id = info.get("wom") or (info.get("skill") and await self._find_competition([info["skill"].lower()],
                                                                                          week))
        if not wom_id and week in botw and botw[week].bosses:
            wom_id = await self._find_competition(wl.botw_metrics(botw[week].bosses), week)
        if wom_id:  # also a competition Staff made by hand when the bot couldn't
            message = await self.wom.update_all(int(wom_id), self.config.wom_verification_code)
            await self.sheet.add_weekly_log(week.isoformat(), "sotw_update", message[:200])
            return message or "WOM asked to update"
        await self.sheet.add_weekly_log(week.isoformat(), "sotw_update", "no WOM competition")
        return "no WOM competition"

    async def _sotw_finish(self, week, now, botw, done):
        """After the update: everyone above the skill's XP threshold gets the SoTW Community points."""
        info = _parse_info(self._info.get((week, "start"), ""))
        if not info.get("skill"):
            await self.sheet.add_weekly_log(week.isoformat(), "sotw_finish", "no skill that week")
            return "no Skill of the Week that week"
        wom_id = info.get("wom") or await self._find_competition([info["skill"].lower()], week)
        if not wom_id:
            raise RuntimeError(f"no Wise Old Man competition found for {info['skill']}")
        if await self._already_paid("sotw", week):
            await self.sheet.add_weekly_log(week.isoformat(), "sotw_finish",
                                            "already paid (found in Point Submissions)")
            return "already paid"
        threshold = int(info["threshold"])
        gains = await self.wom.competition_gains(int(wom_id))
        winners, unknown, inactive = wl.sotw_winners(gains, await self.sheet.members(), threshold)
        reward = await self._sotw_reward()
        link = WOM_COMPETITION_URL.format(wom_id)
        entries = [{"date": now_text(), "discord_id": row["discord_id"], "rsn": row.get("rsn", ""),
                    "type": pl.COMMUNITY, "amount": reward, "category": "sotw",
                    "reason": f"Skill of the Week {info['skill']} ({week}): {xp:,} XP", "source": link,
                    "staff_id": ""} for row, xp in winners]
        ids = await self.sheet.add_point_entries(entries) if entries else []
        self._rank_check(entries)
        await self.sheet.add_weekly_log(week.isoformat(), "sotw_finish", f"{len(entries)} members, rows "
                                                                         f"{ids[0] + '–' + ids[-1] if ids else '-'}")
        lines = [f"• {row['rsn']} (<@{row['discord_id']}>): {xp:,} XP → **{reward} Community**"
                 for row, xp in winners]
        total = (f"\n\n**Handed out: {reward * len(winners)} Community points to {len(winners)} member(s)** "
                 "(Skill of the Week event points, category `sotw` in Point Submissions)") if winners else ""
        embed = discord.Embed(title=f"✅ Skill of the Week {info['skill']}: points handed out",
                              colour=discord.Colour.green(),
                              description=(f"📈 **Event: Skill of the Week** · week of {_day(week, short=True)} · "
                                           f"threshold {threshold:,} XP · [WOM competition]({link})\n\n"
                                           + ("\n".join(lines) or "Nobody reached the threshold.") + total)[:4000])
        if unknown:
            embed.add_field(name="Reached it, but not in the Members tab (no points)", inline=False,
                            value=", ".join(f"{n} ({xp:,})" for n, xp in unknown)[:1024])
        if inactive:
            embed.add_field(name="Reached it, but not active (no points)", inline=False,
                            value=", ".join(f"{n} ({xp:,})" for n, xp in inactive)[:1024])
        if ids:
            embed.set_footer(text=f"Point Submissions rows {ids[0]}–{ids[-1]}")
        await self._staff(embed=embed)
        # the in-game skill icon: the top scorer(s) above the threshold; only for a clan that gives skill icons
        # (column icon_rank of SoTW Rotation filled in)
        rotation = wl.parse_rotation(await self.sheet.sotw_rotation())
        skill = next((s for s in rotation if s.skill.lower() == info["skill"].lower()), None)
        if any(s.icon for s in rotation):
            icon = f"{skill.icon} icon" if skill and skill.icon else f"{info['skill']} skill icon"
            await self._icon_swap(week, "sotw", f"Skill of the Week ({info['skill']})", icon,
                                  wl.top_scorers([(row, xp) for row, xp in winners]))
        # who got points: in the week's combined results text for Staff (step "results")
        return f"{len(entries)} member(s) got {reward} Community"

    async def _botw_finish(self, week, now, botw, done):
        """After the late submissions, and only when every BoTW review of the week is decided: BoTW
        score → PvM and Community points per the thresholds, with a summary for Staff."""
        if not botw[week].bosses:  # "No Boss of the Week" that week: nothing to hand out
            await self.sheet.add_weekly_log(week.isoformat(), "botw_finish", "no Boss of the Week that week")
            return "no Boss of the Week that week"
        open_reviews = await self.points.open_botw_reviews(week.isoformat())
        if open_reviews:
            today = datetime.now(wl.UK).date().isoformat()
            if (week, f"botw_waiting:{today}") not in done:  # one reminder a day
                await self._staff(embed=discord.Embed(
                    title=f"Boss of the Week of {_day(week, short=True)}: waiting for {len(open_reviews)} review(s)",
                    colour=discord.Colour.orange(),
                    description=_open_reviews_text(open_reviews)))
                await self.sheet.add_weekly_log(week.isoformat(), f"botw_waiting:{today}", str(len(open_reviews)))
            return f"waiting for {len(open_reviews)} review(s)"
        if await self._already_paid("botw", week):
            await self.sheet.add_weekly_log(week.isoformat(), "botw_finish",
                                            "already paid (found in Point Submissions)")
            return "already paid"
        rewards = wl.kc_rewards(botw[week], wl.parse_drops(await self.sheet.botw_drops()))
        if rewards and now < wl.end_of(week) + wl.SOTW_PAYOUT_AFTER:
            return "waiting for the final KC on Wise Old Man"
        kc_lines = await self._give_kc_points(botw[week], rewards) if rewards else []
        botw_entries = await self.sheet.botw_entries()
        scores = wl.tally(botw_entries, week)
        thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
        members = {r["discord_id"]: r for r in await self.sheet.members()}
        bosses = ", ".join(botw[week].bosses)
        entries, lines, below = [], [], []
        # one list, highest first, the top 3 with medals and the week's winner marked; no total
        top = top_three(botw_entries, week)
        places = {m: place for place, m, _ in top}
        for member, score in sorted(scores.items(), key=lambda s: -s[1]):
            rsn = members.get(member, {}).get("rsn") or member
            reward = wl.reward_for(score, thresholds)
            if reward is None:
                below.append(f"{rsn} ({score})")
                continue
            for point_type, amount in ((pl.PVM, reward.pvm), (pl.COMMUNITY, reward.community)):
                if amount:
                    entries.append({"date": now_text(), "discord_id": member, "rsn": rsn, "type": point_type,
                                    "amount": amount, "category": "botw", "staff_id": "",
                                    "reason": f"Boss of the Week {bosses} ({week}): {score} BoTW points",
                                    "source": f"BoTW threshold {reward.botw_points}"})
            place = places.get(member)
            lines.append(f"{MEDALS.get(place, '•')} {rsn} (<@{member}>): **{score}** BoTW points → "
                         f"**{reward.pvm} PvM + {reward.community} Community**"
                         + (" · **wins this Boss of the Week** (+1 win on the leaderboard)" if place == 1 else ""))
        ids = await self.sheet.add_point_entries(entries) if entries else []
        self._rank_check(entries)
        await self.sheet.add_weekly_log(week.isoformat(), "botw_finish", f"{len(lines)} members, rows "
                                                                         f"{ids[0] + '–' + ids[-1] if ids else '-'}")
        embed = discord.Embed(title=f"✅ Boss of the Week {bosses}: points handed out", colour=discord.Colour.green(),
                              description=(f"⚔️ **Event: Boss of the Week** · week of {_day(week, short=True)}\n\n"
                                           + ("\n".join(lines) or "Nobody reached a threshold.")
                                           + ("\n\nCategory `botw` in Point Submissions." if lines else ""))[:4000])
        if below:
            embed.add_field(name="Below the lowest threshold (no points)", value=", ".join(below)[:1024], inline=False)
        if kc_lines:
            embed.add_field(name="🎯 Kill count points (counted above)", value="\n".join(kc_lines)[:1024], inline=False)
        try:
            embed.add_field(name="Leaderboard updated", value=await self.leaderboard.update(), inline=False)
        except Exception as e:
            log.exception("BoTW leaderboard not updated")
            embed.add_field(name="⚠️ Leaderboard not updated", value=str(e)[:1000], inline=False)
        if ids:
            embed.set_footer(text=f"Point Submissions rows {ids[0]}–{ids[-1]}")
        await self._staff(embed=embed)
        # the in-game Boss of the Week icon: the top scorer(s) who reached a threshold; only for a clan that gives
        # one (BOTW_WINNER_RANK in .env)
        if naming.BOTW_WINNER_RANK:
            qualified = [(members.get(m) or {"discord_id": m, "rsn": m}, score) for m, score in scores.items()
                         if wl.reward_for(score, thresholds) is not None]
            await self._icon_swap(week, "botw", f"Boss of the Week ({bosses})", f"{naming.BOTW_WINNER_RANK} icon",
                                  wl.top_scorers(qualified))
        # the results: in the week's combined results text for Staff (step "results")
        return f"{len(lines)} member(s) rewarded"

    async def _give_kc_points(self, week_botw: wl.BotwWeek, rewards: list[wl.Drop]) -> list[str]:
        """The week's KC rewards: everyone with at least that many kills of the boss gets the BoTW
        points once, as a BoTW Entries row (role "kc"), so the score, thresholds and leaderboard count them. A row
        that's already there (an earlier try) isn't added again. Returns the lines for the Staff summary."""
        week = week_botw.week
        wom_id = await self._find_competition(wl.botw_metrics(week_botw.bosses), week)
        if not wom_id:
            raise RuntimeError("no Wise Old Man competition found for the KC points. To pay out without them, remove "
                               "the KC row(s) of this week's boss(es) from BoTW Drops")
        members = await self.sheet.members()
        given = {(e.get("boss"), e.get("item"), e.get("discord_id")) for e in await self.sheet.botw_entries()
                 if e.get("role") == "kc" and wl.parse_date(e.get("week_start", "")) == week}
        entries, lines = [], []
        for reward in rewards:
            gains = await self.wom.competition_gains(int(wom_id), wl.botw_metrics([reward.boss]))
            reached, unknown, inactive = wl.sotw_winners(gains, members, reward.kc)
            for row, _ in reached:
                key = (reward.boss, reward.item, row["discord_id"])
                if key not in given:
                    given.add(key)
                    entries.append({"week_start": week.isoformat(), "date": now_text(), "discord_id": row["discord_id"],
                                    "rsn": row.get("rsn", ""), "boss": reward.boss, "item": reward.item, "role": "kc",
                                    "botw_points": reward.points, "source": WOM_COMPETITION_URL.format(wom_id),
                                    "staff_id": ""})
            line = f"{reward.boss} · {reward.item}: {len(reached)} member(s) got **{reward.points}** BoTW points"
            if missed := unknown + inactive:
                line += f"; no points (not in Members or not active): {', '.join(f'{n} ({kc})' for n, kc in missed)}"
            lines.append(line)
        if entries:
            await self.sheet.add_botw_entries(entries)
        return lines

    def _rank_check(self, entries: list[dict]):
        """After a payout: the automatic rank check (Corporal, Sergeant) for everyone who got points, like after a
        Staff approval (a member who reached Corporal through the BoTW points waited for the
        weekly check). In the background; it never stops the payout."""
        check = getattr(self.points, "after_points", None) if self.points else None
        if check and entries:
            background(check({e["discord_id"] for e in entries}))

    async def _results(self, week, now, botw, done):
        """Once all of the week is known (the SoTW points and the BoTW points, which wait for every BoTW review), the
        results text: Skill of the Week and Boss of the Week with a divider in between. Each part
        only when it was held and handed out. It goes to Staff notifications to copy; Staff post it in general chat."""
        members = await self.sheet.members()
        by_id = {r.get("discord_id"): r for r in members}
        points = naming.command("points check")
        sections = []
        info = _parse_info(self._info.get((week, "start"), ""))
        if (week, "sotw_finish") in done and info.get("skill"):
            wom_id = info.get("wom") or await self._find_competition([info["skill"].lower()], week)
            if wom_id:
                threshold = int(info["threshold"])
                winners, _, _ = wl.sotw_winners(await self.wom.competition_gains(int(wom_id)), members, threshold)
                sections.append(wl.sotw_results(
                    info["skill"], week, [(r["discord_id"], r.get("rsn", ""), xp) for r, xp in winners], threshold,
                    await self._sotw_reward(), WOM_COMPETITION_URL.format(wom_id), points))
        week_botw = botw.get(week)
        if week_botw and week_botw.bosses and (week, "botw_finish") in done:
            thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
            scores = wl.tally(await self.sheet.botw_entries(), week)
            ranked = [(m, (by_id.get(m) or {}).get("rsn") or m, score, wl.reward_for(score, thresholds))
                      for m, score in sorted(scores.items(), key=lambda s: -s[1])]
            if ranked:
                kc, link = await self._botw_kc(week_botw, members)
                sections.append(wl.botw_results(", ".join(week_botw.bosses), week, ranked, thresholds, points,
                                                kc, link))
        await self._results_for_staff(week, sections)
        await self.sheet.add_weekly_log(week.isoformat(), "results", f"{len(sections)} part(s)")
        return f"results ready for Staff ({len(sections)} part(s))" if sections else "nothing to post"

    async def _botw_kc(self, week_botw: wl.BotwWeek, members: list[dict]) -> tuple[list[tuple[str, int]], str]:
        """([(discord id, kills this week)], most first; link) from the week's WOM competition for its boss(es). Only
        shown (the KC points are given in botw_finish), so without WOM the results simply go out without them."""
        try:
            wom_id = await self._find_competition(wl.botw_metrics(week_botw.bosses), week_botw.week)
            if not wom_id:
                return [], ""
            killers, _, _ = wl.sotw_winners(await self.wom.competition_gains(int(wom_id)), members, 1)
            return [(row["discord_id"], kc) for row, kc in killers], WOM_COMPETITION_URL.format(wom_id)
        except Exception:
            log.exception("Boss of the Week KC of %s not read", week_botw.week)
            return [], ""

    async def _results_for_staff(self, week, sections: list[tuple[str, str]]):
        """The week's results as text to copy, in Staff notifications (Staff post the
        announcement in general chat by hand; the bot never posts it there). The text sits in code blocks, so the
        Discord copy button takes it with its formatting and mentions (<@id>), which ping once Staff post it. Split
        over more messages only when longer than Discord allows."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None or not sections:
            return
        text = f"\n\n{wl.RESULTS_DIVIDER}\n\n".join(f"## {title}\n{body}" for title, body in sections)
        parts = wl.split_message(text, 2000 - len("```\n\n```"))
        head = (f"📋 **Weekly results, week of {week.day} {week:%b}: ready to post.** Copy the text below (copy "
                "button at the top right of the block) and post it in general chat yourself; the bot doesn't post it."
                + (f" It's in {len(parts)} parts: post them in this order." if len(parts) > 1 else ""))
        try:
            await channel.send(head, allowed_mentions=discord.AllowedMentions.none())
            for part in parts:
                await channel.send(f"```\n{part}\n```", allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.exception("Weekly results not posted in Staff notifications")

    async def _icon_swap(self, week: date, event: str, label: str, icon: str, winners: list[dict]):
        """After a week: tell Staff to give the winner(s) the event's in-game icon and to give the
        previous winner(s) their normal rank back. The winners go in the Weekly Log (step "<event>_winner"), so the
        next week knows who had the icon."""
        step = f"{event}_winner"
        earlier = [r for r in await self.sheet.weekly_log()
                   if r.get("step") == step and (wl.parse_date(r.get("week_start", "")) or week) < week]
        latest = max(earlier, key=lambda r: wl.parse_date(r.get("week_start", "")), default=None)
        members = {r.get("discord_id"): r for r in await self.sheet.members()}
        previous = [(did, members.get(did, {}).get("rsn") or rsn, members.get(did, {}).get("rank") or "?")
                    for did, rsn in wl.parse_winners(latest.get("info", "") if latest else "")]
        lines = wl.icon_swap_lines(label, [(w["discord_id"], w.get("rsn", "")) for w in winners], previous, icon)
        await self.sheet.add_weekly_log(week.isoformat(), step, wl.winners_info(winners))
        await self._staff(embed=discord.Embed(title=f"🎖️ In-game icon: {label}", colour=discord.Colour.gold(),
                                              description="\n".join(lines)[:4000]))

    # ---------- helpers ----------

    async def _sotw_reward(self) -> int:
        """Community points for reaching the SoTW threshold: Point Rules "sotw_points", else 40."""
        return int((await self.sheet.point_rules()).get("sotw_points", DEFAULT_SOTW_POINTS))

    async def _skill_for(self, week: date) -> wl.RotationSkill | None:
        """The week's skill: the one after last week's in the rotation (the first one when there's no history)."""
        return wl.next_skill(wl.parse_rotation(await self.sheet.sotw_rotation()), self._previous_skill(week))

    async def _prune_botw_entries(self, now: datetime, done: set) -> list[str]:
        """BoTW Entries of a week are deleted 4 weeks after it ended, once its points were handed out. The
        leaderboard is updated first, so it holds that week's points per member before the entries go."""
        weeks = {d for e in await self.sheet.botw_entries() if (d := wl.parse_date(e.get("week_start", "")))
                 and wl.end_of(d) + wl.BOTW_ENTRIES_KEPT <= now and (d, "botw_finish") in done}
        if not weeks:
            return []
        await self.leaderboard.update()
        removed = await self.sheet.delete_botw_entries({w.isoformat() for w in weeks})
        for week in sorted(weeks):
            await self.sheet.add_weekly_log(week.isoformat(), "botw_entries_removed", f"{removed} rows (all weeks)")
        return [f"BoTW Entries of {', '.join(w.isoformat() for w in sorted(weeks))} removed ({removed} rows)"]

    def _previous_skill(self, week: date) -> str | None:
        """The skill of the latest earlier week that was announced with one (Weekly Log)."""
        for back in range(1, 6):
            info = _parse_info(self._info.get((week - back * wl.WEEK, "announce"), ""))
            if info.get("skill"):
                return info["skill"]
        return None

    async def _sync_calendar(self, now: datetime, only: date | None = None) -> list[str]:
        """The clan agenda: one event per week, "BoTW / SoTW: <boss> · <skill>", for the running week and
        the next 5. A week that isn't there yet is added; a week whose boss, skill, Staff message or links changed
        is updated (a fingerprint in the Weekly Log, step "calendar", tells). Coming skills follow the rotation."""
        if not self.agenda.enabled:
            return []
        current = wl.week_of(now)
        weeks = [only] if only else [current + i * wl.WEEK for i in range(wl.CALENDAR_WEEKS + 1)
                                     if i or (current, "announce") in self._info]  # running week: as announced
        rows = self._botw_rows or await self.sheet.botw_weeks()
        botw = wl.parse_weeks(rows)
        announced = {w: _parse_info(self._info.get((w, "announce"), "")) for w in weeks}
        skills = wl.skills_ahead(wl.parse_rotation(await self.sheet.sotw_rotation()), self._previous_skill(min(weeks)),
                                 weeks, {w: a.get("skill", "") for w, a in announced.items()})
        reward = await self._sotw_reward()
        changed = []
        for week in weeks:
            skill, week_botw, ann = skills.get(week), botw.get(week), announced[week]
            title = event_title(skill, week_botw)
            if not title:
                continue
            links = {}
            if ann.get("event"):
                links["event"] = f"https://discord.com/events/{self.config.guild_id}/{ann['event']}"
            links |= {k: WOM_COMPETITION_URL.format(ann[k]) for k in ("wom", "botw_wom") if ann.get(k)}
            text = event_text(skill, week_botw, reward, wl.week_message(rows, week), links,
                              ("event", "wom", "botw_wom"), limit=8000)
            fingerprint = hashlib.sha1(f"{title}\n{text}".encode()).hexdigest()[:10]
            known = _parse_info(self._info.get((week, "calendar"), ""))
            if not known and ann.get("cal"):  # made by an earlier version, together with the announcement
                known = {"cal": ann["cal"]}
            if known.get("sig") == fingerprint:
                continue
            start, end = wl.start_of(week), wl.end_of(week)
            if known.get("cal"):
                link = await self.agenda.update_event(known["cal"], title, text, start, end, LOCATION)
            else:
                known["cal"], link = await self.agenda.add_event(title, text, start, end, LOCATION)
            info = _info_text({"cal": known["cal"], "sig": fingerprint, "link": link})
            await self.sheet.add_weekly_log(week.isoformat(), "calendar", info)
            self._info[(week, "calendar")] = info
            changed.append(f"calendar {week}: {title}")
        return changed

    async def _add_competition(self, key: str, title: str, metrics: list[str], week: date, info: dict, links: dict,
                               notes: list[str]):
        """Make (or find) a WOM competition of the week and put it in info and links under `key`; when that fails the
        announcement still goes out and Staff get a note."""
        try:
            info[key] = await self._competition(title, metrics, week)
            links[key] = WOM_COMPETITION_URL.format(info[key])
        except _LookupFailed as e:
            if info.get(key):  # already announced with a competition: that link stays
                links[key] = WOM_COMPETITION_URL.format(info[key])
                notes.append(f"⚠️ WOM competition \"{title}\" couldn't be checked: {e}. The competition from the "
                             f"announcement stays linked: {links[key]}. Nothing to do, unless the boss was changed "
                             "after the announcement: then check that it's the right one.")
            else:
                notes.append(_not_created(title, e))
        except Exception as e:
            notes.append(_not_created(title, e))

    async def _botw_competition(self, week_botw: wl.BotwWeek, info: dict, links: dict):
        """After the announcement: make or find the competition of the bosses as they are now. A new one goes in a new
        announce row (the newest counts: the start post and the clan agenda link it); trouble goes to Staff."""
        week, before, notes = week_botw.week, info.get("botw_wom"), []
        await self._add_competition("botw_wom", f"Boss of the Week: {', '.join(week_botw.bosses)}",
                                    wl.botw_metrics(week_botw.bosses), week, info, links, notes)
        if str(info.get("botw_wom", "")) != str(before or ""):
            info_text = _info_text(info)
            await self.sheet.add_weekly_log(week.isoformat(), "announce", info_text)
            self._info[(week, "announce")] = info_text
        if notes:
            await self._staff(embed=discord.Embed(title="Boss of the Week: things to fix",
                                                  colour=discord.Colour.orange(), description="\n".join(notes)))

    async def _competition(self, title: str, metrics: list[str], week: date) -> int:
        """A WOM competition of the week, always in the clan's group: one Staff already made, or a new one."""
        try:
            existing = await self._find_competition(metrics, week)
        except Exception as e:
            raise _LookupFailed(str(e)) from e
        if existing:
            return existing
        if not self.config.wom_verification_code:
            raise RuntimeError("WOM_VERIFICATION_CODE isn't set")
        # WOM refuses a start in the past: in a week that already started, the competition starts in 2 minutes
        starts = max(wl.start_of(week), datetime.now(timezone.utc) + timedelta(minutes=2))
        return await self.wom.create_competition(title, metrics, starts, wl.end_of(week), self.config.wom_group_id,
                                                 self.config.wom_verification_code)

    async def _find_competition(self, metrics: list[str], week: date) -> int | None:
        """The group's competition for these metrics (or some of them, when Staff made it by hand) that starts
        with the week, or was made during it and ends with it; the one with the most of these metrics. A longer one
        that began earlier never counts: its gains would be paid out as this week's."""
        found = []
        for c in await self.wom.group_competitions(self.config.wom_group_id):
            starts, ends = (datetime.fromisoformat(c[k].replace("Z", "+00:00")) for k in ("startsAt", "endsAt"))
            if {m["metric"] for m in c["metrics"]} <= set(metrics) and (
                    abs(starts - wl.start_of(week)) < timedelta(hours=12)
                    or starts > wl.start_of(week) and abs(ends - wl.end_of(week)) < timedelta(hours=12)):
                found.append(c)
        return max(found, key=lambda c: len(c["metrics"]))["id"] if found else None

    async def _log_info(self, week: date, step: str) -> str:
        rows = await self.sheet.weekly_log()
        return next((r.get("info", "") for r in reversed(rows)
                     if wl.parse_date(r.get("week_start", "")) == week and r.get("step") == step), "")

    async def _already_paid(self, category: str, week) -> bool:
        """A payout row of this event and week is already in Point Submissions (an earlier try wrote the points but
        not its Weekly Log row): don't pay twice."""
        tag = f"({week.isoformat()})"
        return any(e.get("category") == category and tag in str(e.get("reason", ""))
                   for e in await self.sheet.point_entries())

    def _events_channel(self) -> discord.abc.Messageable:
        channel = self.client.get_channel(self.config.weekly_events_channel_id or 0)
        if channel is None:
            raise RuntimeError("WEEKLY_EVENTS_CHANNEL_ID isn't set or the channel can't be found")
        return channel

    async def _staff(self, content: str | None = None, embed: discord.Embed | None = None, ping: bool = False):
        """A message in the staff notifications channel; only reminders ping the Staff role."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None:
            log.warning("Staff notifications channel not found; not posted: %s", content or embed.title)
            return
        mentions = discord.AllowedMentions(roles=True) if ping else discord.AllowedMentions.none()
        await channel.send(content=content, embed=embed, allowed_mentions=mentions)


STEP_NAMES = {"remind_botw_1": "Boss of the Week reminder", "remind_botw_2": "Boss of the Week reminder",
              "announce": "Weekly announcement", "botw_late": "Boss of the Week (set up later)",
              "start": "Start of the week", "sotw_update": "WOM update",
              "sotw_finish": "Skill of the Week points", "botw_finish": "Boss of the Week points",
              "results": "Weekly results text for Staff"}


LINK_NAMES = {"event": "📅 Discord event", "agenda": "🗓️ Clan agenda",
              "wom": "📈 Wise Old Man Competition Skill of the Week",
              "botw_wom": "⚔️ Wise Old Man Competition Boss of the Week"}


def event_title(skill: wl.RotationSkill | None, botw: wl.BotwWeek | None) -> str:
    """One event for the week: "BoTW / SoTW: Nex · Woodcutting", or only the one there is."""
    parts = [("BoTW", ", ".join(botw.bosses) if botw and botw.bosses else ""), ("SoTW", skill.skill if skill else "")]
    parts = [(kind, name) for kind, name in parts if name]
    if not parts:
        return ""
    return f"{' / '.join(k for k, _ in parts)}: {' · '.join(n for _, n in parts)}"[:100]


def event_text(skill: wl.RotationSkill | None, botw: wl.BotwWeek | None, reward: int, message: str,
               links: dict[str, str], link_keys: tuple[str, ...] = ("wom", "botw_wom", "agenda"),
               limit: int = 1000) -> str:
    """The description of the Discord event and the clan agenda event: Staff's message, both events, the links. Too
    long (Discord: 1000 characters): the message is shortened, never the links."""
    lines = []
    if botw and botw.bosses:
        lines.append(f"⚔️ Boss of the Week: {', '.join(botw.bosses)}. Drops give BoTW points; reach a threshold for "
                     "PvM and Community points. The password is posted at the start (11:30 UK).")
    if skill:
        lines.append(f"📈 Skill of the Week: {skill.skill}. Gain {skill.threshold:,} XP for {reward} Community "
                     "points; Wise Old Man tracks it.")
    lines += [f"{LINK_NAMES[k]}: {links[k]}" for k in link_keys if links.get(k)]
    text = "\n".join(lines)
    return f"{message[:max(0, limit - len(text) - 2)]}\n\n{text}" if message else text


def announcement(week: date, skill: wl.RotationSkill | None, botw: wl.BotwWeek | None, drops: list[wl.Drop],
                 thresholds: list[wl.Threshold], reward: int, message: str, links: dict[str, str],
                 botw_channel_id: int | None, later: bool = False) -> tuple[str, discord.Embed]:
    """The announcement in the events channel, a day before the week: the title and Staff's message
    (BoTW Weeks, column message) as normal text, everything else in an embed under it: when, Skill of the Week,
    Boss of the Week with its drops, rewards and how to take part, and the clickable links."""
    start, end = wl.start_of(week), wl.end_of(week)
    text = f"# {event_title(skill, botw) or 'This week'}" + (f"\n{message}" if message else "")
    embed = discord.Embed(colour=discord.Colour.gold(), description=(
        f"🟢 **Starts** {discord.utils.format_dt(start, 'F')} ({discord.utils.format_dt(start, 'R')})\n"
        f"🏁 **Ends** {discord.utils.format_dt(end, 'F')}"))
    if skill:
        embed.add_field(name=f"📈 Skill of the Week · {skill.skill}", inline=False,
                        value=f"Gain **{skill.threshold:,} XP** → **{reward} Community points**.\nNothing to submit: "
                              "Wise Old Man tracks your XP.")
    if botw and botw.bosses:
        several = len(botw.bosses) > 1
        kills = [d for d in drops if d.kc is not None]
        drops = [d for d in drops if d.kc is None]
        embed.add_field(name=f"⚔️ Boss of the Week · {', '.join(botw.bosses)}", inline=False,
                        value=_fit("BoTW points per drop. The recipient gets them all, the rest of the team half.",
                                   [f"• {d.item}{f' ({d.boss})' if several else ''} · **{d.points}**" for d in drops]
                                   or ["The drop list follows."]))
        if kills:
            embed.add_field(name="🎯 Kill count", inline=False, value=_fit("", [
                f"• {d.item}{f' ({d.boss})' if several else ''} · **{d.points}** BoTW points" for d in kills]
                + ["Once per member, nothing to submit: Wise Old Man counts your kills, and the points are added after "
                   "the week."]))
        if thresholds:
            embed.add_field(name="🏆 Rewards (highest reached counts)", inline=False,
                            value=_fit("", [f"**{t.botw_points}+** BoTW points → {t.pvm} PvM + {t.community} "
                                            "Community" for t in thresholds]))
        embed.add_field(name="📸 How to take part", inline=False,
                        value=f"Post the BoTW form with a screenshot in <#{botw_channel_id}>. Show the **password** "
                              "(posted here when the week starts) and the date (clan event plugin).")
    elif later:  # not set up in time: it follows, it isn't cancelled
        embed.add_field(name="⚔️ Boss of the Week", inline=False,
                        value="The Boss of the Week will be decided at a later moment: it's posted here as soon as "
                              "it's set.")
    else:
        embed.add_field(name="⚔️ Boss of the Week", value="No Boss of the Week this week.", inline=False)
    shown = [f"[{LINK_NAMES[k]}]({links[k]})" for k in ("event", "agenda", "wom", "botw_wom") if links.get(k)]
    if shown:
        embed.add_field(name="🔗 Links", value="\n".join(shown), inline=False)
    return text[:2000], embed


def _fit(head: str, lines: list[str], limit: int = 1024) -> str:
    """A field value: the head and as many lines as fit Discord's limit, with "… and n more"."""
    text = head
    for i, line in enumerate(lines):
        if len(text) + len(line) + 30 > limit:
            return text + f"\n… and {len(lines) - i} more"
        text += ("\n" if text else "") + line
    return text


def _open_reviews_text(open_reviews: list[tuple[str, str]]) -> str:
    """The reminder while BoTW reviews are open: a direct link to every open review."""
    head = "The BoTW points are handed out once every BoTW review of that week is approved or denied. Still open:\n"
    lines, text = [f"• [{label or 'review'}]({url})" for url, label in open_reviews], head
    for i, line in enumerate(lines):
        if len(text) + len(line) > 3900:  # Discord's limit; the count in the title still says how many
            return text + f"… and {len(lines) - i} more in the Staff approvals channel."
        text += line + "\n"
    return text


def _info_text(info: dict) -> str:
    return ";".join(f"{k}={v}" for k, v in info.items() if v not in ("", None))


def _parse_info(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split(";") if "=" in part)


def _day(day, short: bool = False) -> str:
    """"Wednesday 4 November" (or "Wed 4 Nov"), without a leading zero on any system."""
    return f"{day:%a} {day.day} {day:%b}" if short else f"{day:%A} {day.day} {day:%B}"
