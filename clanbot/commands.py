"""Slash commands: /clan (everyone) and /clan-staff (Staff role only). Each command runs when someone
uses it in Discord; the answers of most commands are only visible to the person who used it.

/clan: points check/history, botw score, rank, name-change, ping.
/clan-staff: test (sheet, wom, compare), applications post-button, member rename/kick/ban/unban/status,
points add/remove,
maintenance run-check, botw drops, weekly status/run."""
import logging
from datetime import datetime, timezone
import re

import discord
from discord import app_commands

from . import __version__
from . import point_logic as pl
from . import weekly_logic as wl
from .application_logic import APPLY_TEXT, APPLY_TITLE
from .applications import Applications, OpenView
from .config import Config, has_staff_role
from .leaderboard import Leaderboard
from .name_changes import NameChanges
from .nightly import Nightly
from .offboarding import STATUSES, Offboarding
from . import rank_logic as rl
from .points import background, now_text
from .ranks import Ranks
from .prices import PriceUnavailable, Prices
from .names import alt_owner, alts_of, name_owner, normalize, same_name, suggest
from .sheets import Sheet
from .weekly import Weekly
from .wom import Wom, WomError
from . import naming

log = logging.getLogger("clanbot.commands")

# Members-tab statuses shown in the name pop-up lists: clan members only, or everyone ever in the sheet
ACTIVE_STATUSES = {"active", "trial"}
ALL_STATUSES = set(STATUSES)



def member_choices(interaction: discord.Interaction, sheet: Sheet, typed: str,
                   statuses: set[str]) -> list[app_commands.Choice[str]]:
    """Pop-up list of member names while typing, from the cached Members tab (no sheet read: Discord
    gives autocomplete 3 seconds). Use as the autocomplete of every option that takes a member's name."""
    # time since Discord created the request: shows whether a slow list is the bot or the way to it
    delay = (discord.utils.utcnow() - interaction.created_at).total_seconds() * 1000
    if delay > 1000:  # normally ~100-150 ms (measured 2026-10-31)
        log.warning("Name suggestions for %r: request reached the bot after %d ms", typed, delay)
    return [app_commands.Choice(name=label, value=rsn)
            for label, rsn in suggest(sheet.cached_members(), typed, statuses)]


FIELD_LINE = re.compile(r"^\*\*(.+?)\*\*: (.*)$")


def answer_embed(text: str, title: str, colour: discord.Colour = discord.Colour.blue()) -> discord.Embed:
    """A Staff command's answer as an embed (Staff messages are embedded). "**Key**: value"
    lines become fields; an answer without them (e.g. "already banned") is the description, in orange."""
    fields = [FIELD_LINE.match(line) for line in text.splitlines()]
    if not any(fields):
        return discord.Embed(title="Not done", colour=discord.Colour.orange(), description=text[:4096])
    embed = discord.Embed(title=title, colour=colour)
    rest = []
    for line, m in zip(text.splitlines(), fields):
        if m:
            embed.add_field(name=m.group(1), value=m.group(2)[:1024], inline=False)
        elif line.strip():
            rest.append(line)
    if rest:
        embed.set_footer(text=" ".join(rest)[:2048])
    return embed


# ---------- /clan (everyone) ----------

class PointsGroup(app_commands.Group):
    """/clan points ..."""

    def __init__(self, sheet: Sheet):
        super().__init__(name="points", description="Clan points")
        self.sheet = sheet

    @app_commands.command(name="check", description="Show PvM and Community points")
    @app_commands.describe(name="RSN or Discord name (empty = yourself)")
    async def check(self, interaction: discord.Interaction, name: str | None = None):
        """/clan points check: a member's PvM and Community totals and rank, from the Points tab (visible
        to everyone in the channel)."""
        await interaction.response.defer()
        if name:
            member = await self.sheet.find_member(name)
        else:
            member = await self.sheet.member_by_discord_id(interaction.user.id)
        if member is None:
            who = f"**{name}**" if name else "you"
            await interaction.followup.send(f"No registered member found for {who}.")
            return
        totals = await self.sheet.totals_for(member["discord_id"])
        if totals is None:
            await interaction.followup.send(f"**{member['rsn']}** has no row in the Points tab yet.")
            return
        embed = discord.Embed(title=member["rsn"], colour=discord.Colour.dark_blue())
        embed.add_field(name="PvM", value=totals.get("pvm_total") or "0")
        embed.add_field(name="Community", value=totals.get("community_total") or "0")
        embed.add_field(name="Eligible rank (points)", value=totals.get("eligible_rank") or "–", inline=False)
        if totals.get("next_rank"):
            embed.add_field(name="Next rank", value=totals["next_rank"], inline=False)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="history", description="A member's recent point entries")
    @app_commands.describe(name="RSN or Discord name (empty = yourself)")
    async def history(self, interaction: discord.Interaction, name: str | None = None):
        """/clan points history: the member's entries in Point Submissions (the
        last `history_days`; older ones are merged into the totals by the weekly check), newest first. Everyone may
        look anyone up; only the person who asked sees the answer."""
        await interaction.response.defer(ephemeral=True)
        member = await self.sheet.find_member(name) if name else \
            await self.sheet.member_by_discord_id(interaction.user.id)
        if member is None:
            await interaction.followup.send(f"No registered member found for {f'**{name}**' if name else 'you'}.",
                                            ephemeral=True)
            return
        entries = sorted((e for e in await self.sheet.point_entries() if e.get("discord_id") == member["discord_id"]),
                         key=lambda e: e.get("date", ""), reverse=True)
        days = int((await self.sheet.point_rules()).get("history_days", 30))
        totals = await self.sheet.totals_for(member["discord_id"]) or {}
        await interaction.followup.send(embed=history_embed(member["rsn"], entries, totals, days), ephemeral=True)

    @check.autocomplete("name")
    @history.autocomplete("name")
    async def check_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)


HISTORY_SHOWN = 20  # entries in /clan points history (Discord's embed size)


def history_embed(rsn: str, entries: list[dict], totals: dict, days: int) -> discord.Embed:
    """The answer of /clan points history: the newest entries, the merged older points and the totals."""
    lines = []
    for e in entries[:HISTORY_SHOWN]:
        try:
            amount = f"{float(e.get('amount') or 0):+g}"
        except ValueError:
            amount = str(e.get("amount"))
        link = f" [post]({e['source']})" if str(e.get("source", "")).startswith("https://") else ""
        lines.append(f"`{str(e.get('date', ''))[:10]}` **{amount} {e.get('type', '')}** · {e.get('category', '')} · "
                     f"{str(e.get('reason', ''))[:80]}{link}")
    if len(entries) > HISTORY_SHOWN:
        lines.append(f"… and {len(entries) - HISTORY_SHOWN} older entries.")
    embed = discord.Embed(title=f"{rsn}: point history", colour=discord.Colour.dark_blue(),
                          description=("\n".join(lines) or f"No point entries in the last {days} days.")[:4096])
    embed.add_field(name=f"Older than {days} days (merged)", inline=False,
                    value=f"{totals.get('pvm_merged') or 0} PvM, {totals.get('community_merged') or 0} Community")
    embed.add_field(name="Totals", inline=False,
                    value=f"{totals.get('pvm_total') or 0} PvM, {totals.get('community_total') or 0} Community")
    return embed


class MemberGroup(app_commands.Group):
    """/clan: the commands every member can use."""

    def __init__(self, sheet: Sheet, names: NameChanges, ranks: Ranks):
        super().__init__(name=naming.COMMAND, description=f"{naming.CLAN_NAME} clan commands", guild_only=True)
        self.sheet = sheet
        self.names = names
        self.ranks = ranks
        self.add_command(PointsGroup(sheet))
        self.add_command(BotwGroup(sheet))

    @app_commands.command(name="rank", description="Which ranks your points reach and what you still need")
    @app_commands.describe(name="Another member's in-game name (leave empty for yourself)")
    async def rank(self, interaction: discord.Interaction, name: str | None = None):
        """/clan rank: the member's rank and, per rank their points reach, what's met (✅), missing (❌) or to
        show on a screenshot (📸). Only the person who asks sees it."""
        await interaction.response.defer(ephemeral=True)
        row = await self.sheet.find_member(name) if name else await self.sheet.member_by_discord_id(interaction.user.id)
        if row is None:
            await interaction.followup.send("Not found in the clan's member list.", ephemeral=True)
            return
        await interaction.followup.send(embed=await self.ranks.overview(row), ephemeral=True)

    @rank.autocomplete("name")
    async def rank_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)

    @app_commands.command(name="name-change", description="Tell the bot you changed your in-game name")
    @app_commands.describe(new_name="Your new in-game name")
    async def name_change(self, interaction: discord.Interaction, new_name: str):
        """/clan name-change: a member reports their own new in-game name; it's checked and applied."""
        await interaction.response.defer(ephemeral=True)
        row = await self.sheet.member_by_discord_id(interaction.user.id)
        if row is None:
            await interaction.followup.send("You're not registered as a clan member.", ephemeral=True)
            return
        await interaction.followup.send(await self.names.report(row, new_name, interaction.user), ephemeral=True)

    @app_commands.command(name="ping", description="Check that the bot is online")
    async def ping(self, interaction: discord.Interaction):
        """/clan ping: shows the bot is online, how fast it answers, and its version."""
        latency = round(interaction.client.latency * 1000)
        await interaction.response.send_message(f"Pong ({latency} ms) · {naming.CLAN_NAME} bot v{__version__}",
                                                ephemeral=True)


# ---------- /clan-staff (Staff only) ----------

class StaffTestGroup(app_commands.Group):
    """/clan-staff test ...: check that the bot can reach the sheet and Wise Old Man."""

    def __init__(self, config: Config, sheet: Sheet, wom: Wom):
        super().__init__(name="test", description="Test the integrations")
        self.config = config
        self.sheet = sheet
        self.wom = wom

    @app_commands.command(name="sheet", description="Read the Google Sheet")
    async def test_sheet(self, interaction: discord.Interaction):
        """/clan-staff test sheet: the tabs, number of members per status and number of Points rows."""
        await interaction.response.defer(ephemeral=True)
        tabs = await self.sheet.tab_names()
        members = await self.sheet.members()
        totals = await self.sheet.totals()
        by_status: dict[str, int] = {}
        for m in members:
            by_status[m.get("status") or "(empty)"] = by_status.get(m.get("status") or "(empty)", 0) + 1
        status_text = ", ".join(f"{s}: {n}" for s, n in sorted(by_status.items())) or "none"
        await interaction.followup.send(
            f"✅ Sheet connected.\n"
            f"Tabs: {', '.join(tabs)}\n"
            f"Members: {len(members)} ({status_text})\n"
            f"Points rows: {len(totals)}",
            ephemeral=True,
        )

    @app_commands.command(name="wom", description="Read the Wise Old Man group")
    async def test_wom(self, interaction: discord.Interaction):
        """/clan-staff test wom: the WOM group's name, number of members and most common roles."""
        await interaction.response.defer(ephemeral=True)
        try:
            group = await self.wom.group(self.config.wom_group_id, fresh=True)
        except WomError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        roles: dict[str, int] = {}
        for m in group.members:
            roles[m.role] = roles.get(m.role, 0) + 1
        role_text = ", ".join(f"{r}: {n}" for r, n in sorted(roles.items(), key=lambda x: -x[1])[:10])
        await interaction.followup.send(
            f"✅ WOM connected: **{group.name}** (id {group.id})\n"
            f"Members: {len(group.members)}\n"
            f"Top roles: {role_text or 'none'}",
            ephemeral=True,
        )

    @app_commands.command(name="compare", description="Compare the WOM group with the Members tab")
    async def test_compare(self, interaction: discord.Interaction):
        """/clan-staff test compare: who is in the WOM group but not active in the sheet, and the other way
        round (old names in the sheet's aliases count as a match)."""
        await interaction.response.defer(ephemeral=True)
        try:
            group = await self.wom.group(self.config.wom_group_id, fresh=True)
        except WomError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        members = [m for m in await self.sheet.members() if m.get("status") in ACTIVE_STATUSES]
        wom_names = {normalize(m.display_name): m.display_name for m in group.members}
        sheet_names: dict[str, str] = {}
        for m in members:
            for n in [m.get("rsn", "")] + m.get("aliases", "").split(";"):
                if n.strip():
                    sheet_names[normalize(n)] = m.get("rsn", "")
        # alt accounts: checked too, but never shown as a problem
        alts = {normalize(a): (a, m.get("rsn", "")) for m in members for a in alts_of(m)}
        only_wom = sorted(v for k, v in wom_names.items() if k not in sheet_names and k not in alts)
        only_sheet = sorted({m.get("rsn", "") for m in members
                             if normalize(m.get("rsn", "")) not in wom_names})
        alts_in = sorted(f"{a} ({main})" for k, (a, main) in alts.items() if k in wom_names)
        alts_out = sorted(f"{a} ({main})" for k, (a, main) in alts.items() if k not in wom_names)
        await interaction.followup.send(
            f"In WOM: {len(wom_names)} · active/trial in sheet: {len(members)}\n"
            f"**In WOM but not in the sheet ({len(only_wom)}):** {_short_list(only_wom)}\n"
            f"**In the sheet but not in WOM ({len(only_sheet)}):** {_short_list(only_sheet)}\n"
            f"Alt accounts, for information ({len(alts)}): in WOM {_short_list(alts_in)} · "
            f"not in WOM {_short_list(alts_out)}",
            ephemeral=True,
        )


class StaffRankGroup(app_commands.Group):
    """/clan-staff rank set: set a member's rank by hand (corrections, migration, the hand ranks such as Staff:
    HAND_RANKS in .env)."""

    def __init__(self, sheet: Sheet, names: NameChanges, ranks: Ranks):
        super().__init__(name="rank", description="Members' ranks")
        self.sheet, self.names, self.ranks = sheet, names, ranks

    @app_commands.command(name="set", description="Set a member's rank by hand (also Staff and other hand ranks)")
    @app_commands.describe(member="In-game name", rank="The rank (Staff and other hand ranks are only set this way)")
    async def set(self, interaction: discord.Interaction, member: str, rank: str):
        await interaction.response.defer(ephemeral=True)
        row = await self.sheet.find_member(member)
        if row is None:
            await interaction.followup.send(f"No registered member found for **{member}**.", ephemeral=True)
            return
        hand = rl.hand_rank(rank)  # Staff and the other HAND_RANKS: not in the Ranks tab
        found = None if hand else rl.find_rank(await self.ranks.ranks(), rank)
        if found is None and not hand:
            await interaction.followup.send(f"Unknown rank `{rank}`.", ephemeral=True)
            return
        name = found.name if found else hand
        roles = await self.ranks.set_rank(row, name, found)
        await self.ranks.record(row, name, "manual", interaction.user.id)
        await self.names.notify(discord.Embed(
            title="Rank set by hand", colour=discord.Colour.blue(),
            description=f"**{row['rsn']}** (<@{row['discord_id']}>) is now **{name}** (was "
                        f"{row.get('rank') or 'empty'}), set by {interaction.user.mention}.\n{roles}"))
        await interaction.followup.send(f"✅ **{row['rsn']}** is now **{name}** in the sheet. {roles}\n"
                                        "Set it in game too.", ephemeral=True)

    @set.autocomplete("member")
    async def member_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)

    @set.autocomplete("rank")
    async def rank_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        names = [r.name for r in await self.ranks.ranks()] + list(reversed(rl.HAND_RANKS))
        return [app_commands.Choice(name=n, value=n) for n in names if rl.normalize(current) in rl.normalize(n)][:25]


class StaffAltGroup(app_commands.Group):
    """/clan-staff alt add / remove / list: alt accounts may be in the clan with the alt rank (ALT_RANK in
    .env); members request them and only Staff add them. They are kept in the Members tab, column alts, of the
    member's row. An alt's drops count for its owner (the Discord account), and the WOM comparisons know them."""

    def __init__(self, sheet: Sheet, names: NameChanges):
        super().__init__(name="alt", description="Members' alt accounts")
        self.sheet = sheet
        self.names = names

    @app_commands.command(name="add", description="Add an alt account to a member")
    @app_commands.describe(member="The member's in-game name", alt="The alt account's in-game name")
    async def add(self, interaction: discord.Interaction, member: str, alt: app_commands.Range[str, 1, 12]):
        await interaction.response.defer(ephemeral=True)
        alt = alt.strip()
        members = await self.sheet.members()
        row = pl.find_member(member, members)
        if row is None:
            await interaction.followup.send(f"No registered member found for **{member}**.", ephemeral=True)
            return
        taken = name_owner(members, alt)
        if taken:
            what = "an alt of" if any(same_name(a, alt) for a in alts_of(taken)) else "the in-game name of"
            await interaction.followup.send(f"**{alt}** is already {what} **{taken.get('rsn')}** "
                                            f"(<@{taken.get('discord_id')}>).", ephemeral=True)
            return
        alts = alts_of(row) + [alt.lower()]
        await self.sheet.save_member(int(row["discord_id"]), {"alts": "; ".join(alts)})
        await self.names.notify(discord.Embed(
            title="Alt account added", colour=discord.Colour.blue(),
            description=f"**{alt}** is now an alt of **{row['rsn']}** (<@{row['discord_id']}>), added by "
                        f"{interaction.user.mention}."))
        await interaction.followup.send(
            f"✅ **{alt}** added as an alt of **{row['rsn']}** ({len(alts)} alt(s)).\nIn game: give it the "
            f"**{naming.ALT_RANK}** rank; it shows in the Wise Old Man group with that rank.", ephemeral=True)

    @app_commands.command(name="remove", description="Remove an alt account from a member")
    @app_commands.describe(alt="The alt account's in-game name")
    async def remove(self, interaction: discord.Interaction, alt: str):
        await interaction.response.defer(ephemeral=True)
        row = alt_owner(await self.sheet.members(), alt)
        if row is None:
            await interaction.followup.send(f"**{alt}** isn't anyone's alt account in the sheet.", ephemeral=True)
            return
        alts = [a for a in alts_of(row) if not same_name(a, alt)]
        await self.sheet.save_member(int(row["discord_id"]), {"alts": "; ".join(alts)})
        await self.names.notify(discord.Embed(
            title="Alt account removed", colour=discord.Colour.blue(),
            description=f"**{alt}** is no longer an alt of **{row['rsn']}** (<@{row['discord_id']}>), removed by "
                        f"{interaction.user.mention}."))
        await interaction.followup.send(f"✅ **{alt}** removed from **{row['rsn']}**'s alt accounts. In game: "
                                        f"remove its {naming.ALT_RANK} rank if it left the clan.", ephemeral=True)

    @app_commands.command(name="list", description="Alt accounts of one member, or of everyone")
    @app_commands.describe(member="Only this member (leave empty for everyone)")
    async def list_alts(self, interaction: discord.Interaction, member: str | None = None):
        await interaction.response.defer(ephemeral=True)
        members = await self.sheet.members()
        rows = [r for r in members if alts_of(r)]
        if member:
            row = pl.find_member(member, members)
            rows = [row] if row else []
        lines = [f"• **{r.get('rsn')}** (<@{r.get('discord_id')}>): {', '.join(alts_of(r)) or 'no alts'}"
                 for r in rows]
        await interaction.followup.send(("\n".join(lines) or "No alt accounts in the sheet.")[:1900], ephemeral=True)

    @add.autocomplete("member")
    @list_alts.autocomplete("member")
    async def member_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)

    @remove.autocomplete("alt")
    async def alt_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        typed = normalize(current)
        return [app_commands.Choice(name=f"{a} (alt of {r.get('rsn')})", value=a)
                for r in self.sheet.cached_members() for a in alts_of(r) if typed in normalize(a)][:25]


class StaffApplicationsGroup(app_commands.Group):
    """/clan-staff applications ..."""

    def __init__(self, apps: Applications):
        super().__init__(name="applications", description="Applications")
        self.apps = apps

    @app_commands.command(name="post-button", description="Post the 'Open application' button in this channel")
    async def post_button(self, interaction: discord.Interaction):
        """/clan-staff applications post-button: post the message with the "Open application" button that
        new applicants click (normally once, in the channel where people apply)."""
        await interaction.channel.send(embed=discord.Embed(title=APPLY_TITLE, description=APPLY_TEXT,
                                                           colour=discord.Colour.dark_red()),
                                       view=OpenView(self.apps))
        await interaction.response.send_message("Posted.", ephemeral=True)


class StaffMemberGroup(app_commands.Group):
    """/clan-staff member rename / kick / ban / unban / status (kick, ban and unban: offboarding.py). The
    inactivity check has no command: it runs every Monday."""

    def __init__(self, sheet: Sheet, names: NameChanges, offboarding: Offboarding):
        super().__init__(name="member", description="Clan members")
        self.sheet = sheet
        self.names = names
        self.offboarding = offboarding

    async def _row(self, interaction: discord.Interaction, member: str) -> dict | None:
        row = await self.sheet.find_member(member)
        if row is None:
            await interaction.followup.send(f"No registered member found for **{member}**.", ephemeral=True)
        return row

    @app_commands.command(name="kick", description="Kick a member (e.g. inactive): points kept, may re-apply")
    @app_commands.describe(member="In-game name", reason="Why (default: inactive)")
    async def kick(self, interaction: discord.Interaction, member: str, reason: str = "inactive"):
        await interaction.response.defer(ephemeral=True)
        if row := await self._row(interaction, member):
            answer = await self.offboarding.kick(row, interaction.user, reason)
            await interaction.followup.send(embed=answer_embed(answer, f"Kicked: {row['rsn']}",
                                                               discord.Colour.orange()), ephemeral=True)

    @app_commands.command(name="ban", description="Ban a member: Discord ban, points deleted, can't re-apply")
    @app_commands.describe(member="In-game name", reason="Why (required; saved in the sheet)")
    async def ban(self, interaction: discord.Interaction, member: str, reason: app_commands.Range[str, 3, 500]):
        await interaction.response.defer(ephemeral=True)
        if row := await self._row(interaction, member):
            answer = await self.offboarding.ban(row, interaction.user, reason)
            await interaction.followup.send(embed=answer_embed(answer, f"Banned: {row['rsn']}", discord.Colour.red()),
                                            ephemeral=True)

    @app_commands.command(name="unban", description="Lift a ban: status archived, they may re-apply")
    @app_commands.describe(member="In-game name", reason="Why (required)")
    async def unban(self, interaction: discord.Interaction, member: str, reason: app_commands.Range[str, 3, 500]):
        await interaction.response.defer(ephemeral=True)
        if row := await self._row(interaction, member):
            answer = await self.offboarding.unban(row, interaction.user, reason)
            await interaction.followup.send(embed=answer_embed(answer, f"Unbanned: {row['rsn']}",
                                                               discord.Colour.green()), ephemeral=True)

    @app_commands.command(name="status", description="Change a member's status in the sheet only")
    @app_commands.describe(member="In-game name", status="The new status")
    @app_commands.choices(status=[app_commands.Choice(name=s, value=s) for s in STATUSES])
    async def status(self, interaction: discord.Interaction, member: str, status: str):
        await interaction.response.defer(ephemeral=True)
        if row := await self._row(interaction, member):
            answer = await self.offboarding.set_status(row, status, interaction.user)
            await interaction.followup.send(embed=discord.Embed(
                title="Status changed" if answer.startswith("✅") else "Not done", description=answer,
                colour=discord.Colour.blue() if answer.startswith("✅") else discord.Colour.orange()), ephemeral=True)

    @kick.autocomplete("member")
    @ban.autocomplete("member")
    @status.autocomplete("member")
    async def any_member(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ALL_STATUSES)

    @unban.autocomplete("member")
    async def banned_member(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, {"banned"})

    @app_commands.command(name="rename", description="Change a member's in-game name in the sheet")
    @app_commands.describe(member="Current in-game name", new_name="New in-game name")
    async def rename(self, interaction: discord.Interaction, member: str, new_name: str):
        """/clan-staff member rename: Staff report a member's name change (same checks as the member's
        own /clan name-change)."""
        await interaction.response.defer(ephemeral=True)
        row = await self.sheet.find_member(member)
        if row is None:
            await interaction.followup.send(f"No registered member found for **{member}**.", ephemeral=True)
            return
        await interaction.followup.send(await self.names.report(row, new_name, interaction.user), ephemeral=True)

    @rename.autocomplete("member")
    async def rename_member(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ALL_STATUSES)


POINT_TYPES = [app_commands.Choice(name=t, value=t) for t in (pl.PVM, pl.COMMUNITY)]


class StaffPointsGroup(app_commands.Group):
    """/clan-staff points add / remove: Staff give bonus points or take points away by hand.
    Each one is a row in Point Submissions (removals as a negative amount) and a notice in the
    staff notifications channel."""

    def __init__(self, sheet: Sheet, names: NameChanges, ranks: Ranks | None = None):
        super().__init__(name="points", description="Add or remove a member's points")
        self.sheet = sheet
        self.names = names
        self.ranks = ranks

    @app_commands.command(name="add", description="Give a member points (bonus, event, correction)")
    @app_commands.describe(member="In-game name", point_type="PvM or Community", amount="How many points",
                           reason="Why (saved in the sheet)")
    @app_commands.choices(point_type=POINT_TYPES)
    async def add(self, interaction: discord.Interaction, member: str, point_type: app_commands.Choice[str],
                  amount: app_commands.Range[int, 1, 10000], reason: app_commands.Range[str, 3, 200]):
        await self._change(interaction, member, point_type.value, amount, reason, add=True)

    @app_commands.command(name="remove", description="Take points away from a member (mistake, abuse)")
    @app_commands.describe(member="In-game name", point_type="PvM or Community", amount="How many points",
                           reason="Why (saved in the sheet)")
    @app_commands.choices(point_type=POINT_TYPES)
    async def remove(self, interaction: discord.Interaction, member: str, point_type: app_commands.Choice[str],
                     amount: app_commands.Range[int, 1, 10000], reason: app_commands.Range[str, 3, 200]):
        await self._change(interaction, member, point_type.value, amount, reason, add=False)

    @add.autocomplete("member")
    @remove.autocomplete("member")
    async def member_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)

    async def _change(self, interaction: discord.Interaction, name: str, point_type: str, amount: int, reason: str,
                      add: bool):
        """Write the row, then show the Staff member (only them) and the staff notifications channel the result."""
        await interaction.response.defer(ephemeral=True)
        row = await self.sheet.find_member(name)
        if row is None:
            await interaction.followup.send(f"No registered member found for **{name}**.", ephemeral=True)
            return
        entry = pl.staff_entry(row, point_type, amount, add, reason, interaction.user.id, now_text())
        entry_id = (await self.sheet.add_point_entries([entry]))[0]
        if add and self.ranks:  # added points may reach Corporal or Sergeant
            background(self.ranks.after_points({row["discord_id"]}))
        totals = await self.sheet.totals_for(row["discord_id"]) or {}
        total = totals.get("pvm_total" if point_type == pl.PVM else "community_total") or "?"
        verb = "added to" if add else "removed from"
        text = (f"**{amount} {point_type}** {verb} **{row['rsn']}** (<@{row['discord_id']}>) by "
                f"{interaction.user.mention}.\nReason: {reason}\nNew {point_type} total: **{total}** · "
                f"sheet row {entry_id}")
        await interaction.followup.send(text, ephemeral=True)
        colour = discord.Colour.green() if add else discord.Colour.orange()
        await self.names.notify(discord.Embed(title=f"Points {'added' if add else 'removed'} by Staff",
                                              description=text, colour=colour))


class StaffMaintenanceGroup(app_commands.Group):
    """/clan-staff maintenance ..."""

    def __init__(self, nightly: Nightly):
        super().__init__(name="maintenance", description="Bot maintenance")
        self.nightly = nightly

    @app_commands.command(name="run-check", description="Run the weekly check now (points merge, names, nicknames)")
    async def run_check(self, interaction: discord.Interaction):
        """/clan-staff maintenance run-check: run the weekly check now instead of waiting for Monday."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send("Done; the summary is in the staff notifications channel.",
                                        embed=await self.nightly.run(), ephemeral=True)


class BotwGroup(app_commands.Group):
    """/clan botw score: a member's Boss of the Week score this week and what it's worth."""

    def __init__(self, sheet: Sheet):
        super().__init__(name="botw", description="Boss of the Week")
        self.sheet = sheet

    @app_commands.command(name="score", description="Boss of the Week points this week")
    @app_commands.describe(name="In-game name (empty = yourself)")
    async def score(self, interaction: discord.Interaction, name: str | None = None):
        await interaction.response.defer(ephemeral=True)
        member = await (self.sheet.find_member(name) if name else self.sheet.member_by_discord_id(interaction.user.id))
        if member is None:
            await interaction.followup.send(f"No registered member found for {name or 'you'}.", ephemeral=True)
            return
        week = wl.week_of(discord.utils.utcnow())
        botw = wl.parse_weeks(await self.sheet.botw_weeks()).get(week)
        if botw is None:
            await interaction.followup.send("There's no Boss of the Week this week.", ephemeral=True)
            return
        score = wl.tally(await self.sheet.botw_entries(), week).get(member["discord_id"], 0)
        thresholds = wl.parse_thresholds(await self.sheet.botw_thresholds())
        reached = wl.reward_for(score, thresholds)
        nxt = next((t for t in thresholds if t.botw_points > score), None)
        lines = [f"**{member['rsn']}**: **{score} BoTW points** ({', '.join(botw.bosses)}, approved drops only)."]
        if reached:
            lines.append(f"Reached {reached.botw_points}: worth {reached.pvm} PvM + {reached.community} Community.")
        if nxt:
            lines.append(f"Next: {nxt.botw_points} for {nxt.pvm} PvM + {nxt.community} Community "
                         f"({nxt.botw_points - score} to go).")
        if rewards := wl.kc_rewards(botw, wl.parse_drops(await self.sheet.botw_drops())):
            lines.append("Kill count points are added after the week: " + ", ".join(
                f"{d.item} ({d.boss}) for {d.points}" for d in rewards) + ".")
        lines.append(f"The points are handed out after {discord.utils.format_dt(wl.end_of(week), 'F')}.")
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @score.autocomplete("name")
    async def score_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return member_choices(interaction, self.sheet, current, ACTIVE_STATUSES)


class StaffBotwGroup(app_commands.Group):
    """/clan-staff botw drops: the drop list of a boss, edited in a pop-up.
    /clan-staff botw leaderboard: rewrite the BoTW Leaderboard tab now.
    /clan-staff botw leaderboard-reset: restart the leaderboard, after a warning and a second approval."""

    def __init__(self, config: Config, sheet: Sheet, prices: Prices, leaderboard: Leaderboard):
        super().__init__(name="botw", description="Boss of the Week")
        self.config = config
        self.sheet = sheet
        self.prices = prices
        self.leaderboard = leaderboard

    @app_commands.command(name="leaderboard-reset", description="Restart the Boss of the Week leaderboard (asks to "
                                                                "confirm)")
    async def reset_leaderboard(self, interaction: discord.Interaction):
        """a warning first, a second approval, and Staff are told in Staff notifications who did it."""
        embed = discord.Embed(
            title="⚠️ Restart the Boss of the Week leaderboard?", colour=discord.Colour.red(),
            description="All **wins and BoTW points** on the leaderboard start again from zero; only the running "
                        "week and later weeks count from now on. The current tab is kept as a copy in the sheet. "
                        "Staff are told in Staff notifications that you did this.\n\nAre you sure?")
        await interaction.response.send_message(embed=embed, view=ResetConfirm(self.config, self.leaderboard,
                                                                               interaction.user.id), ephemeral=True)

    @app_commands.command(name="leaderboard", description="Update the Boss of the Week leaderboard tab now")
    async def update_leaderboard(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(f"Updated: {await self.leaderboard.update()}", ephemeral=True)

    @app_commands.command(name="drops", description="Add or change a boss's Boss of the Week drops and points")
    @app_commands.describe(boss="Boss name (pick one from the list, or type a new boss)")
    async def drops(self, interaction: discord.Interaction, boss: app_commands.Range[str, 2, 60]):
        current = [d for d in wl.parse_drops(await self.sheet.botw_drops()) if normalize(d.boss) == normalize(boss)]
        boss = current[0].boss if current else boss.strip()
        await interaction.response.send_modal(DropsModal(self.sheet, self.prices, boss, current))

    @drops.autocomplete("boss")
    async def boss_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        bosses = sorted({d.boss for d in wl.parse_drops(await self.sheet.botw_drops())})
        typed = normalize(current)
        return [app_commands.Choice(name=b, value=b) for b in bosses if typed in normalize(b)][:25]


    # ---------- the BoTW Weeks tab without opening the sheet ----------

    @app_commands.command(name="week", description="Set up a Boss of the Week: bosses, password, message and notes")
    @app_commands.describe(week="The week (its Wednesday); empty = the upcoming week")
    async def week(self, interaction: discord.Interaction, week: str | None = None):
        day = wl.parse_date(week) if week else wl.upcoming_week(datetime.now(timezone.utc))
        if day is None or day.weekday() != 2:
            await interaction.response.send_message("Pick a week from the list (a week starts on a Wednesday).",
                                                    ephemeral=True)
            return
        row = next((r for r in await self.sheet.botw_weeks() if wl.parse_date(r.get("week_start", "")) == day), {})
        known = sorted({d.boss for d in wl.parse_drops(await self.sheet.botw_drops())}, key=str.lower)
        await interaction.response.send_modal(WeekModal(self, day, row, known))

    @app_commands.command(name="password", description="Set the Boss of the Week password")
    @app_commands.describe(password="The password members must show on their screenshots",
                           week="The week; empty = the next one to start (or the running one if it has no password)")
    async def password(self, interaction: discord.Interaction, password: app_commands.Range[str, 1, 100],
                       week: str | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        now = datetime.now(timezone.utc)
        weeks = wl.parse_weeks(await self.sheet.botw_weeks())
        day = wl.parse_date(week) if week else wl.password_week(now, weeks)
        if day is None or day not in weeks or not weeks[day].bosses:
            when = f"the week of {day:%a} {day.day} {day:%b}" if day else "that week"
            await interaction.followup.send(f"There's no Boss of the Week set up for {when}: use "
                                            f"`{naming.staff_command('botw week')}` first.", ephemeral=True)
            return
        await self.sheet.set_botw_week(day.isoformat(), {"password": password.strip()})
        posted = await self.post_password(interaction.client, day, password.strip(), weeks[day].bosses, now)
        await interaction.followup.send(
            f"🔑 Password for the week of {day:%a} {day.day} {day:%b} saved: **{password.strip()}**\n"
            + (posted or "The bot posts it in the events channel when the week starts (Wednesday 11:30 UK)."),
            ephemeral=True)

    @week.autocomplete("week")
    @password.autocomplete("week")
    async def week_name(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return [app_commands.Choice(name=label, value=day.isoformat())
                for label, day in wl.week_choices(datetime.now(timezone.utc))
                if current.lower() in label.lower() or current in day.isoformat()][:25]

    async def post_password(self, client: discord.Client, day, password: str, bosses: list[str], now) -> str:
        """A password set after the week started (the start message went out without it): posted in the events
        channel right away. Returns a line for the Staff member ("" when the week hasn't started)."""
        if not password or not wl.start_of(day) <= now < wl.end_of(day):
            return ""
        channel = client.get_channel(self.config.weekly_events_channel_id or 0)
        if channel is None:
            return "⚠️ The week already started, but the events channel isn't set: post the password yourself."
        await channel.send(f"🔑 **Boss of the Week password: {password}**\nBoss of the Week: **{', '.join(bosses)}**. "
                           "Show the password on your screenshot, with the date (clan event plugin).",
                           allowed_mentions=discord.AllowedMentions.none())
        return f"The week already started, so the password is posted in {channel.mention} now."


NONE_VALUE = "__no_botw__"  # the "No Boss of the Week this week" option of the boss lists


class WeekModal(discord.ui.Modal):
    """/clan-staff botw week: the week's row of BoTW Weeks in a pop-up, filled in with what the sheet has.
    The bosses are picked from lists of the bosses in BoTW Drops, with "No Boss of the Week this week";
    up to 49 bosses fit in two lists, more fall back to typing them."""

    def __init__(self, group: "StaffBotwGroup", day, row: dict, known: list[str]):
        super().__init__(title=f"Boss of the Week · {day:%a} {day.day} {day:%b}"[:45])
        self.group, self.day, self.known = group, day, known
        cell = str(row.get("bosses", ""))
        chosen = {b.strip() for b in re.split(r"[;,]", cell) if b.strip()}
        self.lists: list[discord.ui.Select] = []
        self.typed = None
        if len(known) <= 49:
            groups = [known[:24]] + ([known[24:]] if len(known) > 24 else [])
            for n, bosses in enumerate(groups):
                options = ([discord.SelectOption(label="🚫 No Boss of the Week this week", value=NONE_VALUE,
                                                 default=wl.no_botw(cell))] if n == 0 else [])
                options += [discord.SelectOption(label=b[:100], value=b[:100], default=b in chosen) for b in bosses]
                menu = discord.ui.Select(placeholder="Pick the boss(es)", min_values=0, max_values=len(options),
                                         options=options, required=False)
                label = f"Bosses {bosses[0][0]}–{bosses[-1][0]}" if len(groups) > 1 else "Bosses"
                self.add_item(discord.ui.Label(text=label, component=menu))
                self.lists.append(menu)
        else:
            self.typed = discord.ui.TextInput(label="Bosses (one per line, as in BoTW Drops)", max_length=500,
                                              style=discord.TextStyle.paragraph, required=False,
                                              default="\n".join(sorted(chosen)) or None)
            self.add_item(self.typed)
        self.password = discord.ui.TextInput(label="Password (may wait until Wednesday 11:30 UK)", max_length=100,
                                             required=False, default=str(row.get("password", "")) or None)
        self.message = discord.ui.TextInput(label="Message at the top of the announcement", max_length=1000,
                                            style=discord.TextStyle.paragraph, required=False,
                                            default=str(row.get("message", "")) or None)
        self.notes = discord.ui.TextInput(label="Notes (only in the sheet, for Staff)", max_length=500,
                                          style=discord.TextStyle.paragraph, required=False,
                                          default=str(row.get("notes", "")) or None)
        for item in (self.password, self.message, self.notes):
            self.add_item(item)

    def chosen_bosses(self) -> tuple[list[str] | None, str]:
        """(bosses, problem): the bosses picked ([] = "No Boss of the Week"), or None with what's wrong."""
        if self.typed is not None:
            bosses, problems = wl.resolve_bosses(self.typed.value, self.known)
            return (None, "\n".join(f"• {p}" for p in problems)) if problems else (bosses, "")
        picked = [v for menu in self.lists for v in menu.values]
        if NONE_VALUE in picked and len(picked) > 1:
            return None, "Pick either bosses or **No Boss of the Week this week**, not both."
        if not picked:
            return None, "Pick the boss(es), or **No Boss of the Week this week**."
        return ([] if picked == [NONE_VALUE] else [b for b in self.known if b in picked]), ""

    async def on_submit(self, interaction: discord.Interaction):
        bosses, problem = self.chosen_bosses()
        if bosses is None:
            await interaction.response.send_message(f"Nothing saved. {problem}", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        password = self.password.value.strip()
        await self.group.sheet.set_botw_week(self.day.isoformat(), {
            "bosses": "; ".join(bosses) if bosses else wl.NO_BOTW, "password": password,
            "message": self.message.value.strip(), "notes": self.notes.value.strip()})
        now = datetime.now(timezone.utc)
        lines = [f"✅ Boss of the Week for the week of **{self.day:%a} {self.day.day} {self.day:%b}** saved in BoTW "
                 "Weeks:", f"• Bosses: **{', '.join(bosses) or 'No Boss of the Week this week'}**"]
        if bosses:
            lines.append("• Password: " + (f"**{password}**" if password else
                                           f"not set yet (add it with `{naming.staff_command('botw password')}` "
                                           "before Wednesday 11:30 UK)"))
        if self.message.value.strip():
            lines.append("• Message: " + self.message.value.strip()[:200])
        announced = next((r.get("info", "") for r in await self.group.sheet.weekly_log()
                          if r.get("step") == "announce" and wl.parse_date(r.get("week_start", "")) == self.day), None)
        if announced is not None and bosses and "botw=later" in announced.split(";"):
            lines.append("📣 This week was announced as \"decided at a later moment\": the bot posts this Boss of the "
                         "Week in the events channel within 5 minutes.")
        elif announced is not None:
            lines.append("⚠️ This week was already announced: the announcement isn't posted again, but the new "
                         "bosses count for submissions and the payout. Before the week starts, the bot still makes "
                         "a Wise Old Man competition for new bosses; after that, make it by hand.")
        posted = await self.group.post_password(interaction.client, self.day, password, bosses, now)
        if posted:
            lines.append(posted)
        await interaction.followup.send("\n".join(lines)[:2000], ephemeral=True)


class ResetConfirm(discord.ui.View):
    """The second approval for the leaderboard reset: only the Staff member who ran the command can click, within
    2 minutes."""

    def __init__(self, config: Config, leaderboard: Leaderboard, user_id: int):
        super().__init__(timeout=120)
        self.config, self.leaderboard, self.user_id = config, leaderboard, user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="Yes, restart the leaderboard", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="Restarting the leaderboard…", embed=None, view=None)
        copy = await self.leaderboard.reset(interaction.user.id)
        channel = interaction.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel:
            await channel.send(f"<@&{self.config.staff_role_id}>", embed=discord.Embed(
                title="⚠️ Boss of the Week leaderboard restarted", colour=discord.Colour.orange(),
                description=f"Restarted by {interaction.user.mention}. The old leaderboard is kept in the sheet as the "
                            f"tab **{copy}**."), allowed_mentions=discord.AllowedMentions(roles=True))
        await interaction.edit_original_response(content=f"✅ Leaderboard restarted. The old one is the tab **{copy}**;"
                                                         " Staff were told in Staff notifications.")

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="Cancelled: nothing changed.", embed=None, view=None)


class DropsModal(discord.ui.Modal):
    """The pop-up: one drop per line ("Zaryte vambraces: 100"); it shows the boss's current list, and what Staff
    send becomes the boss's new list (so a line removed here is removed from the sheet)."""

    def __init__(self, sheet: Sheet, prices: Prices, boss: str, current: list[wl.Drop]):
        super().__init__(title=f"BoTW drops: {boss}"[:45])
        self.sheet, self.prices, self.boss = sheet, prices, boss
        self.lines = discord.ui.TextInput(
            label="One drop per line: item: points", style=discord.TextStyle.paragraph, max_length=4000,
            default="\n".join(f"{d.item}: {d.points}" for d in current) or None,
            placeholder="Zaryte vambraces: 100\nNihil horn: 70\nAncient hilt: 50")
        self.add_item(self.lines)

    async def on_submit(self, interaction: discord.Interaction):
        drops, problems = wl.parse_drop_lines(self.lines.value)
        if problems or not drops:
            await interaction.response.send_message(
                "Nothing saved. These lines can't be read (use `item: points`):\n"
                + "\n".join(f"• {p}" for p in problems or ["(no drops)"]), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.sheet.set_botw_drops(self.boss, drops)
        unknown = []
        for item, points in drops:  # spelling check against the Wiki's GE item list (untradeables aren't in it)
            if wl.Drop(self.boss, item, points).kc is not None:  # "25 KC": a KC reward, not an item
                continue
            try:
                if await self.prices.price(item) is None:
                    unknown.append(item)
            except PriceUnavailable:
                break
        text = f"Saved **{len(drops)} drop(s)** for **{self.boss}** in BoTW Drops:\n" + "\n".join(
            f"• {item}: {points}" for item, points in drops)
        if unknown:
            text += ("\n\n⚠️ Not found in the OSRS Wiki's GE item list (fine for untradeables like pets; otherwise "
                     "check the spelling): " + ", ".join(unknown))
        await interaction.followup.send(text[:2000], ephemeral=True)


class StaffWeeklyGroup(app_commands.Group):
    """/clan-staff weekly status / run: what's set up for Skill/Boss of the Week, and run the check now."""

    def __init__(self, sheet: Sheet, weekly: Weekly):
        super().__init__(name="weekly", description="Skill of the Week / Boss of the Week")
        self.sheet = sheet
        self.weekly = weekly

    @app_commands.command(name="status", description="This week and next week: skill, boss, password, steps done")
    async def status(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        now = discord.utils.utcnow()
        weeks = wl.parse_weeks(await self.sheet.botw_weeks())
        drops = wl.parse_drops(await self.sheet.botw_drops())
        log_rows = await self.sheet.weekly_log()
        embed = discord.Embed(title="Skill of the Week / Boss of the Week", colour=discord.Colour.gold())
        for label, week in (("This week", wl.week_of(now)), ("Next week", wl.week_of(now) + wl.WEEK)):
            steps = [r["step"] for r in log_rows if wl.parse_date(r.get("week_start", "")) == week]
            info = next((r.get("info", "") for r in log_rows if wl.parse_date(r.get("week_start", "")) == week
                         and r.get("step") == "announce"), "")
            botw = weeks.get(week)
            botw_text = (f"{', '.join(botw.bosses)} · {len(wl.drops_of(botw, drops))} drops · password "
                         f"{'set' if botw.password else '**missing**'}") if botw else "**not set up**"
            embed.add_field(name=f"{label} (from {week:%a} {week.day} {week:%b} 11:30 UK)", inline=False,
                            value=f"BoTW: {botw_text}\nSoTW: {info or 'not announced yet'}\n"
                                  f"Steps done: {', '.join(steps) or 'none'}"[:1024])
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="run", description="Run the weekly check now (only does what's due)")
    async def run(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        ran = await self.weekly.tick()
        await interaction.followup.send("\n".join(ran) or "Nothing is due right now.", ephemeral=True)


class StaffGroup(app_commands.Group):
    """/clan-staff: all Staff commands; only people with the Staff role can use them."""

    def __init__(self, config: Config, sheet: Sheet, wom: Wom, apps: Applications, names: NameChanges,
                 nightly: Nightly, weekly: Weekly, prices: Prices, leaderboard: Leaderboard, ranks: Ranks,
                 offboarding: Offboarding):
        super().__init__(
            name=naming.STAFF_COMMAND,
            description=f"{naming.CLAN_NAME} staff commands",
            guild_only=True,
            # hides the command for regular members by default; restrict it to the Staff role
            # in Server Settings -> Integrations. The Staff role itself is checked by StaffCheckedTree.
            default_permissions=discord.Permissions(manage_messages=True),
        )
        self.config = config
        self.add_command(StaffTestGroup(config, sheet, wom))
        self.add_command(StaffApplicationsGroup(apps))
        self.add_command(StaffMemberGroup(sheet, names, offboarding))
        self.add_command(StaffAltGroup(sheet, names))
        self.add_command(StaffRankGroup(sheet, names, ranks))
        self.add_command(StaffPointsGroup(sheet, names, ranks))
        self.add_command(StaffMaintenanceGroup(nightly))
        self.add_command(StaffBotwGroup(config, sheet, prices, leaderboard))
        self.add_command(StaffWeeklyGroup(sheet, weekly))



class StaffCheckedTree(app_commands.CommandTree):
    """The bot's slash commands. Before every /clan-staff command (and its name suggestions) the Staff role is
    checked here: discord.py only runs a group's own check for commands directly in it, and every Staff command
    sits in a subgroup (member, points, rank, ...), so a check on /clan-staff itself would never run."""

    def __init__(self, client: discord.Client, staff_role_id: int):
        super().__init__(client)
        self.staff_role_id = staff_role_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        command = interaction.command
        root = getattr(command, "root_parent", None) or command
        if getattr(root, "name", "") != naming.STAFF_COMMAND:
            return True
        if has_staff_role(interaction.user, self.staff_role_id):
            return True
        if interaction.type == discord.InteractionType.application_command:
            await interaction.response.send_message("Only Staff can use this command.", ephemeral=True)
        return False


def _short_list(names: list[str], limit: int = 25) -> str:
    """Names separated by commas; after `limit` names only how many more there are (Discord limits length)."""
    if not names:
        return "none"
    text = ", ".join(names[:limit])
    return text + (f" … (+{len(names) - limit} more)" if len(names) > limit else "")
