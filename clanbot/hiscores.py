"""Official OSRS hiscores lookup (JSON endpoint). Used to check an applicant's levels and that the name
exists, that a new name from a name change exists, and a learner's raid kill count on a learner submission."""
from urllib.parse import quote

import aiohttp

URL = "https://secure.runescape.com/m=hiscore_oldschool/index_lite.json?player={}"


class PlayerNotFound(Exception):
    """The name isn't on the hiscores (misspelled, or the player isn't ranked anywhere)."""
    pass


class HiscoresUnavailable(Exception):
    """The hiscores website didn't answer (down, slow or an error): try again later."""
    pass


class Hiscores:
    """Looks up one player at a time on the official hiscores; nothing is cached."""

    def __init__(self, user_agent: str):
        self._headers = {"User-Agent": user_agent}

    async def _fetch(self, rsn: str) -> dict:
        """The player's full hiscores page (skills and activities); waits at most 15 seconds."""
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(headers=self._headers, timeout=timeout) as session:
                async with session.get(URL.format(quote(rsn))) as resp:
                    if resp.status == 404:
                        raise PlayerNotFound(rsn)
                    if resp.status != 200:
                        raise HiscoresUnavailable(f"HTTP {resp.status}")
                    return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            raise HiscoresUnavailable(str(e)) from e

    async def levels(self, rsn: str) -> dict[str, int]:
        """Skill name -> level, e.g. {'Overall': 2277, 'Attack': 99, ...}."""
        data = await self._fetch(rsn)
        return {s["name"]: int(s["level"]) for s in data.get("skills", [])}

    async def profile(self, rsn: str) -> tuple[dict[str, int], dict[str, int]]:
        """(levels, activities) from one lookup (rank checks: total level and kill counts)."""
        data = await self._fetch(rsn)
        return ({s["name"]: int(s["level"]) for s in data.get("skills", [])},
                {a["name"]: int(a["score"]) for a in data.get("activities", [])})

    async def activities(self, rsn: str) -> dict[str, int]:
        """Activity/boss name -> score (kill count), e.g. {'Theatre of Blood': 27}; -1 = not ranked."""
        data = await self._fetch(rsn)
        return {a["name"]: int(a["score"]) for a in data.get("activities", [])}
