"""Name changes: found on Wise Old Man (hourly check) or reported
with a command. A change is applied right away – Members tab: new RSN, the old one to the aliases;
Discord nickname = new RSN – and Staff get a notice in the staff notifications channel."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import tasks

from . import application_logic as logic
from .applications import Applications
from .config import Config
from .hiscores import Hiscores, HiscoresUnavailable, PlayerNotFound
from .names import alt_owner, alts_of, normalize, same_name
from .sheets import Sheet
from .wom import NameChange, Wom, WomError

log = logging.getLogger("clanbot.name_changes")

WOM_CHECK_MINUTES = 60  # how often Wise Old Man is asked for new name changes
LOOKBACK = timedelta(days=8)  # the weekly check reads older pages of name changes back to this (a day of overlap)


def reaches_back_to(batch: list[NameChange], cutoff: datetime) -> bool:
    """Whether this page of name changes (newest first) still has changes from after the cutoff, so the next
    (older) page may matter. A change without a readable time counts as recent."""
    for change in batch:
        try:
            if datetime.fromisoformat(change.created_at.replace("Z", "+00:00")) >= cutoff:
                return True
        except ValueError:
            return True
    return False


def final_name(name: str, changes: list[NameChange]) -> str:
    """The name an account has now, following WOM's approved name changes from `name` (also a chain A → B → C
    between two checks). Only changes made after the account got the name count, so a name that another player used
    before (or a change back, A → B → A) doesn't lead anywhere wrong."""
    approved = [c for c in changes if c.status == "approved"]
    since = max((c.created_at for c in approved if same_name(c.new_name, name)), default="")
    current = name
    for _ in range(len(approved)):  # every step uses a newer change, so this ends
        later = [c for c in approved if same_name(c.old_name, current) and c.created_at > since]
        if not later:
            break
        step = min(later, key=lambda c: c.created_at)  # the first change after the account got this name
        current, since = step.new_name, step.created_at
    return current


def wom_changes_to_apply(changes: list[NameChange], members: list[dict[str, str]]) -> list[tuple[dict, str]]:
    """(member row, new name) for WOM name changes the sheet doesn't have yet: each member's in-game name followed
    through the approved changes (A → B → C gives C; a change back and forth gives nothing)."""
    result = []
    for row in members:
        if row.get("rsn") and not same_name(new := final_name(row["rsn"], changes), row["rsn"]):
            result.append((row, new))
    return result


def alt_changes_to_apply(changes: list[NameChange], members: list[dict[str, str]]) -> list[tuple[dict, str, str]]:
    """(member row, old alt name, new alt name) for WOM name changes of alt accounts: the bot only updates the
    member's alts column, without a notice or a nickname change. Chains are followed too."""
    result = []
    for row in members:
        for alt in alts_of(row):
            new = final_name(alt, changes)
            if not same_name(new, alt) and not alt_owner(members, new):
                result.append((row, alt, new))
    return result


def renamed_alts(row: dict[str, str], renames: dict[str, str]) -> str:
    """The member's alts column with the renamed alts (old name -> new name) replaced, in lower case."""
    return "; ".join(next((new.lower() for old, new in renames.items() if same_name(old, a)), a) for a in alts_of(row))


def owner_of(members: list[dict[str, str]], name: str, except_id: str) -> dict[str, str] | None:
    """The member (other than except_id) whose RSN is this name."""
    return next((r for r in members if r.get("discord_id") != except_id and same_name(r.get("rsn", ""), name)), None)


class NameChanges:
    """Applies name changes (from WOM or a command) to the sheet and Discord, and posts Staff notices."""

    # runs after each hourly check, so a rename is known before someone counts as having left the clan
    after_wom_check = None

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, wom: Wom, hiscores: Hiscores,
                 apps: Applications):
        self.client = client
        self.config = config
        self.sheet = sheet
        self.wom = wom
        self.hiscores = hiscores
        self.apps = apps
        self.wom_check = tasks.loop(minutes=WOM_CHECK_MINUTES)(self._hourly)
        self.wom_check.before_loop(self.client.wait_until_ready)
        # name conflicts Staff were already told about since the bot started (so they aren't told every hour)
        self._warned: set[str] = set()

    async def report(self, row: dict[str, str], new_name: str, reporter: discord.abc.User) -> str:
        """A name change reported with a command (/clan name-change by the member, or /clan-staff member
        rename by Staff). Checks the new name, then applies it. Returns the answer for the person who reported it."""
        new_name = new_name.strip()
        if not logic.is_valid_rsn(new_name):
            return f"`{new_name}` is not a valid in-game name (1–12 letters, numbers, spaces, `-` or `_`)."
        if same_name(row.get("rsn", ""), new_name):
            return f"**{new_name}** is already the name in the clan sheet."
        other = owner_of(await self.sheet.members(), new_name, row.get("discord_id", ""))
        if other:
            return f"**{new_name}** belongs to another clan member in the sheet. Ask Staff to sort it out."
        try:  # the new name must exist in-game
            await self.hiscores.levels(new_name)
        except PlayerNotFound:
            return f"**{new_name}** was not found on the OSRS hiscores. Check the spelling and try again."
        except HiscoresUnavailable:
            return "The OSRS hiscores are not reachable right now. Please try again later."
        await self.apply(row, new_name, f"Reported by {reporter.mention}")
        return f"Done: **{row.get('rsn')}** is now **{new_name}** in the clan sheet."

    async def apply(self, row: dict[str, str], new_name: str, source: str):
        """Make the change: Members tab (new RSN, old one added to the aliases), Discord nickname, and a notice
        for Staff in the staff notifications channel. `source` says where the change came from."""
        old_name = row.get("rsn", "")
        aliases = logic.rename_aliases(row.get("aliases", ""), old_name, new_name)
        discord_id = row.get("discord_id", "")
        await self.apps.save_member(int(discord_id), {"rsn": new_name, "aliases": aliases})
        member = await self._member(discord_id)
        await self.apps.sync_nickname(member, new_name)
        embed = discord.Embed(title="Name change", colour=discord.Colour.blue(),
                              description=f"<@{discord_id}>: **{old_name}** → **{new_name.lower()}**")
        embed.add_field(name="Source", value=source)
        embed.add_field(name="Old names", value=aliases or "–")
        if member is None:
            embed.add_field(name="Discord", value="Not in the Discord server: nickname not changed", inline=False)
        await self.notify(embed)
        log.info("Name change %s -> %s (%s)", old_name, new_name, source)

    async def notify(self, embed: discord.Embed):
        """Post a notice in the staff notifications channel (also used by the weekly check), without pings."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None:
            log.warning("STAFF_NOTIFY_CHANNEL_ID not set or not found; notice not posted: %s", embed.description)
            return
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    async def _member(self, discord_id: str) -> discord.Member | None:
        """The member in the Discord server, or None if they're not (or no longer) in it."""
        guild = self.client.get_guild(self.config.guild_id)
        if not discord_id.isdigit() or guild is None:
            return None
        member = guild.get_member(int(discord_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(discord_id))
            except discord.NotFound:
                return None
        return member

    async def _hourly(self):
        """Every hour: the name changes (unless switched off in FEATURES_OFF), then what runs after them (members
        who left the WOM group, max total level congratulations)."""
        if self.config.on("name_changes"):
            await self._check_wom()
        elif self.after_wom_check:
            await self.after_wom_check()

    async def _check_wom(self, pages: int = 1) -> int:
        """Apply WOM name changes the sheet doesn't have yet; returns how many. Runs every hour (latest 50
        changes); the weekly check looks further back (more pages) to catch changes missed while the bot was
        offline."""
        applied = 0
        try:
            # WOM gives at most 50 changes per page; a page with fewer is the last one
            changes = []
            cutoff = datetime.now(timezone.utc) - LOOKBACK
            for page in range(pages):
                batch = await self.wom.name_changes(self.config.wom_group_id, offset=page * 50)
                changes += batch
                # the next (older) page is only asked while this one still reaches into the last week
                if len(batch) < 50 or not reaches_back_to(batch, cutoff):
                    break
            members = await self.sheet.members()
            for row, new_name in wom_changes_to_apply(changes, members):
                other = owner_of(members, new_name, row.get("discord_id", ""))
                if other:  # don't overwrite: Staff decide (told once per bot start, not every hour)
                    key = f"{row.get('discord_id')}:{normalize(new_name)}"
                    if key not in self._warned:
                        self._warned.add(key)
                        await self.notify(discord.Embed(
                            title="Name change not applied", colour=discord.Colour.orange(),
                            description=f"Wise Old Man: **{row.get('rsn')}** → **{new_name.lower()}**, but that "
                                        f"name belongs to <@{other.get('discord_id')}> in the sheet. Please check."))
                    continue
                await self.apply(row, new_name, "Wise Old Man")
                applied += 1
            # alt accounts that changed name: only the alts column follows (nothing else happens)
            await self._rename_alts(alt_changes_to_apply(changes, await self.sheet.members()))
        except WomError as e:
            log.warning("WOM name change check failed: %s", e)
        except Exception:
            log.exception("WOM name change check failed")
        if self.after_wom_check:
            await self.after_wom_check()
        return applied

    async def _rename_alts(self, renames: list[tuple[dict, str, str]]) -> list[str]:
        """Write renamed alts into their member's alts column (one write per member); lines for the weekly check.
        Only the alts column changes: no alias, no notice, no nickname."""
        by_member: dict[str, tuple[dict, dict[str, str]]] = {}
        for row, old, new in renames:
            by_member.setdefault(row.get("discord_id", ""), (row, {}))[1][old] = new
        lines = []
        for discord_id, (row, names) in by_member.items():
            if not discord_id.isdigit():
                log.info("Alt rename for %s not saved: the member has no Discord ID", row.get("rsn"))
                continue
            await self.sheet.save_member(int(discord_id), {"alts": renamed_alts(row, names)})
            for old, new in names.items():
                log.info("Alt account of %s renamed on WOM: %s -> %s", row.get("rsn"), old, new)
                lines.append(f"{row.get('rsn')}: alt {old} → {new.lower()}")
        return lines

    async def check_alts_outside_group(self, pause: float = 0.0) -> str:
        """Weekly: alts that aren't in the WOM group don't show up in the group's name changes,
        so their own WOM name history is checked one by one. An alt WOM doesn't know can't be followed."""
        group = await self.wom.group(self.config.wom_group_id)
        in_group = {normalize(m.display_name) for m in group.members}
        members = await self.sheet.members()
        outside = [(row, alt) for row in members if row.get("status") in ("active", "trial", "on break", "inactive")
                   for alt in alts_of(row) if normalize(alt) not in in_group]
        renames, unknown = [], 0
        for row, alt in outside:
            changes = await self.wom.player_name_changes(alt)
            if changes is None:
                unknown += 1
            else:
                new = final_name(alt, changes)
                if not same_name(new, alt) and not alt_owner(members, new):
                    renames.append((row, alt, new))
            await asyncio.sleep(pause)  # the WOM client keeps to WOM's requests per minute itself
        lines = await self._rename_alts(renames)
        text = "\n".join(lines) if lines else "No alt renamed."
        return (f"{text}\n{len(outside)} alt(s) outside the WOM group checked; "
                f"{unknown} unknown to WOM.")
