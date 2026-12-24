"""The Summary tab (summary.py): rank blocks, who is listed, the order and the values written."""
from clanbot import summary as sm

RANKS = [{"order": 1, "rank": "Recruit", "pvm_min": 0, "community_min": 0},
         {"order": 2, "rank": "Corporal", "pvm_min": 100, "community_min": 50},
         {"order": 9, "rank": "Admiral", "pvm_min": 6000, "community_min": 2500}]
MEMBERS = [
    {"discord_id": "1", "rsn": "felt tip", "rank": "Leader", "status": "active", "join_date": "2021-05-29",
     "alts": "tip alt; felt iron"},
    {"discord_id": "2", "rsn": "itber", "rank": "Staff", "status": "active", "join_date": "2019-09-28"},
    {"discord_id": "3", "rsn": "hugh man", "rank": "admiral", "status": "active", "join_date": "2020-02-09"},
    {"discord_id": "4", "rsn": "corp a", "rank": "Corporal", "status": "on break", "join_date": "2025-01-01"},
    {"discord_id": "5", "rsn": "corp b", "rank": "Corporal", "status": "active", "join_date": "2025-02-01"},
    {"discord_id": "6", "rsn": "new guy", "rank": "", "status": "active", "join_date": "2026-11-01"},
    {"discord_id": "7", "rsn": "trial tim", "rank": "Minion", "status": "trial", "join_date": "2026-11-02"},
    {"discord_id": "8", "rsn": "gone", "rank": "Corporal", "status": "left", "join_date": "2020-01-01"},
    {"discord_id": "9", "rsn": "quiet", "rank": "Corporal", "status": "inactive", "join_date": "2020-01-01"},
    {"discord_id": "10", "rsn": "old", "rank": "Corporal", "status": "archived", "join_date": "2020-01-01"},
    {"discord_id": "11", "rsn": "booted", "rank": "Corporal", "status": "kicked", "join_date": "2020-01-01"},
    {"discord_id": "12", "rsn": "bad", "rank": "Corporal", "status": "banned", "join_date": "2020-01-01"}]
TOTALS = [{"discord_id": "1", "pvm_total": "3616", "community_total": "1200"},
          {"discord_id": "3", "pvm_total": "7831", "community_total": "2600"},
          {"discord_id": "4", "pvm_total": "150", "community_total": "80"},
          {"discord_id": "5", "pvm_total": "320.5", "community_total": "40"}]


def test_rank_blocks_in_order_with_only_members_still_in_the_clan():
    blocks = sm.build(MEMBERS, TOTALS, RANKS)
    assert [(b.rank, b.pvm_min, [m[0] for m in b.members]) for b in blocks] == [
        ("Leader", "–", ["felt tip"]),             # not in the Ranks tab: above Staff
        ("Staff", "–", ["itber"]),
        ("Admiral", "6000", ["hugh man"]),         # the Ranks tab, highest first ("admiral" matched)
        ("Corporal", "100", ["corp b", "corp a"]),  # most PvM points first; on break listed
        ("Recruit", "0", ["new guy"]),             # no rank = the lowest rank
        ("Minion", "–", ["trial tim"])]            # trial members last
    # inactive, left, archived, kicked and banned members are not listed


def test_the_values_written():
    rows = sm.table(sm.build(MEMBERS, TOTALS, RANKS)[:1])
    assert rows == [["Leader", "Total Members: 1", "–", ""],
                    ["Username", "PvM points", "Community points", "Alt accounts"],
                    ["felt tip", 3616, 1200, "tip alt, felt iron"], ["", "", "", ""], ["", "", "", ""],
                    ["", "", "", ""]]
    corporal = sm.table([b for b in sm.build(MEMBERS, TOTALS, RANKS) if b.rank == "Corporal"])
    assert corporal[0] == ["Corporal", "Total Members: 2", "min. 100 PvM / 50 Community", ""]
    assert corporal[2] == ["corp b", 320.5, 40, ""]


def test_a_hand_rank_below_the_ranks_tab_comes_after_it(monkeypatch):
    monkeypatch.setattr(sm, "BOTTOM_RANKS", ["Inactive"])
    members = MEMBERS + [{"discord_id": "13", "rsn": "quiet one", "rank": "inactive", "status": "active"}]
    ranks = [b.rank for b in sm.build(members, TOTALS, RANKS)]
    assert ranks == ["Leader", "Staff", "Admiral", "Corporal", "Recruit", "Inactive", "Minion"]


def test_empty_ranks_of_the_ranks_tab_are_shown():
    blocks = sm.build([], [], RANKS)
    assert [(b.rank, len(b.members)) for b in blocks] == [("Staff", 0), ("Admiral", 0), ("Corporal", 0),
                                                          ("Recruit", 0)]
