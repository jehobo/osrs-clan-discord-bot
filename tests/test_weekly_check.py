"""The weekly check (nightly.py): the whole check on Mondays, on
the 1st of the month only the monthly rank messages when that's another day."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from clanbot import nightly
from clanbot.uptime import Uptime


def make(day: datetime, last_check: str = "2026-11-30"):
    ran = []
    n = nightly.Nightly.__new__(nightly.Nightly)
    n.config = SimpleNamespace(on=lambda feature: True, staff_notify_channel_id=5)

    async def weekly_log():
        return [{"week_start": last_check, "step": nightly.CHECK_STEP}, {"week_start": "2026-12-09", "step": "start"}]
    n.sheet = SimpleNamespace(weekly_log=weekly_log)

    async def run():
        ran.append("check")

    async def monthly_only(now):
        ran.append("monthly")
    n.run, n.monthly_only = run, monthly_only

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return day
    return n, ran, Clock


def run_on(day: datetime, monkeypatch, last_check: str = "2026-11-30") -> list[str]:
    n, ran, clock = make(day, last_check)
    monkeypatch.setattr(nightly, "datetime", clock)
    asyncio.run(n.daily())
    return ran


def test_the_check_runs_on_mondays_only(monkeypatch):
    assert run_on(datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc), monkeypatch) == ["check"]  # Monday
    assert run_on(datetime(2026, 12, 8, 3, 30, tzinfo=timezone.utc), monkeypatch,
                  last_check="2026-12-07") == []                                                  # Tuesday


def test_a_missed_monday_is_caught_up_the_next_day(monkeypatch):
    """The bot was down on Monday 7 Dec at 03:30: the last check is from 30 Nov, so Tuesday runs it."""
    tuesday = datetime(2026, 12, 8, 3, 30, tzinfo=timezone.utc)
    assert run_on(tuesday, monkeypatch, last_check="2026-11-30") == ["check"]
    assert run_on(tuesday, monkeypatch, last_check="") == []  # never logged yet: wait for Monday


def test_the_monthly_rank_messages_still_go_out_on_the_1st(monkeypatch):
    assert run_on(datetime(2027, 1, 1, 3, 30, tzinfo=timezone.utc), monkeypatch,
                  last_check="2026-12-28") == ["monthly"]                                         # a Friday
    assert run_on(datetime(2027, 2, 1, 3, 30, tzinfo=timezone.utc), monkeypatch) == ["check"]    # a Monday: in it


def test_the_uptime_covers_the_week():
    assert "No connection drops in the last 7 days." in Uptime().report(timedelta(days=7))
    assert "in the last 24 hours" in Uptime().report()
