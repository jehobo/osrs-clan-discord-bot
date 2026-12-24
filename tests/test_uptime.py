from datetime import timedelta

from clanbot import uptime
from clanbot.uptime import Uptime


def test_no_drops():
    assert "No connection drops in the last 24 hours." in Uptime().report()


def test_drops_are_counted_with_offline_time(monkeypatch):
    up = Uptime()
    start = uptime.now()
    clock = [start]
    monkeypatch.setattr(uptime, "now", lambda: clock[0])
    for lost_minutes in (5, 3):
        up.disconnected()
        up.disconnected()  # several disconnect events before one reconnect count once
        clock[0] += timedelta(minutes=lost_minutes)
        up.connected()
        clock[0] += timedelta(hours=1)
    up.connected()  # a resume without a drop changes nothing
    assert "2 connection drop(s) in the last 24 hours, about 8 min offline" in up.report()
    clock[0] += timedelta(days=2)
    assert "No connection drops" in up.report()
