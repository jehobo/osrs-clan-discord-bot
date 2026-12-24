import asyncio

from clanbot import nightly, wom


def test_retry_after_header():
    assert wom.retry_after("27") == 28 and wom.retry_after(None) == 30 and wom.retry_after("x") == 30
    assert wom.retry_after("9999") == wom.MAX_RETRY_WAIT + 1


def test_request_budget_waits_when_the_minute_is_full(monkeypatch):
    clock, slept = [0.0], []

    async def fake_sleep(seconds):
        slept.append(seconds)
        clock[0] += seconds
    monkeypatch.setattr(wom.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(wom.asyncio, "sleep", fake_sleep)

    async def run():
        budget = wom.RequestBudget(2)
        for _ in range(3):
            await budget.wait()
    asyncio.run(run())
    assert len(slept) == 1 and 59 < slept[0] <= 60.2  # the third request waited for the first to leave the minute


def test_nightly_step_retries_on_the_rate_limit(monkeypatch):
    monkeypatch.setattr(nightly, "RATE_LIMIT_PAUSE", 0)
    calls = []

    async def step():
        calls.append(1)
        if len(calls) < 2:
            raise wom.WomError("WOM rate limit reached, retry in 27s")
        return "done"

    async def failing():
        raise RuntimeError("sheet down")
    n = nightly.Nightly.__new__(nightly.Nightly)
    assert asyncio.run(n._step("x", step)) == "done" and len(calls) == 2
    assert asyncio.run(n._step("y", failing)) == "⚠️ failed: sheet down"


def test_group_is_read_once_per_few_minutes(monkeypatch):
    calls = []

    async def fake_get(self, path, group_id):
        calls.append(path)
        return {"id": 7, "name": "Clan", "memberships": []}
    monkeypatch.setattr(wom.Wom, "_get", fake_get)
    client = wom.Wom("", "test")

    async def run():
        await client.group(7)
        await client.group(7)              # from the cache
        await client.group(7, fresh=True)  # Staff tests always ask WOM
    asyncio.run(run())
    assert calls == ["/groups/7", "/groups/7"]


def test_name_change_pages_stop_at_old_changes():
    from datetime import datetime, timezone
    from clanbot import name_changes as nc
    cutoff = datetime(2026, 11, 2, tzinfo=timezone.utc)
    new = wom.NameChange(1, "a", "b", "approved", "2026-11-08T10:00:00.000Z")
    old = wom.NameChange(1, "c", "d", "approved", "2026-10-01T10:00:00.000Z")
    assert nc.reaches_back_to([new, old], cutoff) and not nc.reaches_back_to([old], cutoff)


def test_slow_name_changes_wait_longer_and_try_once_more(monkeypatch):
    """WOM sometimes needs ~20 s for the group's name changes; a timeout is tried once more and
    then becomes a WomError (logged as a warning by the hourly check, not as an error)."""
    tries = []

    async def slow_then_fine(self, path, group_id, timeout, attempt):
        tries.append(timeout.total)
        if len(tries) == 1:
            raise asyncio.TimeoutError
        return [{"playerId": 1, "oldName": "a", "newName": "b"}]
    monkeypatch.setattr(wom.Wom, "_get_once", slow_then_fine)
    client = wom.Wom("", "test")
    changes = asyncio.run(client.name_changes(7))
    assert [c.new_name for c in changes] == ["b"] and tries == [wom.NAME_CHANGES_SECONDS] * 2

    async def always_slow(self, path, group_id, timeout, attempt):
        tries.append(timeout.total)
        raise asyncio.TimeoutError
    monkeypatch.setattr(wom.Wom, "_get_once", always_slow)
    tries.clear()
    try:
        asyncio.run(client.name_changes(7))
        raise AssertionError("expected a WomError")
    except wom.WomError as e:
        assert "didn't answer within 60s" in str(e) and len(tries) == 2


def test_group_competitions_tries_again_when_wom_is_slow(monkeypatch):
    tries = []

    async def slow_then_fine(self, path, group_id, timeout, attempt):
        tries.append(path)
        if len(tries) == 1:
            raise asyncio.TimeoutError
        return [{"id": 5}]
    monkeypatch.setattr(wom.Wom, "_get_once", slow_then_fine)
    assert asyncio.run(wom.Wom("", "test").group_competitions(7)) == [{"id": 5}] and len(tries) == 2


def test_competition_gains_of_one_boss_only():
    import pytest

    from clanbot.wom import Wom, WomError
    wom = Wom("", "test")

    async def get(path, group_id):
        return {"metrics": [{"metric": "nex"}, {"metric": "zulrah"}], "participations": [
            {"player": {"displayName": "Bob"}, "deltas": [{"metric": m, "values": {"gained": n}}
                                                          for m, n in (("total", 30), ("nex", 10), ("zulrah", 20))]}]}
    wom._get = get
    assert asyncio.run(wom.competition_gains(1)) == [("Bob", 30)]
    assert asyncio.run(wom.competition_gains(1, ["zulrah"])) == [("Bob", 20)]
    with pytest.raises(WomError):
        asyncio.run(wom.competition_gains(1, ["vorkath"]))
