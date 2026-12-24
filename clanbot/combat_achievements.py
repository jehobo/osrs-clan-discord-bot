"""The list of all combat achievements (name, tier, type) from the OSRS Wiki, used to check combat achievement
submissions: kill-count CAs don't give points and are denied automatically, and Staff get
a note when the tier on the form doesn't match the Wiki or the name isn't found."""
import difflib
import re
import time
from dataclasses import dataclass

import aiohttp
from . import naming

API_URL = "https://oldschool.runescape.wiki/api.php"
# the Wiki's structured data ("bucket") for combat achievements: one row per task
QUERY = "bucket('combat_achievement').select('name','tier','type','monster').limit(5000).run()"
LIST_SECONDS = 24 * 3600  # new CAs are rare: download the list at most once a day
KILL_COUNT = "Kill Count"
TIERS = {"Elite": "elite", "Master": "master", "Grandmaster": "gm"}  # Wiki tier -> tier used for points


class CaListUnavailable(Exception):
    """The Wiki didn't answer or gave an empty list; Staff get a note to check the CA themselves."""
    pass


@dataclass
class CombatAchievement:
    """One combat achievement as listed on the Wiki."""
    name: str
    tier: str      # as on the Wiki: Easy ... Grandmaster
    type: str      # Kill Count, Mechanical, Restriction, Perfection, Speed, Stamina
    monster: str


class CombatAchievements:
    """The Wiki's CA list, kept in memory and downloaded again once a day."""

    def __init__(self, user_agent: str):
        # the Wiki asks for a descriptive User-Agent
        self._headers = {"User-Agent": f"{user_agent} ({naming.CLAN_NAME} clan Discord bot, combat achievement check)"}
        self._by_name: dict[str, CombatAchievement] = {}  # key(name) -> the CA
        self._loaded_at = 0.0

    async def _download(self) -> dict[str, CombatAchievement]:
        """All CAs from the Wiki, by their key() so the lookup ignores capitals and punctuation."""
        try:
            async with aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(total=20)) as s:
                async with s.get(API_URL, params={"action": "bucket", "query": QUERY, "format": "json"}) as resp:
                    if resp.status != 200:
                        raise CaListUnavailable(f"HTTP {resp.status}")
                    rows = (await resp.json()).get("bucket", [])
        except (aiohttp.ClientError, TimeoutError) as e:
            raise CaListUnavailable(str(e)) from e
        if not rows:
            raise CaListUnavailable("empty list")
        return {key(r["name"]): CombatAchievement(r["name"], r.get("tier", ""), r.get("type", ""),
                                                        r.get("monster", "")) for r in rows if r.get("name")}

    async def lookup(self, title: str) -> tuple[CombatAchievement, bool] | None:
        """(the CA, exact name match?) for the title on the form, or None if nothing is close.
        Called for every combat achievement submission."""
        if time.monotonic() - self._loaded_at > LIST_SECONDS or not self._by_name:
            self._by_name = await self._download()
            self._loaded_at = time.monotonic()
        return match_ca(title, self._by_name)


def match_ca(title: str, by_name: dict[str, CombatAchievement]) -> tuple[CombatAchievement, bool] | None:
    """Exact name (ignoring capitals, spaces and punctuation), else a close spelling (not exact)."""
    wanted = key(title)
    if wanted in by_name:
        return by_name[wanted], True
    close = difflib.get_close_matches(wanted, list(by_name), n=1, cutoff=0.85)
    return (by_name[close[0]], False) if close else None


def key(name: str) -> str:
    """'Corrupted Gauntlet Speed-Chaser' and 'corrupted gauntlet speed chaser' give the same key."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())
