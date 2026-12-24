from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from clanbot.sheets import Sheet

OLD = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%d %H:%M")
NEW = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
HISTORY = [["entry_id", "date", "discord_id", "rsn", "type", "amount"],
           ["P-1", OLD, "11", "a", "PvM", 85], ["P-2", NEW, "11", "a", "PvM", 21],
           ["P-3", OLD, "22", "b", "Community", 25], ["P-4", OLD, "11", "a", "PvM", -10]]
TOTALS = [["discord_id", "rsn", "status", "pvm_merged", "community_merged"],
          ["11", "a", "active", 400, 100], ["22", "b", "active", 0, ""]]


def run(history, totals):
    sent = []
    sheets = {"Point Submissions": SimpleNamespace(id=1, get_all_values=lambda **k: history),
              "Points": SimpleNamespace(id=2, get_all_values=lambda **k: totals)}
    book = SimpleNamespace(worksheet=lambda name: sheets[name], batch_update=lambda body: sent.append(body))
    sheet = Sheet.__new__(Sheet)
    sheet._open = lambda: book
    sheet._ensure_totals_row = lambda discord_id: None
    return sheet._merge_old_entries(30), sent


def test_old_entries_are_added_to_merged_and_deleted_in_one_update():
    merged, sent = run(HISTORY, TOTALS)
    assert merged == {"11": {"PvM": 75, "Community": 0}, "22": {"PvM": 0, "Community": 25}}
    assert len(sent) == 1  # one atomic batch
    requests = sent[0]["requests"]
    updates = [(r["updateCells"]["range"]["startRowIndex"], r["updateCells"]["range"]["startColumnIndex"],
                r["updateCells"]["rows"][0]["values"][0]["userEnteredValue"]["numberValue"])
               for r in requests if "updateCells" in r]
    assert updates == [(1, 3, 475), (2, 4, 25)]  # 400 + 85 - 10; empty merged counts as 0
    deletes = [r["deleteDimension"]["range"]["startIndex"] for r in requests if "deleteDimension" in r]
    assert deletes == [4, 3, 1]  # rows 5, 4 and 2, bottom up; the recent P-2 stays


def test_nothing_to_merge():
    assert run(HISTORY[:1] + [HISTORY[2]], TOTALS) == ({}, [])


def test_hand_typed_date_numbers_are_read_as_dates():
    # Google gives a date typed into a cell as a day number; 40 days ago must still be merged
    day_number = (datetime.now() - timedelta(days=40) - datetime(1899, 12, 30)).days
    merged, _ = run([HISTORY[0], ["P-1", day_number, "11", "a", "PvM", 50]], TOTALS)
    assert merged == {"11": {"PvM": 50, "Community": 0}}


def test_dates_in_another_form_are_not_merged():
    merged, sent = run([HISTORY[0], ["P-1", "01/10/2020", "11", "a", "PvM", 50]], TOTALS)
    assert (merged, sent) == ({}, [])
