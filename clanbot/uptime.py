"""Bot uptime for the weekly check: since when the bot runs (a restart of the bot or its
server resets this) and how often and how long it lost its connection to Discord in the period asked. The time the
bot itself was not running can't be measured from inside the bot; a recent "running since" shows a restart."""
from datetime import datetime, timedelta, timezone

KEEP = timedelta(days=8)  # connection drops older than this are forgotten (the weekly check covers 7 days)


def now() -> datetime:
    return datetime.now(timezone.utc)


class Uptime:
    """Started once with the bot; Discord's disconnect / resume / ready events are passed to it."""

    def __init__(self):
        self.started = now()
        self.drops: list[tuple[datetime, datetime]] = []  # (lost, back) per connection drop
        self._lost_at: datetime | None = None

    def disconnected(self):
        """The connection to Discord was lost (discord.py reconnects by itself)."""
        if self._lost_at is None:
            self._lost_at = now()

    def connected(self):
        """The connection is back (resumed or a new session)."""
        if self._lost_at is not None:
            self.drops.append((self._lost_at, now()))
            self._lost_at = None
        self.drops = [d for d in self.drops if now() - d[1] < KEEP]

    def report(self, period: timedelta = timedelta(hours=24)) -> str:
        """One line for the check's summary: the drops in the last `period` (24 hours or a number of days)."""
        span = "24 hours" if period <= timedelta(hours=24) else f"{period.days} days"
        since = int(self.started.timestamp())
        running = now() - self.started
        days, hours = running.days, running.seconds // 3600
        text = f"Running since <t:{since}:f> ({days} d {hours} h; a restart of the bot or its server resets this)."
        recent = [(lost, back) for lost, back in self.drops if now() - back < period]
        if not recent:
            return text + f"\nNo connection drops in the last {span}."
        offline = sum(((back - lost) for lost, back in recent), timedelta())
        minutes = max(1, round(offline.total_seconds() / 60))
        return text + f"\n{len(recent)} connection drop(s) in the last {span}, about {minutes} min offline in total."
