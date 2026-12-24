"""The Boss of the Week leaderboard (leaderboard.py): totals, ranks with ties, the top three per week."""
from datetime import date, datetime, timezone

from clanbot import leaderboard as lb
from clanbot import weekly_logic as wl

W1, W2 = date(2026, 11, 4), date(2026, 11, 11)
ENTRIES = [{"week_start": "2026-11-04", "discord_id": "1", "rsn": "zezima", "botw_points": "100"},
           {"week_start": "2026-11-04", "discord_id": "1", "rsn": "zezima", "botw_points": "50"},
           {"week_start": "2026-11-04", "discord_id": "2", "rsn": "iron ingrid", "botw_points": "80"},
           {"week_start": "2026-11-11", "discord_id": "2", "rsn": "iron ingrid", "botw_points": "70"},
           {"week_start": "2026-11-11", "discord_id": "3", "rsn": "old name", "botw_points": "20"},
           {"week_start": "2026-11-11", "discord_id": "4", "rsn": "nex noor", "botw_points": "10"}]
MEMBERS = [{"discord_id": "1", "rsn": "zezima"}, {"discord_id": "2", "rsn": "iron ingrid"},
           {"discord_id": "3", "rsn": "new name"}]
BOTW = {W1: wl.BotwWeek(W1, ["Nex"], "pw"), W2: wl.BotwWeek(W2, ["Vorkath", "Zulrah"], "pw")}


def test_wins_rank_first_then_points():
    after = datetime(2026, 11, 20, tzinfo=timezone.utc)  # both weeks finished
    weeks, rows = lb.build(ENTRIES, MEMBERS, BOTW, after)
    assert weeks == [W2, W1]  # newest week first
    # 4 Nov: zezima 150 wins; 11 Nov: iron ingrid 70 wins → one win each, equal points: shared first place
    assert [(r.rank, r.name, r.wins, r.total) for r in rows] == [(1, "iron ingrid", 1, 150), (1, "zezima", 1, 150),
                                                                 (3, "new name", 0, 20), (4, "nex noor", 0, 10)]
    assert rows[0].weeks == {W1: 80, W2: 70}
    _, running = lb.build(ENTRIES, MEMBERS, BOTW, datetime(2026, 11, 12, tzinfo=timezone.utc))
    assert {r.name: r.wins for r in running}["iron ingrid"] == 0  # 11 Nov hasn't ended: no winner yet


def test_week_winners_and_top_three():
    assert lb.week_winners(ENTRIES, W1) == ["1"]
    tied = ENTRIES + [{"week_start": "2026-11-11", "discord_id": "4", "rsn": "nex noor", "botw_points": "60"}]
    assert lb.top_three(tied, W2) == [(1, "2", 70), (1, "4", 70), (3, "3", 20)]
    assert sorted(lb.week_winners(tied, W2)) == ["2", "4"]


def test_week_top_three_and_table():
    weeks, rows = lb.build(ENTRIES, MEMBERS, BOTW, datetime(2026, 11, 20, tzinfo=timezone.utc))
    assert lb.week_ranks(rows, W2) == {0: 1, 2: 2, 3: 3}
    assert lb.week_ranks(rows, W1) == {1: 1, 0: 2}
    values = lb.table(weeks, rows, BOTW)
    assert values[0] == ["discord_id", "Rank", "Member", "BoTW wins", "BoTW points", "2026-11-11 Vorkath, Zulrah",
                         "2026-11-04 Nex"]
    assert values[2] == ["1", 1, "zezima", 1, 150, "", 150]


def test_weeks_kept_in_the_tab_after_their_entries_are_gone():
    after = datetime(2026, 11, 20, tzinfo=timezone.utc)
    weeks, rows = lb.build(ENTRIES, MEMBERS, BOTW, after)
    tab = lb.table(weeks, rows, BOTW)
    # BoTW Entries of 4 Nov deleted: the tab still has that week
    newer = [e for e in ENTRIES if e["week_start"] != "2026-11-04"]
    weeks2, rows2 = lb.build(newer, MEMBERS, BOTW, after, kept=lb.kept_scores(tab))
    summary = [(r.name, r.wins, r.total, r.weeks) for r in rows]
    assert weeks2 == weeks and [(r.name, r.wins, r.total, r.weeks) for r in rows2] == summary
    assert lb.kept_scores([["Rank", "Member", "BoTW wins", "BoTW points", "2026-11-04 Nex"]]) == ({}, {})


def test_reset_counts_from_the_running_week():
    log = [{"week_start": "2026-10-28", "step": "leaderboard_reset"}, {"week_start": "2026-11-04", "step": "start"},
           {"week_start": "2026-11-11", "step": "leaderboard_reset"}]
    assert lb.reset_week(log) == W2 and lb.reset_week([]) is None
    weeks, rows = lb.build(ENTRIES, MEMBERS, BOTW, datetime(2026, 11, 20, tzinfo=timezone.utc), since=W2)
    assert weeks == [W2] and {r.name: (r.wins, r.total) for r in rows} == {
        "iron ingrid": (1, 70), "new name": (0, 20), "nex noor": (0, 10)}
