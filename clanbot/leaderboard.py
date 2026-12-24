"""Boss of the Week leaderboard: the tab BoTW Leaderboard in the clan sheet, with one row per
member and one column per week. Whoever has the most BoTW points in a finished week wins it: 1 win on the
leaderboard (equal scores both win). Members are ranked by wins, then by their BoTW points. The top three overall,
and the top three of every week, are highlighted gold, silver and bronze. The bot rewrites it after each week's
BoTW points are handed out, and on /clan-staff botw leaderboard.
The leaderboard is also where past weeks are kept: BoTW Entries of a week are deleted 4 weeks after it
ended, so when the bot rewrites the tab it takes the weeks that are no longer in BoTW Entries from the tab itself.
A hidden discord_id column keeps each row linked to its member, also after a name change.
Staff can restart it (/clan-staff botw leaderboard-reset): the old tab is kept as a copy and from then
on only the running week and later weeks count (the reset is recorded in the Weekly Log, step leaderboard_reset)."""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import gspread

from . import weekly_logic as wl
from .sheets import Sheet

log = logging.getLogger("clanbot.leaderboard")

TAB = "BoTW Leaderboard"
RESET_STEP = "leaderboard_reset"  # Weekly Log: the week the leaderboard was restarted from
FIXED = ["Rank", "Member", "BoTW wins", "BoTW points"]  # the columns before the week columns
ID_COLUMN = "discord_id"                                 # column A, hidden: links a row to its member
FIRST_WEEK = 1 + len(FIXED)                              # column index of the newest week
MEDALS = [{"red": 1.0, "green": 0.84, "blue": 0.0},     # gold
          {"red": 0.78, "green": 0.78, "blue": 0.78},   # silver
          {"red": 0.85, "green": 0.6, "blue": 0.35}]    # bronze


@dataclass
class Row:
    discord_id: str
    name: str
    total: int = 0
    wins: int = 0
    weeks: dict[date, int] = field(default_factory=dict)
    rank: int = 0


def kept_scores(values: list[list]) -> tuple[dict[date, dict[str, int]], dict[str, str]]:
    """What the leaderboard tab already holds (its values as read from the sheet): BoTW points per week per member
    (discord id) and the names. Rows without a discord id (written before it was added) are left out."""
    if not values or ID_COLUMN not in values[0]:
        return {}, {}
    header, scores, names = values[0], {}, {}
    id_at, name_at = header.index(ID_COLUMN), header.index("Member")
    weeks = {i: d for i, h in enumerate(header) if h not in FIXED and h != ID_COLUMN
             and (d := wl.parse_date(str(h)[:10]))}
    for row in values[1:]:
        row = list(row) + [""] * (len(header) - len(row))
        member = str(row[id_at]).strip()
        if not member:
            continue
        names[member] = str(row[name_at])
        for i, week in weeks.items():
            if (points := wl._number(row[i])):
                scores.setdefault(week, {})[member] = int(points)
    return scores, names


def build(entries: list[dict], members: list[dict], botw: dict[date, wl.BotwWeek],
          now: datetime | None = None, kept: tuple[dict[date, dict[str, int]], dict[str, str]] = ({}, {}),
          since: date | None = None) -> tuple[list[date], list[Row]]:
    """The leaderboard from the BoTW Entries rows, plus the weeks only the tab still holds (kept_scores): the
    weeks (newest first) and the members sorted by wins, then BoTW points. A week that hasn't ended yet shows its
    points but has no winner yet. Equal wins and points share a rank (1, 1, 3). `since`: after a reset, only
    that week and later ones count."""
    now = now or datetime.now(timezone.utc)
    kept_weeks, kept_names = kept
    names = {r.get("discord_id"): r.get("rsn") for r in members if r.get("rsn")}
    entry_weeks = {d for e in entries if (d := wl.parse_date(e.get("week_start", "")))}
    weeks = sorted((w for w in entry_weeks | set(kept_weeks) if not since or w >= since), reverse=True)
    rows: dict[str, Row] = {}
    for week in weeks:
        scores = wl.tally(entries, week) if week in entry_weeks else kept_weeks[week]
        for member, score in scores.items():
            fallback = next((e.get("rsn") for e in entries if str(e.get("discord_id")) == member and e.get("rsn")),
                            kept_names.get(member, member))
            row = rows.setdefault(member, Row(discord_id=member, name=names.get(member) or fallback))
            row.weeks[week] = score
            row.total += score
        best = max(scores.values(), default=0)
        if wl.end_of(week) <= now and best:
            for member, score in scores.items():
                if score == best:
                    rows[member].wins += 1
    ordered = sorted(rows.values(), key=lambda r: (-r.wins, -r.total, r.name.lower()))
    for i, row in enumerate(ordered):
        same = i and (ordered[i - 1].wins, ordered[i - 1].total) == (row.wins, row.total)
        row.rank = ordered[i - 1].rank if same else i + 1
    return weeks, ordered


def reset_week(log_rows: list[dict]) -> date | None:
    """The week of the latest leaderboard reset in the Weekly Log, or None when it was never reset."""
    weeks = [d for r in log_rows if r.get("step") == RESET_STEP and (d := wl.parse_date(r.get("week_start", "")))]
    return weeks[-1] if weeks else None


def week_winners(entries: list[dict], week: date) -> list[str]:
    """The member(s) with the most BoTW points that week (discord ids; more than one on equal scores)."""
    scores = wl.tally(entries, week)
    best = max(scores.values(), default=0)
    return [m for m, s in scores.items() if best and s == best]


def top_three(entries: list[dict], week: date) -> list[tuple[int, str, int]]:
    """(place, discord id, BoTW points) of the week's best three places; equal scores share a place."""
    ordered = sorted(wl.tally(entries, week).items(), key=lambda s: -s[1])
    top = []
    for i, (member, score) in enumerate(ordered):
        place = top[-1][0] if top and top[-1][2] == score else i + 1
        if place > 3:
            break
        top.append((place, member, score))
    return top


def week_ranks(rows: list[Row], week: date) -> dict[int, int]:
    """Row index → place in that week (1, 2, 3, ties share), for the members with points that week."""
    scores = sorted({r.weeks[week] for r in rows if r.weeks.get(week)}, reverse=True)
    places, place = {}, 1
    for score in scores:
        holders = [i for i, r in enumerate(rows) if r.weeks.get(week) == score]
        for i in holders:
            places[i] = place
        place += len(holders)
    return places


def table(weeks: list[date], rows: list[Row], botw: dict[date, wl.BotwWeek]) -> list[list]:
    """The values to write: header and one line per member."""
    header = FIXED + [f"{w.isoformat()} {', '.join(botw[w].bosses) if w in botw else ''}".strip() for w in weeks]
    return [[ID_COLUMN] + header] + [[r.discord_id, r.rank, r.name, r.wins, r.total]
                                     + [r.weeks.get(w, "") for w in weeks] for r in rows]


class Leaderboard:
    """Writes the leaderboard tab in the clan sheet (created when it's missing)."""

    def __init__(self, sheet: Sheet, spreadsheet_id: str):
        self.sheet, self.spreadsheet_id = sheet, spreadsheet_id
        self._lock = asyncio.Lock()  # one rewrite at a time (weekly payout, clean-up, Staff commands)

    async def update(self) -> str:
        """Rewrite the leaderboard from BoTW Entries and the weeks the tab already keeps; returns a short result
        line (link and number of members)."""
        async with self._lock:
            return await self._update()

    async def _update(self) -> str:
        botw = wl.parse_weeks(await self.sheet.botw_weeks())
        kept = kept_scores(await asyncio.to_thread(self._read))
        weeks, rows = build(await self.sheet.botw_entries(), await self.sheet.members_cached(), botw, kept=kept,
                            since=reset_week(await self.sheet.weekly_log()))
        await asyncio.to_thread(self._write, weeks, rows, botw)
        return (f"tab {TAB} in the [clan sheet](https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}): "
                f"{len(rows)} member(s), {len(weeks)} week(s)")

    async def reset(self, staff_id: int) -> str:
        """Restart the leaderboard: keep the current tab as a copy, then count from the running week on.
        Returns the name of the copy."""
        week = wl.week_of(datetime.now(timezone.utc))
        async with self._lock:
            copy = await asyncio.to_thread(self._keep_copy)
            await self.sheet.add_weekly_log(week.isoformat(), RESET_STEP, f"by {staff_id}; old tab kept as '{copy}'")
            await self._update()
        return copy

    def _keep_copy(self) -> str:
        """Duplicate the current tab as "BoTW Leaderboard (until YYYY-MM-DD)" (with a number if that exists)."""
        book = self.sheet._client.open_by_key(self.spreadsheet_id)
        try:
            ws = book.worksheet(TAB)
        except gspread.WorksheetNotFound:
            return "(no tab yet)"
        existing = {w.title for w in book.worksheets()}
        name = base = f"{TAB} (until {datetime.now(timezone.utc):%Y-%m-%d})"
        n = 2
        while name in existing:
            name, n = f"{base} {n}", n + 1
        book.duplicate_sheet(ws.id, insert_sheet_index=len(existing), new_sheet_name=name)
        return name

    def _read(self) -> list[list]:
        """The tab as it is now (empty when it doesn't exist yet)."""
        try:
            ws = self.sheet._client.open_by_key(self.spreadsheet_id).worksheet(TAB)
        except gspread.WorksheetNotFound:
            return []
        return ws.get_all_values(value_render_option="UNFORMATTED_VALUE")

    def _write(self, weeks: list[date], rows: list[Row], botw: dict[date, wl.BotwWeek]):
        book = self.sheet._client.open_by_key(self.spreadsheet_id)
        values = table(weeks, rows, botw)
        width, height = len(values[0]), len(values)
        try:
            ws = book.worksheet(TAB)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(title=TAB, rows=max(height, 50), cols=max(width, 10))
        if ws.row_count < height or ws.col_count < width:
            ws.resize(rows=max(ws.row_count, height), cols=max(ws.col_count, width))
        # the new values first, then only what's left of the old table: a failed write never leaves the tab empty
        # (after 4 weeks the tab is the only place a week's scores are kept)
        ws.update(values=values, range_name="A1", value_input_option="RAW")
        last = gspread.utils.rowcol_to_a1(ws.row_count, ws.col_count)
        leftovers = []
        if ws.row_count > height:
            leftovers.append(f"A{height + 1}:{last}")
        if ws.col_count > width:
            leftovers.append(f"{gspread.utils.rowcol_to_a1(1, width + 1)}:{last}")
        if leftovers:
            ws.batch_clear(leftovers)
        grid = {"sheetId": ws.id}
        requests = [
            # clear the old colours, then: bold header, header and names frozen
            {"repeatCell": {"range": grid, "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}},
            {"repeatCell": {"range": {**grid, "startRowIndex": 0, "endRowIndex": 1},
                            "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                            "fields": "userEnteredFormat.textFormat.bold"}},
            {"updateSheetProperties": {
                "properties": {"sheetId": ws.id, "gridProperties": {"frozenRowCount": 1, "frozenColumnCount": 3}},
                "fields": "gridProperties(frozenRowCount,frozenColumnCount)"}},
            # the discord_id column (A) is only for the bot: show every column, then hide that one
            {"updateDimensionProperties": {
                "range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": 0, "endIndex": ws.col_count},
                "properties": {"hiddenByUser": False}, "fields": "hiddenByUser"}},
            {"updateDimensionProperties": {
                "range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": 0, "endIndex": 1},
                "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}},
        ]

        def colour(row: int, first: int, last: int, place: int):
            requests.append({"repeatCell": {
                "range": {**grid, "startRowIndex": row, "endRowIndex": row + 1,
                          "startColumnIndex": first, "endColumnIndex": last},
                "cell": {"userEnteredFormat": {"backgroundColor": MEDALS[place - 1], "textFormat": {"bold": True}}},
                "fields": "userEnteredFormat(backgroundColor,textFormat.bold)"}})

        for i, row in enumerate(rows):  # top three overall: rank, name and total
            if row.rank <= 3:
                colour(i + 1, 1, FIRST_WEEK, row.rank)
        for column, week in enumerate(weeks, start=FIRST_WEEK):  # top three of each week
            for i, place in week_ranks(rows, week).items():
                if place <= 3:
                    colour(i + 1, column, column + 1, place)
        book.batch_update({"requests": requests})
