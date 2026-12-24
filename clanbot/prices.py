"""Grand Exchange prices from the OSRS Wiki real-time prices API (https://prices.runescape.wiki), used to
check whether a loot submission's sold price is plausible. The Wiki API is free and uses the Grand Exchange's own
trade data."""
import difflib
import time

import aiohttp
from . import naming

BASE_URL = "https://prices.runescape.wiki/api/v1/osrs"
MAPPING_SECONDS = 24 * 3600   # item names and ids rarely change
LATEST_SECONDS = 600          # prices: at most one download per 10 minutes


class PriceUnavailable(Exception):
    """The Wiki prices website didn't answer; the price check is skipped (a note for Staff)."""
    pass


class Prices:
    """Item names and GE prices, kept in memory so not every loot submission downloads them again."""

    def __init__(self, user_agent: str):
        # the Wiki asks for a descriptive User-Agent
        self._headers = {"User-Agent": f"{user_agent} ({naming.CLAN_NAME} clan Discord bot, loot price check)"}
        self._items: dict[str, int] = {}      # item name (lower case) -> item id
        self._items_at = 0.0
        self._latest: dict[str, dict] = {}    # item id -> latest buy and sell price
        self._latest_at = 0.0

    async def _get(self, path: str):
        """One request to the Wiki prices API; any problem becomes PriceUnavailable."""
        try:
            async with aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(total=20)) as s:
                async with s.get(f"{BASE_URL}/{path}") as resp:
                    if resp.status != 200:
                        raise PriceUnavailable(f"HTTP {resp.status}")
                    return await resp.json()
        except (aiohttp.ClientError, TimeoutError) as e:
            raise PriceUnavailable(str(e)) from e

    async def price(self, item: str) -> tuple[str, int] | None:
        """(item name, GE price) for the item in the submission, or None if no tradeable item matches.
        Called for every loot submission; the price is the average of the last buy and sell price."""
        # download the item list again once a day, the prices at most every 10 minutes
        if time.monotonic() - self._items_at > MAPPING_SECONDS or not self._items:
            self._items = {i["name"].lower(): i["id"] for i in await self._get("mapping")}
            self._items_at = time.monotonic()
        name = match_item(item, list(self._items))
        if name is None:
            return None
        if time.monotonic() - self._latest_at > LATEST_SECONDS or not self._latest:
            self._latest = (await self._get("latest"))["data"]
            self._latest_at = time.monotonic()
        prices = self._latest.get(str(self._items[name]))
        values = [prices[k] for k in ("high", "low") if prices and prices.get(k)]  # last buy and sell price
        if not values:
            return None
        return name, round(sum(values) / len(values))


def match_item(text: str, names: list[str]) -> str | None:
    """Exact name, a name with an extra '(...)' (e.g. 'scythe of vitur (uncharged)'), or a close spelling."""
    wanted = " ".join(text.lower().split())
    if wanted in names:
        return wanted
    variants = sorted(n for n in names if n.startswith(wanted + " ("))
    if variants:
        return variants[0]
    close = difflib.get_close_matches(wanted, names, n=1, cutoff=0.85)
    return close[0] if close else None
