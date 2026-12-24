from types import SimpleNamespace

from clanbot.sheets import Sheet

HEADERS = ["discord_id", "rsn", "aliases", "status"]


class FakeWorksheet:
    def __init__(self, rows):
        self.rows = rows
        self.updated, self.appended = [], []

    def get_all_values(self):
        return self.rows

    def update_cells(self, cells, value_input_option):
        self.updated += [(c.row, c.col, c.value) for c in cells]

    def append_row(self, row, value_input_option, table_range):
        self.appended.append(row)


def sheet_with(ws: FakeWorksheet) -> Sheet:
    sheet = Sheet.__new__(Sheet)  # no Google connection
    sheet._open = lambda: SimpleNamespace(worksheet=lambda name: ws)
    sheet._ensure_totals_row = lambda discord_id: None
    return sheet


def test_names_are_saved_in_lower_case():
    ws = FakeWorksheet([HEADERS, ["111", "old name", "", "active"]])
    sheet_with(ws)._save_member("111", {"rsn": "New Name", "aliases": "Old Name", "status": "active"})
    assert ws.updated == [(2, 2, "new name"), (2, 3, "old name"), (2, 4, "active")]


def test_new_member_row_in_lower_case():
    ws = FakeWorksheet([HEADERS])
    sheet_with(ws)._save_member("222", {"rsn": "Zezima", "status": "trial"})
    assert ws.appended == [["222", "zezima", "", "trial"]]


def test_iso_dates():
    from clanbot.sheets import is_iso_date
    assert is_iso_date("2026-10-31") and is_iso_date("2026-10-31 18:03")
    assert not any(is_iso_date(t) for t in ("31/10/2026", "2026-13-01", "2026-10-31 18:03:22", "31-10-2026", "x"))
