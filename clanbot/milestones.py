"""Max total level. Wise Old Man knows it: a player's "time to
max" (ttm) is 0 once every skill is 99. Checked once a month (one WOM call, aligned with the
monthly message): on the 1st of the month (03:30 UTC), just before the monthly message in general chat.
The Members column `maxed` holds what the bot saw:
- "no": seen in the clan while not maxed (yet, or again after a new skill came out);
- a date (YYYY-MM-DD): maxed while in the clan, in that date's month (the last day of the month the bot checked);
- "already maxed": maxed the first time the bot saw them (they joined maxed): never congratulated.
Members who maxed in a month are congratulated in the monthly message in general chat on the 1st (ranks.py), in a
section of its own; there's no section when nobody maxed."""
import logging
from datetime import datetime, timezone

import discord

from .config import Config
from .names import normalize
from .sheets import Sheet
from .wom import Wom, WomError

log = logging.getLogger("clanbot.milestones")

IN_CLAN = {"active", "trial", "on break", "inactive"}
NOT_MAXED = "no"
ALREADY_MAXED = "already maxed"


def maxed_changes(members: list[dict[str, str]], group_members: list, today: str) -> dict[str, str]:
    """{discord_id: new value of the maxed column} for clan members whose max state changed. Alts don't count (only
    the member's own in-game name); members WOM doesn't know (or whose time to max it doesn't know) are left alone."""
    wom = {normalize(m.display_name): m for m in group_members if m.ttm is not None}
    changes = {}
    for row in members:
        player = wom.get(normalize(row.get("rsn", "")))
        if row.get("status") not in IN_CLAN or player is None or not row.get("discord_id"):
            continue
        old = row.get("maxed", "").strip()
        if player.ttm <= 0 and player.exp > 0:
            if old == NOT_MAXED:
                changes[row["discord_id"]] = today  # maxed while in the clan: congratulated in the monthly message
            elif not old:
                changes[row["discord_id"]] = ALREADY_MAXED  # maxed before the bot ever saw them in the clan
        elif old != NOT_MAXED:
            changes[row["discord_id"]] = NOT_MAXED  # not maxed (yet, or again after a new skill)
    return changes


def maxed_in(members: list[dict[str, str]], month: str) -> list[str]:
    """For the monthly message: "• <@id> name" for clan members who maxed in that month (YYYY-MM)."""
    return [f"• <@{r['discord_id']}> {r.get('rsn')}" for r in members
            if r.get("status") in IN_CLAN and str(r.get("maxed", "")).startswith(month + "-")]


class Milestones:
    """The monthly max total level check (it only writes the Members column; the monthly message congratulates)."""

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, wom: Wom):
        self.client, self.config, self.sheet, self.wom = client, config, sheet, wom

    async def check(self, now: datetime | None = None, as_of: str | None = None) -> int:
        """Update the maxed column; returns how many members maxed since the last check. as_of: the date written for
        a member who maxed (the check on the 1st passes the last day of the month before)."""
        try:
            today = as_of or (now or datetime.now(timezone.utc)).date().isoformat()
            group = await self.wom.group(self.config.wom_group_id)
            changes = maxed_changes(await self.sheet.members(), group.members, today)
            await self.sheet.set_member_values("maxed", changes)
            maxed = [i for i, value in changes.items() if value == today]
            if maxed:
                log.info("%d member(s) maxed: %s", len(maxed), ", ".join(maxed))
            return len(maxed)
        except WomError as e:
            log.warning("Max total level check failed: %s", e)
        except Exception:
            log.exception("Max total level check failed")
        return 0
