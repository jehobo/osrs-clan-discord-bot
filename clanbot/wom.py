"""Wise Old Man API client (https://docs.wiseoldman.net/api). The bot reads the clan's WOM group (members, for
the weekly check and /clan-staff test), its name changes (hourly and weekly check; weekly also the name history
of alt accounts outside the group) and its activity (who left
the clan, hourly). The only things it changes on WOM are the weekly Skill and Boss of the Week competitions of the
group, and asking WOM to update its players (both need the group's verification code, WOM_VERIFICATION_CODE). The group
is synced with the in-game clan register, so its members are only read, never changed."""
import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote

import aiohttp

BASE_URL = "https://api.wiseoldman.net/v2"
log = logging.getLogger("clanbot.wom")
# WOM's limits per minute: 20 requests without an API key, 100 with one; the bot stays a little below them
PER_MINUTE = {False: 18, True: 90}
GROUP_CACHE_SECONDS = 300       # the group (all members) is read once per 5 minutes: the weekly check asks it often
NAME_CHANGES_SECONDS = 60       # the group's name changes: WOM is sometimes slow to answer this one
RATE_LIMIT_RETRIES = 5          # a 429 answer: wait as long as WOM asks (Retry-After) and try again, this many times
MAX_RETRY_WAIT = 120            # seconds; WOM never asks longer than a minute in practice


class RequestBudget:
    """At most `per_minute` WOM requests in any 60 seconds, shared by every part of the bot (the hourly check, the
    weekly check and commands may ask WOM at the same time): a request over the budget waits for its turn."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._sent: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def wait(self):
        async with self._lock:
            while True:
                now = time.monotonic()
                while self._sent and now - self._sent[0] >= 60:
                    self._sent.popleft()
                if len(self._sent) < self.per_minute:
                    self._sent.append(now)
                    return
                await asyncio.sleep(60 - (now - self._sent[0]) + 0.1)


class _RateLimited(Exception):
    """WOM answered 429: wait this many seconds before trying again."""

    def __init__(self, seconds: float):
        super().__init__(seconds)
        self.seconds = seconds


def retry_after(header: str | None) -> float:
    """Seconds to wait from WOM's Retry-After header (a number; 30 when missing or unreadable), capped."""
    try:
        return min(MAX_RETRY_WAIT, max(1.0, float(header))) + 1
    except (TypeError, ValueError):
        return 30.0


class WomError(Exception):
    """WOM didn't give an answer (rate limit, group not found, server error); the message says which."""
    pass


@dataclass(frozen=True)
class GroupMember:
    """One player in the WOM group, with the in-game name spelled with its capitals."""
    display_name: str
    role: str
    last_changed: str = ""  # ISO time WOM last saw the player's XP change ("" = never)
    ttm: float | None = None  # WOM's time to max in hours (0 = every skill 99, the max total level)
    exp: int = 0              # total XP


@dataclass(frozen=True)
class Group:
    id: int
    name: str
    members: list[GroupMember]


@dataclass(frozen=True)
class NameChange:
    """One name change WOM saw for a player of the group."""
    player_id: int
    old_name: str
    new_name: str
    status: str       # WOM reviews name changes; only "approved" ones are used
    created_at: str   # ISO timestamp, sorts in time order


@dataclass(frozen=True)
class GroupActivity:
    """One change in the group's membership: type "joined", "left" or "changed_role"."""
    type: str
    name: str         # the player's in-game name
    created_at: str   # ISO timestamp


class Wom:
    """Connection to Wise Old Man; nothing is cached, every call asks WOM again."""

    def __init__(self, api_key: str, user_agent: str):
        self._headers = {"User-Agent": user_agent}
        if api_key:  # optional: an API key gives a higher rate limit
            self._headers["x-api-key"] = api_key
        self._budget = RequestBudget(PER_MINUTE[bool(api_key)])
        self._groups: dict[int, tuple[float, "Group"]] = {}  # group id -> (when read, the group)

    async def _get(self, path: str, group_id: int, seconds: int = 20, timeout_retries: int = 0):
        """One WOM request; turns WOM's error answers into a readable WomError. `seconds`: how long to wait for the
        answer; `timeout_retries`: how often to try again when WOM doesn't answer in time (then a WomError too)."""
        timeout = aiohttp.ClientTimeout(total=seconds)
        tries = 0
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            await self._budget.wait()
            try:
                return await self._get_once(path, group_id, timeout, attempt)
            except _RateLimited as wait:
                log.info("WOM rate limit reached: waiting %.0fs before trying %s again", wait.seconds, path)
                await asyncio.sleep(wait.seconds)
            except asyncio.TimeoutError:
                tries += 1
                if tries > timeout_retries:
                    raise WomError(f"WOM didn't answer within {seconds}s ({path.split('?')[0]})") from None
                log.info("WOM didn't answer %s within %ss: trying again", path.split("?")[0], seconds)
        raise WomError("WOM rate limit reached, try again later")

    async def _get_once(self, path: str, group_id: int, timeout: aiohttp.ClientTimeout, attempt: int):
        """One try of a WOM GET; a 429 to wait for comes back as _RateLimited."""
        async with aiohttp.ClientSession(headers=self._headers, timeout=timeout) as session:
            async with session.get(f"{BASE_URL}{path}") as resp:
                if resp.status == 429 and attempt < RATE_LIMIT_RETRIES:
                    raise _RateLimited(retry_after(resp.headers.get("Retry-After")))
                if resp.status == 429:
                    raise WomError(f"WOM rate limit reached, retry in {resp.headers.get('Retry-After', '?')}s")
                if resp.status == 404:
                    raise WomError(f"WOM group {group_id} not found")
                if resp.status != 200:
                    raise WomError(f"WOM returned HTTP {resp.status}")
                return await resp.json()

    async def _send(self, method: str, path: str, body: dict | None = None):
        """A WOM request that may change something (or needs a body); errors become a readable WomError."""
        timeout = aiohttp.ClientTimeout(total=30)
        await self._budget.wait()
        async with aiohttp.ClientSession(headers=self._headers, timeout=timeout) as session:
            async with session.request(method, f"{BASE_URL}{path}", json=body) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    message = data.get("message") if isinstance(data, dict) else ""
                    raise WomError(f"WOM returned HTTP {resp.status}: {message or 'no details'}")
                return data

    async def create_competition(self, title: str, metrics: list[str], starts: datetime, ends: datetime, group_id: int,
                                 verification_code: str) -> int:
        """A competition for the whole group (all its members take part); returns its id (POST /competitions).
        Several metrics (a week with more bosses) count together: WOM ranks by their total."""
        data = await self._send("POST", "/competitions", {
            "title": title, "metrics": metrics, "startsAt": _iso(starts), "endsAt": _iso(ends),
            "groupId": group_id, "groupVerificationCode": verification_code})
        return data["competition"]["id"]

    async def group_competitions(self, group_id: int) -> list[dict]:
        """The group's competitions (id, title, metric, startsAt, endsAt), newest first."""
        return await self._get(f"/groups/{group_id}/competitions", group_id, timeout_retries=1)

    async def competition_gains(self, competition_id: int, metrics: list[str] | None = None) -> list[tuple[str, int]]:
        """(in-game name, gained) for every participant of a competition (GET /competitions/:id); with several
        metrics WOM's first delta is their total. `metrics`: only count these (one boss of a week with several)."""
        data = await self._get(f"/competitions/{competition_id}", competition_id)
        if metrics and not {m["metric"] for m in data.get("metrics", [])} & set(metrics):
            raise WomError(f"competition {competition_id} doesn't track {', '.join(metrics)}")
        gains = []
        for p in data.get("participations", []):
            if metrics:
                gains.append((p["player"]["displayName"], sum(int(d["values"].get("gained") or 0) for d in
                                                              p.get("deltas") or [] if d["metric"] in metrics)))
                continue
            progress = (p.get("deltas") or [{}])[0].get("values") or p.get("progress") or {}
            gains.append((p["player"]["displayName"], int(progress.get("gained") or 0)))
        return gains

    async def update_all(self, competition_id: int, verification_code: str) -> str:
        """Ask WOM to update the competition's outdated players (WOM tries, it doesn't promise); WOM's answer."""
        data = await self._send("POST", f"/competitions/{competition_id}/update-all",
                                {"verificationCode": verification_code})
        return data.get("message", "") if isinstance(data, dict) else ""

    async def name_changes(self, group_id: int, limit: int = 50, offset: int = 0) -> list[NameChange]:
        """The group's latest name changes (GET /groups/:id/name-changes; at most 50 per page)."""
        # WOM sometimes takes ~20 s for this one; wait up to a minute and try once more
        data = await self._get(f"/groups/{group_id}/name-changes?limit={limit}&offset={offset}", group_id,
                               seconds=NAME_CHANGES_SECONDS, timeout_retries=1)
        return [NameChange(player_id=c["playerId"], old_name=c["oldName"], new_name=c["newName"],
                           status=c.get("status", ""), created_at=c.get("createdAt", "")) for c in data]

    async def player_name_changes(self, username: str) -> list[NameChange] | None:
        """One player's name changes (GET /players/:username/names); None when WOM doesn't know the player."""
        try:
            data = await self._get(f"/players/{quote(username)}/names", 0)
        except WomError as e:
            if "not found" in str(e):
                return None
            raise
        return [NameChange(player_id=c.get("playerId", 0), old_name=c["oldName"], new_name=c["newName"],
                           status=c.get("status", ""), created_at=c.get("createdAt", "")) for c in data]

    async def player_last_changed(self, username: str) -> str | None:
        """When WOM last saw this player's XP change (ISO time, "" = never; GET /players/:username), for an alt
        outside the group in the inactivity check; None when WOM doesn't know the player."""
        try:
            data = await self._get(f"/players/{quote(username)}", 0)
        except WomError as e:
            if "not found" in str(e):
                return None
            raise
        return data.get("lastChangedAt") or ""

    async def activity(self, group_id: int, limit: int = 50) -> list[GroupActivity]:
        """The group's latest member changes: joined, left, changed_role (GET /groups/:id/activity, newest first).
        WOM can't tell a kick from a voluntary leave: both are "left"."""
        data = await self._get(f"/groups/{group_id}/activity?limit={limit}", group_id)
        return [GroupActivity(type=a.get("type", ""), name=a["player"]["displayName"],
                              created_at=a.get("createdAt", "")) for a in data]

    async def group(self, group_id: int, fresh: bool = False) -> Group:
        """The clan's WOM group with all its members (GET /groups/:id). Read at most once per GROUP_CACHE_SECONDS
        (the weekly check's steps and the hourly check all need it); fresh=True always asks WOM (Staff tests)."""
        cached = self._groups.get(group_id)
        if cached and not fresh and time.monotonic() - cached[0] < GROUP_CACHE_SECONDS:
            return cached[1]
        data = await self._get(f"/groups/{group_id}", group_id)
        members = [
            GroupMember(display_name=m["player"]["displayName"], role=m.get("role") or "",
                        last_changed=m["player"].get("lastChangedAt") or "", ttm=m["player"].get("ttm"),
                        exp=int(m["player"].get("exp") or 0))
            for m in data.get("memberships", [])
        ]
        group = Group(id=data["id"], name=data["name"], members=members)
        self._groups[group_id] = (time.monotonic(), group)
        return group


def _iso(moment: datetime) -> str:
    """A time as WOM wants it: ISO 8601 in UTC."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
