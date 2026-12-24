"""Members leaving the clan: kick, ban, unban and
status commands for Staff, and members who left the clan according to Wise Old Man.

- Kick (`/clan-staff member kick`, mostly after an inactivity sweep): status kicked, points kept, kicked from
  the Discord server without a ban, so they may come back and re-apply (accepted again → active with their old
  points). Staff get "Remove (expel) … from the clan" (with the alts still in the clan) with Done in-game, unless
  the WOM group shows they already left the clan. The WOM group is synced with the in-game clan register: the bot
  only reads it to check who is still in the clan, it never takes anyone out.
- Ban (`/clan-staff member ban`, a reason is required): status banned with the reason in the sheet, points
  deleted, banned from the Discord server (they can't come back or re-apply), in-game reminder like a kick.
- Unban: the Discord ban is lifted, status archived, the ban reason cleared; the points stay deleted.
- A clan member banned or unbanned in Discord itself (not with the command): Staff are pinged in
  Staff notifications to give the reason with a button; then the bot does the rest of the ban or unban. For a ban
  the same message lists the member's alts and asks Staff to remove them from the clan in game (Done in-game).
- Status (`/clan-staff member status`): only the sheet's status changes (e.g. a kicked member back to active).
- Left the clan (Wise Old Man, every hour after the name changes): status left (points kept), kicked from the
  Discord server, and Staff are pinged in Staff notifications with what the bot did.
- Inactivity check (weekly, Monday): clan members inactive on both Discord (no post for 12
  months) and Wise Old Man (no XP for 12 months on their own account or any alt), and Discord accounts that aren't
  clan members without a post for 12 months, each list with a kick button (a tick list and confirmation come first).
  Clan members without XP who still post on Discord are fine and not listed; members on break are ignored."""
import logging
import re
from datetime import datetime, time, timedelta, timezone

import discord
from discord.ext import tasks

from .applications import INGAME_FIELD, Applications, InGameView, today
from .config import Config, has_staff_role
from .name_changes import NameChanges
from .names import alts_of, normalize, same_name
from .sheets import Sheet
from .wom import GroupActivity, Wom, WomError
from . import naming

log = logging.getLogger("clanbot.offboarding")

# "on break": told Staff they stopped playing for a while; never kicked by the inactivity sweep,
# back to active when they post a submission (points.back_from_break)
STATUSES = ["active", "trial", "on break", "inactive", "left", "kicked", "banned", "trial-denied", "archived"]
IN_CLAN = {"active", "trial", "on break", "inactive"}  # statuses of people who are still in the clan
LEFT_LOOKBACK = timedelta(days=3)  # WOM "left" events older than this are ignored (the check runs every hour)
INACTIVITY_DAY = 0                    # the inactivity check runs on Mondays
INACTIVITY_AT = time(17, 0, tzinfo=timezone.utc)  # 17:00 UK time in winter, 18:00 in summer (weekly check: 03:30)
INACTIVITY_STEP = "inactivity_check"  # Weekly Log: this week's inactivity check was posted
INACTIVE_AFTER = timedelta(days=365)  # inactivity check: no post in the server for 12 months
SWEEP_VALID = timedelta(days=7)        # the kick buttons work this long (people may become active again)
SWEEP_LISTED = 25                     # names per list in the inactivity post (and Discord's limit for a tick list)
MENTION = re.compile(r"<@!?(\d+)>")
# the "Triggered from" line of the notices (say exactly how it happened)
BOT = f"the {naming.CLAN_NAME} bot's"
FROM_DISCORD = {"ban": f"Banned manually in Discord (from the member list or Server Settings), not through {BOT} "
                       "ban command",
                "unban": f"Unbanned manually in Discord (Server Settings → Bans), not through {BOT} unban command"}
FROM_COMMAND = {"kick": f"Kicked through {BOT} kick command (`{naming.staff_command('member kick')}`)",
                "ban": f"Banned through {BOT} ban command (`{naming.staff_command('member ban')}`)",
                "unban": f"Unbanned through {BOT} unban command (`{naming.staff_command('member unban')}`)",
                "status": f"Changed through {BOT} status command (`{naming.staff_command('member status')}`)"}
AUDIT_LOG = "the server's audit log (Server Settings → Audit Log, action Ban Member / Remove Ban)"
NO_XP_AFTER = timedelta(days=365)  # inactivity check: no XP on Wise Old Man for 12 months, alts included
FROM_WOM = f"Left the clan in game, seen by {BOT} hourly Wise Old Man check (no command)"
FROM_SWEEP = f"Kicked through the kick button of {BOT} weekly inactivity check"
MIN_REASON = 3  # characters (a ban or unban always has a reason)
REASON_URL = naming.state_url("ban")  # the reason request's state in the embed link: ?u=<id>&a=<action>&b=<by>


def own_names(row: dict[str, str]) -> list[str]:
    """A member's in-game name and old names (not the alts: an alt leaving doesn't mean the member left)."""
    return [n.strip() for n in [row.get("rsn", "")] + row.get("aliases", "").split(";") if n.strip()]


def left_members(events: list[GroupActivity], group_names: list[str], members: list[dict[str, str]],
                 now: datetime) -> list[tuple[dict[str, str], str]]:
    """(member row, WOM name) for each member who left the WOM group in the last 3 days and is still in the clan
    in the sheet. Ignored: someone who is back in the group under one of their names, and a leave from before
    the member's latest status change (e.g. they left, re-applied and were accepted again)."""
    in_group = {normalize(n) for n in group_names}
    since = (now - LEFT_LOOKBACK).strftime("%Y-%m-%dT%H:%M")
    result, seen = [], set()
    for event in events:
        if event.type != "left" or event.created_at[:16] < since:
            continue
        row = next((r for r in members if any(same_name(n, event.name) for n in own_names(r))), None)
        if row is None or row.get("status") not in IN_CLAN or row.get("discord_id") in seen:
            continue
        if any(normalize(n) in in_group for n in own_names(row)):
            continue
        if event.created_at[:10] < str(row.get("status_date") or "")[:10]:
            continue
        seen.add(row.get("discord_id"))
        result.append((row, event.name))
    return result


def inactive_accounts(guild_members: list, linked: set[str], authors, staff_role_id: int,
                      now: datetime) -> list:
    """The sweep: server members who aren't bots or Staff, aren't linked to a clan member in the sheet
    (`linked`: Discord ids of rows still in the clan, on break included), joined the server more than 12 months ago
    and didn't post anything in that time (`authors`)."""
    since = now - INACTIVE_AFTER
    return [m for m in guild_members
            if not m.bot and str(m.id) not in linked and m.id not in authors
            and not has_staff_role(m, staff_role_id)
            and (m.joined_at is None or m.joined_at < since)]


def last_xp(row: dict[str, str], changed: dict[str, str]) -> str:
    """The latest time WOM saw XP change on the member's own account or any of their alts (some
    members play more on an alt), as ISO text; "" when WOM knows none. changed: normalized name -> last change."""
    return max((changed.get(normalize(n)) or "" for n in [row.get("rsn", "")] + alts_of(row)), default="")


def no_xp_members(members: list[dict[str, str]], group_members: list, now: datetime,
                  extra: dict[str, str] | None = None) -> list[dict[str, str]]:
    """Inactivity check: clan members (active, trial, inactive; on break is listed apart; not Staff) without
    XP on Wise Old Man for NO_XP_AFTER, on their own account and on every alt. Members whose own account isn't in the
    WOM group aren't counted. extra: last changes of alts outside the group (normalized name -> ISO time)."""
    since = (now - NO_XP_AFTER).strftime("%Y-%m-%dT%H:%M")
    changed = {normalize(m.display_name): m.last_changed for m in group_members} | (extra or {})
    return sorted((r for r in members
                   if r.get("status") in ("active", "trial", "inactive") and r.get("rsn")
                   and normalize(r.get("rank", "")) != "staff"
                   and normalize(r["rsn"]) in changed and last_xp(r, changed)[:16] < since),
                  key=lambda r: r["rsn"])


def months_since(moment: datetime | None, now: datetime) -> str:
    """How long ago, in whole months, for the inactivity message ("4 months"); "never" without a moment."""
    if moment is None:
        return "never"
    months = max(0, (now - moment).days // 30)
    if months == 0:
        return "less than a month"
    return f"{months} month{'s' if months != 1 else ''}"


def xp_changed(row: dict[str, str], group_members: list, extra: dict[str, str] | None = None) -> datetime | None:
    """When Wise Old Man last saw XP change on the member's account or one of their alts (None: never)."""
    latest = last_xp(row, {normalize(m.display_name): m.last_changed for m in group_members} | (extra or {}))
    return datetime.strptime(latest[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc) if latest else None


class Actor:
    """Who did a ban or unban in Discord itself (from the audit log), in the shape of a Discord user."""

    def __init__(self, user_id: str):
        self.mention = f"<@{user_id}>" if user_id else "someone"

    def __str__(self):
        return self.mention


class Offboarding:
    """Kick, ban, unban, status changes and members who left the clan on Wise Old Man."""

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, wom: Wom, apps: Applications,
                 names: NameChanges):
        self.client, self.config, self.sheet, self.wom, self.apps, self.names = client, config, sheet, wom, apps, names
        # Discord ids the bot is banning or unbanning itself right now, so its own ban isn't seen as one done by hand
        self._own: set[int] = set()
        # the weekly inactivity check: checked daily at INACTIVITY_AT, runs on INACTIVITY_DAY
        self.inactivity_loop = tasks.loop(time=INACTIVITY_AT)(self.weekly_inactivity)
        self.inactivity_loop.before_loop(self.client.wait_until_ready)

    def guild(self) -> discord.Guild:
        return self.client.get_guild(self.config.guild_id)

    def register_views(self):
        """Make the kick buttons and "Give the reason" of earlier messages work again after a restart."""
        self.client.add_view(SweepView(self))
        self.client.add_view(ReasonView(self))


    def _is_staff(self, member: discord.Member | None, row: dict[str, str]) -> bool:
        return has_staff_role(member, self.config.staff_role_id) or normalize(row.get("rank", "")) == "staff"

    async def _clan_check(self, row: dict[str, str]) -> tuple[str, list[str]]:
        """Kick or ban: which of the member's accounts (in-game name and alts) are still in the clan. The WOM group is
        synced with the in-game clan register, so it's only read, never changed. Returns (a line
        for Staff, the names still in the clan); when WOM can't be read every name counts as still in the clan, so
        Staff get the in-game task anyway."""
        names = own_names(row)[:1] + alts_of(row)
        try:
            group = {normalize(m.display_name): m.display_name
                     for m in (await self.wom.group(self.config.wom_group_id)).members}
        except WomError as e:
            return f"⚠️ Couldn't read the group ({e}): check in game yourself.", names
        still = [group[normalize(n)] for n in own_names(row) + alts_of(row) if normalize(n) in group]
        if not still:
            return "Not in the clan any more (the clan's Wise Old Man group, alts included).", []
        return f"Still in the clan: {', '.join(still)} (the bot doesn't change the Wise Old Man group).", still

    def _in_game_task(self, row: dict[str, str], still: list[str], done: dict[str, str]) -> str | None:
        """The in-game task with Done in-game for the accounts still in the clan (alts included), or none when WOM
        shows they all left already."""
        if still:
            return f"Remove (expel) **{', '.join(still)}** from the clan"
        done["In game"] = "Already left the clan according to Wise Old Man: nothing to do in game."
        return None

    async def _notify(self, embed: discord.Embed, ingame: str | None = None, ping: bool = False):
        """Staff notifications: what the bot did, with the in-game task and Done in-game when there is one."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None:
            log.warning("STAFF_NOTIFY_CHANNEL_ID not set or not found; notice not posted: %s", embed.title)
            return
        if ingame:
            embed.add_field(name=INGAME_FIELD, value=ingame, inline=False)
        await channel.send(f"<@&{self.config.staff_role_id}>" if ping else None, embed=embed,
                           view=InGameView(self.apps) if ingame else None,
                           allowed_mentions=discord.AllowedMentions(roles=True) if ping
                           else discord.AllowedMentions.none())

    @staticmethod
    def _embed(title: str, colour: discord.Colour, row: dict[str, str], text: str, done: dict[str, str]):
        embed = discord.Embed(title=title, colour=colour,
                              description=f"**{row.get('rsn')}** (<@{row.get('discord_id')}>) {text}")
        for name, value in done.items():
            embed.add_field(name=name, value=value[:1024], inline=False)
        return embed

    # ---------- Staff commands ----------

    async def kick(self, row: dict[str, str], staff: discord.abc.User, reason: str,
                   source: str = FROM_COMMAND["kick"], tasks: list[str] | None = None) -> str:
        """Kick: status kicked (points kept), kicked from the Discord server (no ban), in-game task (WOM is only read).
        tasks: a kick of several members at once (the inactivity kick button) collects the in-game tasks there for
        one combined reminder, instead of a notice per member."""
        if row.get("status") in ("kicked", "banned"):
            return f"**{row.get('rsn')}** is already **{row.get('status')}** in the sheet."
        member = await self.names._member(row["discord_id"])
        if self._is_staff(member, row):
            return f"**{row.get('rsn')}** is Staff: the bot doesn't kick Staff."
        done = {"Triggered from": source,
                "Sheet": f"Status {row.get('status') or 'empty'} → **kicked**; points kept (they may re-apply)."}
        await self.sheet.save_member(int(row["discord_id"]), {"status": "kicked", "status_date": today().isoformat()})
        done["Discord"] = await self._kick_from_server(member, f"Kicked by {staff}: {reason}")
        done["Wise Old Man"], still = await self._clan_check(row)
        task = self._in_game_task(row, still, done)
        done["Reason"] = reason
        if tasks is not None:
            if task:
                tasks.append(task)
            return "\n".join(f"**{k}**: {v}" for k, v in done.items())
        await self._notify(self._embed("Member kicked", discord.Colour.orange(), row,
                                       f"was kicked by {staff.mention}.", done), task)
        return "\n".join(f"**{k}**: {v}" for k, v in done.items()) + (
            "\nThe in-game task is in Staff notifications." if task else "")

    async def ban(self, row: dict[str, str], staff: discord.abc.User, reason: str, by_hand: str = "",
                  source: str = FROM_COMMAND["ban"], task_in_request: bool = True) -> str:
        """Ban: status banned with the reason, points deleted, banned from the Discord server, out of WOM.
        by_hand: the ban was already done in Discord itself (by that person), only the rest is done; then the
        in-game task is in the reason request (task_in_request) unless the reason came from Discord's ban."""
        if row.get("status") == "banned":
            return f"**{row.get('rsn')}** is already banned in the sheet."
        member = await self.names._member(row["discord_id"])
        if self._is_staff(member, row):
            return f"**{row.get('rsn')}** is Staff: the bot doesn't ban Staff."
        await self.sheet.save_member(int(row["discord_id"]), {"status": "banned", "ban_reason": reason,
                                                              "status_date": today().isoformat()})
        removed = await self.sheet.delete_points(row["discord_id"])
        done = {"Triggered from": source,
                "Sheet": f"Status {row.get('status') or 'empty'} → **banned**, ban reason saved; points deleted "
                         f"({removed['PvM']:g} PvM, {removed['Community']:g} Community)."}
        try:
            if by_hand:
                done["Discord"] = f"Banned in Discord by {by_hand}: they can't come back or re-apply."
            else:
                self._own.add(int(row["discord_id"]))
                await self.guild().ban(discord.Object(int(row["discord_id"])), reason=f"Banned by {staff}: {reason}",
                                       delete_message_seconds=0)
                done["Discord"] = "Banned from the server" + ("" if member else " (they weren't in it)") + \
                                  ": they can't come back or re-apply."
        except discord.NotFound:
            self._own.discard(int(row["discord_id"]))
            done["Discord"] = "⚠️ Not banned: Discord has no account with this id."
        except discord.HTTPException as e:
            self._own.discard(int(row["discord_id"]))
            done["Discord"] = f"⚠️ Not banned (the bot needs the Ban Members permission): {e}"
        done["Wise Old Man"], still = await self._clan_check(row)
        if by_hand and task_in_request:
            task = None
            done["In game"] = "The in-game task is in the request where the reason was asked."
        else:
            task = self._in_game_task(row, still, done)
            if by_hand:
                done["Alts"] = ", ".join(alts_of(row)) or "none"
        if by_hand:
            done["More information"] = f"See {AUDIT_LOG}."
        done["Reason"] = reason
        await self._notify(self._embed("Member banned", discord.Colour.red(), row,
                                       f"was banned by {staff.mention}.", done), task)
        return "\n".join(f"**{k}**: {v}" for k, v in done.items()) + (
            "\nThe in-game task is in Staff notifications." if task else "")

    async def unban(self, row: dict[str, str], staff: discord.abc.User, reason: str, by_hand: str = "",
                    source: str = FROM_COMMAND["unban"]) -> str:
        """Unban: the Discord ban is lifted, status archived, ban reason cleared (points stay deleted).
        by_hand: the ban was already lifted in Discord itself (by that person), only the sheet changes."""
        if row.get("status") != "banned":
            return f"**{row.get('rsn')}** isn't banned in the sheet (status {row.get('status') or 'empty'})."
        try:
            if by_hand:
                discord_text = f"Ban lifted in Discord by {by_hand}: they can join again and re-apply."
            else:
                self._own.add(int(row["discord_id"]))
                await self.guild().unban(discord.Object(int(row["discord_id"])),
                                         reason=f"Unbanned by {staff}: {reason}")
                discord_text = "Ban lifted: they can join the server again and re-apply."
        except discord.NotFound:
            self._own.discard(int(row["discord_id"]))
            discord_text = "They weren't banned on Discord."
        except discord.HTTPException as e:
            self._own.discard(int(row["discord_id"]))
            discord_text = f"⚠️ Ban not lifted (the bot needs the Ban Members permission): {e}"
        await self.sheet.save_member(int(row["discord_id"]), {"status": "archived", "ban_reason": "",
                                                              "status_date": today().isoformat()})
        done = {"Triggered from": source,
                "Sheet": "Status banned → **archived**, ban reason cleared; the points stay deleted.",
                "Discord": discord_text}
        if by_hand:
            done["More information"] = f"See {AUDIT_LOG}."
        done["Reason"] = reason
        await self._notify(self._embed("Member unbanned", discord.Colour.green(), row,
                                       f"was unbanned by {staff.mention}.", done))
        return "\n".join(f"**{k}**: {v}" for k, v in done.items())

    async def set_status(self, row: dict[str, str], status: str, staff: discord.abc.User) -> str:
        """Only the sheet's status (and status date) changes; nothing on Discord, WOM or in game."""
        old = row.get("status") or "empty"
        if old == status:
            return f"**{row.get('rsn')}** is already **{status}**."
        await self.sheet.save_member(int(row["discord_id"]), {"status": status, "status_date": today().isoformat()})
        await self._notify(self._embed("Status changed by hand", discord.Colour.blue(), row,
                                       f"has a new status: {old} → **{status}**, set by {staff.mention}.",
                                       {"Triggered from": FROM_COMMAND["status"],
                                        "Changed": "Only the sheet (nothing on Discord, Wise Old Man or in game)."}))
        hint = {"banned": f" To ban them from Discord too, use `{naming.staff_command('member ban')}`.",
                "kicked": f" To kick them from Discord too, use `{naming.staff_command('member kick')}`.",
                }.get(status, "")
        if old == "banned":
            hint = f" A Discord ban stays: lift it with `{naming.staff_command('member unban')}`."
        return f"✅ **{row.get('rsn')}**: status {old} → **{status}** in the sheet. Nothing else changed.{hint}"

    # ---------- bans and unbans done in Discord itself ----------

    async def on_ban_change(self, guild: discord.Guild, user: discord.abc.User, action: str):
        """Discord: someone was banned ("ban") or unbanned ("unban"). Not done by the bot and a clan member (ban) or
        banned in the sheet (unban): Staff are pinged to give the reason (always a reason)."""
        if guild.id != self.config.guild_id or user.id in self._own:
            self._own.discard(user.id)
            return
        row = next((r for r in await self.sheet.members() if r.get("discord_id") == str(user.id)), None)
        if row is None or (action == "ban" and row.get("status") == "banned") \
                or (action == "unban" and row.get("status") != "banned"):
            return
        by, given = await self._who(guild, user.id, discord.AuditLogAction.ban if action == "ban"
                                    else discord.AuditLogAction.unban)
        if len(given.strip()) >= MIN_REASON:  # a reason typed in Discord's own ban window: no need to ask
            source = f"{FROM_DISCORD[action]}; reason typed in Discord's {action} window"
            if action == "ban":
                await self.ban(row, Actor(by), given.strip(), by_hand=Actor(by).mention, source=source,
                               task_in_request=False)
            else:
                await self.unban(row, Actor(by), given.strip(), by_hand=Actor(by).mention, source=source)
            return
        title, what = ("Banned in Discord: reason needed", "banned") if action == "ban" \
            else ("Unbanned in Discord: reason needed", "unbanned")
        rest = ("status **banned** with the reason, points deleted"
                if action == "ban" else "status **archived**, ban reason cleared")
        who = f"<@{by}>" if by else "someone"
        embed = discord.Embed(title=title, colour=discord.Colour.red() if action == "ban" else discord.Colour.green(),
                              url=f"{REASON_URL}?u={user.id}&a={action}&b={by}",
                              description=f"**{row.get('rsn')}** (<@{user.id}>) was {what} in Discord itself by {who}, "
                                          f"not with the bot's command. Click **Give the reason**: then the bot does "
                                          f"the rest ({rest}).")
        embed.add_field(name="Triggered from", value=FROM_DISCORD[action], inline=False)
        embed.add_field(name="More information", value=f"See {AUDIT_LOG}.", inline=False)
        task = False
        if action == "ban":  # list the alts and ask Staff to remove them from the clan in game right away
            embed.add_field(name="Alts", value=", ".join(alts_of(row)) or "none", inline=False)
            _, still = await self._clan_check(row)
            if still:  # the accounts still in the clan (Wise Old Man, synced with the in-game register)
                embed.add_field(name=INGAME_FIELD, value=f"Remove (expel) **{', '.join(still)}** from the clan",
                                inline=False)
                task = True
            else:
                embed.add_field(name="In game", inline=False,
                                value="Already left the clan according to Wise Old Man: nothing to do in game.")
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel:
            await channel.send(f"<@&{self.config.staff_role_id}>", embed=embed, view=ReasonView(self, done=task),
                               allowed_mentions=discord.AllowedMentions(roles=True))

    async def _who(self, guild: discord.Guild, user_id: int, action: discord.AuditLogAction) -> tuple[str, str]:
        """(Discord id of who banned or unbanned, the reason typed in Discord's window) from the audit log (needs
        View Audit Log); empty when unknown."""
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if entry.target and entry.target.id == user_id:
                    return (str(entry.user.id) if entry.user else ""), entry.reason or ""
        except discord.HTTPException:
            pass
        return "", ""

    async def reason_given(self, interaction: discord.Interaction, reason: str):
        """The reason for a ban or unban done in Discord: do the rest and mark the request as done."""
        embed = interaction.message.embeds[0]
        if any(f.name == "✅ Reason given" for f in embed.fields):
            await interaction.followup.send("Another Staff member already gave the reason.", ephemeral=True)
            return
        state = dict(p.split("=", 1) for p in (embed.url or "").partition("?")[2].split("&") if "=" in p)
        row = next((r for r in await self.sheet.members() if r.get("discord_id") == state.get("u")), None)
        if row is None:
            await interaction.followup.send("This member isn't in the sheet any more.", ephemeral=True)
            return
        by_hand = f"<@{state['b']}>" if state.get("b") else "someone"
        action = "ban" if state.get("a") == "ban" else "unban"
        source = f"{FROM_DISCORD[action]}; reason given afterwards with the Give the reason button"
        if action == "ban":
            answer = await self.ban(row, interaction.user, reason, by_hand=by_hand, source=source)
        else:
            answer = await self.unban(row, interaction.user, reason, by_hand=by_hand, source=source)
        embed.add_field(name="✅ Reason given", inline=False, value=f"{reason[:900]}\nby {interaction.user.mention}")
        await self._update_request(interaction.message, embed)
        await interaction.followup.send(answer[:1900], ephemeral=True)

    async def in_game_done(self, interaction: discord.Interaction):
        """Done in-game on a ban request: the in-game task is struck through with who did it and when."""
        embed = interaction.message.embeds[0]
        for i, field in enumerate(embed.fields):
            if field.name == INGAME_FIELD:
                embed.set_field_at(i, name=INGAME_FIELD, inline=False,
                                   value=f"~~{field.value}~~\n✅ Done by {interaction.user.mention} "
                                         f"{discord.utils.format_dt(discord.utils.utcnow(), 'R')}")
        await interaction.response.defer()
        await self._update_request(interaction.message, embed)

    async def _update_request(self, message: discord.Message, embed: discord.Embed):
        """The request keeps the buttons that are still to do (reason, Done in-game); grey once both are done."""
        reason = not any(f.name == "✅ Reason given" for f in embed.fields)
        done = any(f.name == INGAME_FIELD and "✅ Done by" not in f.value for f in embed.fields)
        if not reason and not done:
            embed.colour = discord.Colour.dark_grey()
        await message.edit(embed=embed, view=ReasonView(self, reason=reason, done=done) if reason or done else None)

    async def _kick_from_server(self, member: discord.Member | None, reason: str) -> str:
        if member is None:
            return "Not in the server: nothing to kick."
        try:
            await member.kick(reason=reason)
        except discord.HTTPException as e:
            return f"⚠️ Not kicked (the bot needs the Kick Members permission and a higher role): {e}"
        return "Kicked from the server (no ban: they can join again)."

    # ---------- Wise Old Man: left the clan ----------

    async def check_left(self, now: datetime | None = None) -> int:
        """Every hour after the name changes: members who left the WOM group get status left (points kept) and
        are kicked from the Discord server; Staff are pinged with what was done. Returns how many."""
        try:
            events = await self.wom.activity(self.config.wom_group_id)
            if not any(e.type == "left" for e in events):
                return 0
            group = await self.wom.group(self.config.wom_group_id)
            found = left_members(events, [m.display_name for m in group.members], await self.sheet.members(),
                                 now or datetime.now(timezone.utc))
            for row, name in found:
                await self._left(row, name)
            return len(found)
        except WomError as e:
            log.warning("WOM left-the-clan check failed: %s", e)
        except Exception:
            log.exception("WOM left-the-clan check failed")
        return 0

    async def _left(self, row: dict[str, str], name: str):
        member = await self.names._member(row["discord_id"])
        await self.sheet.save_member(int(row["discord_id"]), {"status": "left", "status_date": today().isoformat()})
        done = {"Triggered from": FROM_WOM,
                "Sheet": f"Status {row.get('status') or 'empty'} → **left**; points kept."}
        if self._is_staff(member, row):
            done["Discord"] = "Not kicked: they're Staff. Check what happened."
        else:
            done["Discord"] = await self._kick_from_server(member, "Left the clan (Wise Old Man)")
        await self._notify(self._embed("Left the clan", discord.Colour.orange(), row,
                                       f"left the clan according to Wise Old Man (as **{name}**).", done), ping=True)
        log.info("%s left the clan (WOM): %s", row.get("rsn"), done)

    # ---------- the weekly inactivity check ----------

    async def weekly_inactivity(self, now: datetime | None = None, force: bool = False) -> str:
        """Every Monday at 17:00 UTC (weekly, at another time than the weekly
        check): the inactivity lists in Staff notifications, with the kick button. Once a week (Weekly Log), also
        after a restart; force (test mode) runs it now."""
        now = now or datetime.now(timezone.utc)
        week = now.date().isoformat()
        try:
            if not force:
                if now.weekday() != INACTIVITY_DAY:
                    return "Only on Mondays."
                if any(r.get("week_start") == week and r.get("step") == INACTIVITY_STEP
                       for r in await self.sheet.weekly_log()):
                    return "Already done this week."
            summary, embed, members_to_kick, accounts_to_kick = await self.inactivity_report(now)
            channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
            if channel is None:
                return "STAFF_NOTIFY_CHANNEL_ID isn't set: not posted."
            # one message with one embed: the lists are sections of it, each with its kick button
            view = SweepView(self, accounts=accounts_to_kick, members=members_to_kick) \
                if members_to_kick or accounts_to_kick else None
            await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
            if not force:
                await self.sheet.add_weekly_log(week, INACTIVITY_STEP, summary[:200])
            return summary
        except Exception as e:  # a loop that raises would stop for good
            log.exception("Weekly inactivity check failed")
            return f"failed: {e}"

    async def inactivity_report(self, now: datetime | None = None) -> tuple[str, discord.Embed, bool]:
        """The weekly inactivity check's lists, a rolling window:
        - clan members inactive on both Discord (no post in the last 6 months) and Wise Old Man (no XP in the last
          3 months): the only list with a kick button;
        - clan members without XP who still post on Discord, and Discord accounts that aren't clan members without a
          post for 6 months: for information.
        Members on break are ignored; each line says how long, in months. Returns (the line for the summary, the
        message as one embed with the three lists as sections, whether there's someone to kick)."""
        now = now or datetime.now(timezone.utc)
        guild = self.guild()
        members = await self.sheet.members()
        linked = {r.get("discord_id") for r in members if r.get("status") in IN_CLAN}
        last_post, skipped = await self._recent_authors(guild, now - INACTIVE_AFTER)
        accounts = sorted(inactive_accounts(guild.members, linked, last_post, self.config.staff_role_id, now),
                          key=lambda m: m.display_name.lower())
        extra: dict[str, str] = {}  # last XP change of alts outside the WOM group
        try:
            group = (await self.wom.group(self.config.wom_group_id)).members
            no_xp, wom_note = no_xp_members(members, group, now), ""
        except WomError as e:
            group, no_xp, wom_note = [], [], f"⚠️ Wise Old Man couldn't be read: {e}"
        # members without XP who still post on Discord are fine; only both counts
        both = [r for r in no_xp if r["discord_id"].isdigit() and int(r["discord_id"]) not in last_post]
        # XP on an alt counts too: alts in the group are in `group`; alts outside it are asked one by one, only for
        # the members who'd be listed otherwise (few WOM calls)
        in_group = {normalize(m.display_name) for m in group}
        for r in both:
            for alt in alts_of(r):
                if normalize(alt) not in in_group:
                    try:
                        if changed := await self.wom.player_last_changed(alt):
                            extra[normalize(alt)] = changed
                    except WomError as e:
                        log.warning("Inactivity check: alt %s not read on WOM: %s", alt, e)
        if extra:
            both = no_xp_members(both, group, now, extra)
        summary = (f"{len(both)} clan member(s) inactive on Discord and in XP, {len(accounts)} Discord account(s) "
                   "that aren't clan members" + (" (kick buttons below)" if both or accounts else "")
                   + (f" ({wom_note})" if wom_note else "") + ". Members on break aren't checked.")
        year_plus = months_since(now - INACTIVE_AFTER, now).replace(" ", "+ ", 1)  # "12+ months": 12 months are read

        def discord_quiet(discord_id: str) -> str:
            last = last_post.get(int(discord_id)) if discord_id.isdigit() else None
            return months_since(last, now) if last else year_plus

        def member_line(r: dict[str, str]) -> str:
            alts = f", alts: {', '.join(alts_of(r))}" if alts_of(r) else ""
            return (f"• <@{r['discord_id']}> {r['rsn']} ({r.get('status')}): no XP for "
                    f"{months_since(xp_changed(r, group, extra), now)}, no Discord post for "
                    f"{discord_quiet(r['discord_id'])}{alts}")

        since_post = discord.utils.format_dt(now - INACTIVE_AFTER, "D")
        sections = [
            (SWEEP_KINDS["members"][0], "No XP on Wise Old Man for 12 months (their own account and every alt) and no "
             "post in the server for 12 months. Use the button to tick who to kick (status kicked, points kept, "
             "Discord kick, in-game task).", [member_line(r) for r in both], wom_note or "Nobody."),
            (SWEEP_KINDS["accounts"][0], f"Not in the clan and no post in the server since {since_post}. Use the "
             "button to tick who to kick from Discord (no ban: they can join again).",
             [f"• {m.mention} ({m.name}): no post for {year_plus}, in the server for {months_since(m.joined_at, now)}"
              for m in accounts], "None.")]
        embed = discord.Embed(title="🗓️ Weekly inactivity check", colour=discord.Colour.orange() if both or accounts
                              else discord.Colour.dark_grey(), description=inactivity_text(summary, sections))
        footer = (f"The kick buttons work for {SWEEP_VALID.days} days. " if both or accounts else "") + \
            (f"{skipped} channel(s) the bot can't read were skipped." if skipped else "")
        if footer:
            embed.set_footer(text=footer.strip())
        return summary, embed, bool(both), bool(accounts)

    async def _recent_authors(self, guild: discord.Guild, since: datetime) -> tuple[dict[int, datetime], int]:
        """Everyone who posted in the server since `since`, with their latest post: all text, voice and forum
        channels and their threads (also archived ones). Returns ({author id: last post}, number of channels the bot
        couldn't read)."""
        authors: dict[int, datetime] = {}
        skipped = 0

        async def read(channel):
            nonlocal skipped
            try:
                async for message in channel.history(limit=None, after=since):
                    if message.created_at > authors.get(message.author.id, since):
                        authors[message.author.id] = message.created_at
            except discord.HTTPException:
                skipped += 1

        threads = {t.id: t for t in guild.threads}
        for channel in list(guild.text_channels) + list(guild.voice_channels) + list(guild.forums):
            if not isinstance(channel, discord.ForumChannel):
                await read(channel)
            if isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
                try:
                    async for thread in channel.archived_threads(limit=None):
                        if thread.archive_timestamp < since:
                            break  # newest first: the rest was archived before the 12 months
                        threads[thread.id] = thread
                except discord.HTTPException:
                    pass
        for thread in threads.values():
            await read(thread)
        return authors, skipped

    async def kick_inactive(self, ids: list[int], staff: discord.abc.User) -> tuple[list[str], list[str]]:
        """Kick the listed Discord accounts (confirmed): each is checked again (still in the server, not linked in
        the sheet now, not Staff) and kicked without a ban. Returns (kicked, skipped with why)."""
        guild = self.guild()
        linked = {r.get("discord_id") for r in await self.sheet.members() if r.get("status") in IN_CLAN}
        kicked, skipped = [], []
        for discord_id in ids:
            member = guild.get_member(discord_id)
            if member is None:
                skipped.append(f"<@{discord_id}> (no longer in the server)")
            elif str(discord_id) in linked or has_staff_role(member, self.config.staff_role_id):
                skipped.append(f"{member.mention} (now a clan member or Staff)")
            else:
                try:
                    await member.kick(reason=f"Inactivity check: no post for 12 months, kick confirmed by {staff}")
                    kicked.append(f"{member.mention} ({member.name})")
                except discord.HTTPException as e:
                    skipped.append(f"{member.mention} (not kicked: {e})")
        return kicked, skipped

    async def kick_inactive_members(self, ids: list[int], staff: discord.abc.User) -> tuple[list[str], list[str]]:
        """Kick the ticked clan members (confirmed) with the normal kick: status kicked in the sheet (points kept),
        kicked from Discord. Then one reminder in Staff notifications with everyone (and their alts) Staff
        still have to remove in game, with Done in-game. Members whose status changed since
        (on break, already gone) are skipped. Returns (kicked, skipped with why)."""
        rows = {r.get("discord_id"): r for r in await self.sheet.members()}
        kicked, skipped, tasks = [], [], []
        for discord_id in ids:
            row = rows.get(str(discord_id))
            if row is None or row.get("status") not in ("active", "trial", "inactive"):  # e.g. on break since
                skipped.append(f"<@{discord_id}> (status now {row.get('status') if row else 'not in the sheet'})")
                continue
            answer = await self.kick(row, staff, "inactive: no XP for 12 months and no Discord post for 12 months",
                                     source=FROM_SWEEP, tasks=tasks)
            if answer.startswith("**Triggered from**"):
                kicked.append(f"<@{discord_id}> {row.get('rsn')}")
            else:
                skipped.append(f"<@{discord_id}> ({answer})")
        if kicked:
            embed = discord.Embed(
                title=f"Inactive clan members kicked: {len(kicked)}", colour=discord.Colour.orange(),
                description=f"Kicked by {staff.mention}: status **kicked** in the sheet (points kept), kicked from "
                            "Discord (no ban: they may re-apply).\n" + "\n".join(
                                f"• {k}" for k in kicked))
            embed.add_field(name="Triggered from", value=FROM_SWEEP, inline=False)
            if skipped:
                embed.add_field(name="Skipped", value=", ".join(skipped)[:1024], inline=False)
            in_game = "\n".join(f"• {t}" for t in tasks)[:1000] if tasks else None
            if not tasks:
                embed.add_field(name="In game", inline=False,
                                value="They already left the clan according to Wise Old Man: nothing to do in game.")
            await self._notify(embed, in_game)
        return kicked, skipped


def inactivity_text(summary: str, sections: list[tuple[str, str, list[str], str]]) -> str:
    """The text of the one inactivity embed: the summary, then per list a bold title, what it is and the names.
    The kick list (first) shows up to SWEEP_LISTED names; the next lists share what's left of Discord's 4096
    characters, always leaving room for the titles still to come; names that don't fit are counted."""
    parts, room = [summary], 4000 - len(summary)
    for n, (title, what, lines, empty) in enumerate(sections):
        head = f"\n\n**{title}**\n{what}\n"
        later = 250 * (len(sections) - n - 1)  # room kept for the titles and texts of the next sections
        budget = room - len(head) - later - 80  # 80: the "… and N more" line
        shown, used = [], 0
        for line in lines[:SWEEP_LISTED]:  # every list has a tick list now: at most 25 (Discord's limit)
            if used + len(line) + 1 > budget:
                break
            shown.append(line)
            used += len(line) + 1
        more = f"\n… and {len(lines) - len(shown)} more (listed once these are handled)" \
            if len(lines) > len(shown) else ""
        part = head + ("\n".join(shown) + more if lines else empty)
        parts.append(part)
        room -= len(part)
    return "".join(parts)[:4096]


# the lists with a kick button: kind -> (embed title, what they are, what a kick does); both lists
# (clan members inactive on both, and Discord accounts that aren't clan members) have one
SWEEP_KINDS = {"accounts": ("Inactive Discord accounts (not clan members)", "Discord account(s)",
                            "They aren't banned and can join again with an invite. Each one is checked again first "
                            "(still not a clan member, not Staff)."),
               "members": ("Clan members inactive on Discord and in XP", "clan member(s)",
                           "Each gets the normal kick: status kicked (points kept) and kicked from Discord; then "
                           "one reminder in Staff notifications of who (and which alts) to remove in game, "
                           "with Done in-game. Members whose status changed since (e.g. on break) are skipped.")}
SWEEP_BUTTONS = {"accounts": "sweep:kick", "members": "sweep:kick-members"}
# (inactivity post, list) whose kick is in progress -> the Staff member doing it (nobody else may
# press that kick meanwhile; the other list's button stays free); from opening the tick list until it's confirmed,
# cancelled, emptied or timed out
_KICKING: dict[tuple[int, str], int] = {}
LISTED_MEMBER = re.compile(r"^• <@!?(\d+)> (.+?) \((.+?)\): (.+)$")


def listed_people(embeds: list[discord.Embed], kind: str) -> list[tuple[int, str, str]]:
    """(Discord id, name, how long inactive) of the people in a kick list: the section with that list's bold title in
    the inactivity embed, or (messages from older bot versions) the embed with that title."""
    title = SWEEP_KINDS[kind][0]
    lines: list[str] = []
    for embed in embeds:
        text = (embed.description or "").splitlines()
        if (embed.title or "").startswith(title.split(" (")[0]):
            lines = text
            break
        if f"**{title}**" in text:
            start = text.index(f"**{title}**") + 1
            end = next((i for i in range(start, len(text)) if text[i].startswith("**")), len(text))
            lines = text[start:end]
            break
    people = []
    for line in lines:
        if m := LISTED_MEMBER.match(line):
            people.append((int(m.group(1)), m.group(2), m.group(4)))
        elif ids := MENTION.findall(line):
            people.append((int(ids[0]), line.split(")")[0].split("(")[-1], ""))
    return people


class SweepView(discord.ui.View):
    """The kick buttons under the weekly inactivity check (persistent: they work after a restart). The people are read
    from the kick list in the post: inactive clan members, and Discord accounts that aren't clan members."""

    def __init__(self, offboarding: Offboarding, accounts: bool = True, members: bool = True):
        super().__init__(timeout=None)
        self.offboarding = offboarding
        if not accounts:
            self.remove_item(self.kick_accounts)
        if not members:
            self.remove_item(self.kick_members)

    @discord.ui.button(label="Kick Discord accounts", style=discord.ButtonStyle.danger, custom_id="sweep:kick")
    async def kick_accounts(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._ask(interaction, "accounts")

    @discord.ui.button(label="Kick inactive clan members", style=discord.ButtonStyle.danger,
                       custom_id="sweep:kick-members")
    async def kick_members(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._ask(interaction, "members")

    async def _ask(self, interaction: discord.Interaction, kind: str):
        if not has_staff_role(interaction.user, self.offboarding.config.staff_role_id):
            await interaction.response.send_message("Only Staff can do this.", ephemeral=True)
            return
        if discord.utils.utcnow() - interaction.message.created_at > SWEEP_VALID:  # people may be active again
            await interaction.response.send_message(
                f"This list is older than {SWEEP_VALID.days} days: use the newest weekly inactivity check.",
                ephemeral=True)
            return
        busy = _KICKING.get((interaction.message.id, kind))
        if busy is not None:
            who = "You already have" if busy == interaction.user.id else f"<@{busy}> has"
            await interaction.response.send_message(f"{who} this kick in progress: wait until it's done or "
                                                    "cancelled.", ephemeral=True)
            return
        people = listed_people(interaction.message.embeds, kind)
        if not people:
            await interaction.response.send_message("Nobody to kick in this list.", ephemeral=True)
            return
        _KICKING[(interaction.message.id, kind)] = interaction.user.id
        _, what, effect = SWEEP_KINDS[kind]
        # the second warning and confirmation, with a tick list to choose who: only this Staff member, 2 min
        await interaction.response.send_message(
            f"⚠️ **Tick who to kick** (everyone is ticked), then confirm. {effect} This can't be undone.",
            view=SweepConfirm(self.offboarding, interaction.message, people, interaction.user.id, kind),
            ephemeral=True)


class SweepConfirm(discord.ui.View):
    """The confirmation of a kick button: a tick list of the people (all ticked; Staff may
    untick some) and "Yes, kick N"."""

    def __init__(self, offboarding: Offboarding, sweep: discord.Message, people: list[tuple[int, str, str]],
                 user_id: int, kind: str = "members"):
        super().__init__(timeout=120)
        self.offboarding, self.sweep, self.user_id, self.kind = offboarding, sweep, user_id, kind
        self.ids = [p[0] for p in people]
        self.choose = discord.ui.Select(
            placeholder="Who to kick", min_values=0, max_values=len(people), row=0,
            options=[discord.SelectOption(label=name[:100], value=str(i), description=(how or None) and how[:100],
                                          default=True) for i, name, how in people])
        self.choose.callback = self._chosen
        self.add_item(self.choose)
        self._label()

    def _release(self):
        """The kick of this post is no longer in progress: other Staff may press kick again."""
        self.stop()
        _KICKING.pop((self.sweep.id, self.kind), None)

    async def on_timeout(self):
        _KICKING.pop((self.sweep.id, self.kind), None)

    def _label(self):
        self.confirm.label = f"Yes, kick {len(self.ids)} {SWEEP_KINDS[self.kind][1]}"

    async def _chosen(self, interaction: discord.Interaction):
        self.ids = [int(v) for v in self.choose.values]
        if not self.ids:  # everyone unticked: close without kicking anyone
            self._release()
            await interaction.response.edit_message(content="Nobody selected: nobody was kicked.", view=None)
            return
        chosen = set(self.choose.values)
        for option in self.choose.options:
            option.default = option.value in chosen
        self._label()
        await interaction.response.edit_message(view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="Yes, kick them", style=discord.ButtonStyle.danger, row=1)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()  # still "in progress" for other Staff until the kicks are done and the post is updated
        await interaction.response.edit_message(content=f"Kicking {len(self.ids)}…", view=None)
        try:
            await self._kick(interaction)
        finally:
            _KICKING.pop((self.sweep.id, self.kind), None)

    async def _kick(self, interaction: discord.Interaction):
        kick = self.offboarding.kick_inactive if self.kind == "accounts" else self.offboarding.kick_inactive_members
        kicked, skipped = await kick(self.ids, interaction.user)
        sweep = await self.sweep.channel.fetch_message(self.sweep.id)
        embeds = sweep.embeds
        title = SWEEP_KINDS[self.kind][0].split(" (")[0]
        target = next((e for e in embeds if (e.title or "").startswith(title)), embeds[0])
        # the other list's button stays until that list is kicked too
        other = "members" if self.kind == "accounts" else "accounts"
        left = {getattr(c, "custom_id", None) for row in sweep.components for c in getattr(row, "children", ())}
        view = SweepView(self.offboarding, **{self.kind: False, other: True}) if SWEEP_BUTTONS[other] in left else None
        if view is None:
            target.colour = discord.Colour.dark_grey()
        target.add_field(name=f"✅ Kicked {SWEEP_KINDS[self.kind][1]}: {len(kicked)}", inline=False,
                         value=(f"Triggered from: {FROM_SWEEP}, by {interaction.user.mention} "
                                f"{discord.utils.format_dt(discord.utils.utcnow(), 'R')}"
                                + (f"\nKicked: {', '.join(kicked)}" if kicked else "")
                                + (f"\nSkipped: {', '.join(skipped)}" if skipped else ""))[:1024])
        await sweep.edit(embeds=embeds, view=view)
        await interaction.edit_original_response(
            content=f"✅ Kicked {len(kicked)}." + (f" Skipped {len(skipped)}." if skipped else ""))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, row=1)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self._release()
        await interaction.response.edit_message(content="Cancelled: nobody was kicked.", view=None)


class ReasonView(discord.ui.View):
    """"Give the reason" (and for a ban "Done in-game") under a ban or unban done in Discord itself (persistent;
    registered with both buttons, a message only shows the ones still to do)."""

    def __init__(self, offboarding: Offboarding, reason: bool = True, done: bool = True):
        super().__init__(timeout=None)
        self.offboarding = offboarding
        if not reason:
            self.remove_item(self.give)
        if not done:
            self.remove_item(self.done)

    def _staff(self, interaction: discord.Interaction) -> bool:
        return has_staff_role(interaction.user, self.offboarding.config.staff_role_id)

    @discord.ui.button(label="Give the reason", style=discord.ButtonStyle.primary, custom_id="ban:reason")
    async def give(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._staff(interaction):
            await interaction.response.send_message("Only Staff can do this.", ephemeral=True)
            return
        await interaction.response.send_modal(ReasonModal(self.offboarding))

    @discord.ui.button(label="Done in-game", style=discord.ButtonStyle.success, custom_id="ban:ingame-done")
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._staff(interaction):
            await interaction.response.send_message("Only Staff can do this.", ephemeral=True)
            return
        await self.offboarding.in_game_done(interaction)


class ReasonModal(discord.ui.Modal, title="Reason"):
    reason = discord.ui.TextInput(label="Why? (required)", style=discord.TextStyle.paragraph, min_length=3,
                                  max_length=500)

    def __init__(self, offboarding: Offboarding):
        super().__init__()
        self.offboarding = offboarding

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.offboarding.reason_given(interaction, str(self.reason))
