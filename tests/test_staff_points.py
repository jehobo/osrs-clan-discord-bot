import pytest

from clanbot.point_logic import staff_entry

MEMBER = {"discord_id": "123", "rsn": "zezima"}


def test_added_points_are_a_positive_row():
    row = staff_entry(MEMBER, "PvM", 25, True, " Helped at the clan event ", 9, "2026-11-01 12:00")
    assert row == {"date": "2026-11-01 12:00", "discord_id": "123", "rsn": "zezima", "type": "PvM", "amount": 25,
                   "category": "bonus", "reason": "Helped at the clan event", "source": "Staff command",
                   "staff_id": "9"}


def test_removed_points_are_negative():
    row = staff_entry(MEMBER, "Community", 10, False, "Double submission", 9, "2026-11-01 12:00")
    assert row["amount"] == -10 and row["category"] == "removal"


def test_wrong_input_is_refused():
    with pytest.raises(ValueError):
        staff_entry(MEMBER, "Skilling", 5, True, "x", 9, "d")
    with pytest.raises(ValueError):
        staff_entry(MEMBER, "PvM", 0, True, "x", 9, "d")
