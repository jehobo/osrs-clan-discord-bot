"""Google Sheet access via a service account. Every read and
write of the clan sheet goes through here: the Members tab (applications, name changes), the Points tab
(totals per member), Point Submissions (approved points), and the Staff-edited tabs (Requirements, Point Rules,
Learner Caps, Ranks)."""
import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import gspread

from .names import normalize
from .sheet_throttle import ThrottledHTTPClient
from .weekly_logic import parse_date

log = logging.getLogger("clanbot.sheets")

MEMBERS = "Members"
TOTALS = "Points"  # totals per member
REQUIREMENTS = "Requirements"
NAME_COLUMNS = ("rsn", "aliases", "alts")  # Members columns stored in lower case
MEMBER_COLUMNS_ADDED = ["alts", "maxed"]  # Members columns newer versions use; added after the last column at start-up
# Ranks columns for the extra requirements; added after the last column at start-up
RANK_COLUMNS_ADDED = ["total_level_min", "ca_tier", "kc", "items", "automatic", "icon"]
POINT_SUBMISSIONS = "Point Submissions"
POINT_RULES = "Point Rules"
LEARNER_CAPS = "Learner Caps"
RANKS = "Ranks"
CONFIG_CACHE_SECONDS = 600  # Point Rules, Learner Caps and Ranks change rarely
# Skill of the Week / Boss of the Week (weekly.py); missing tabs are created with these headers at start-up
SOTW_ROTATION = "SoTW Rotation"      # Staff: the fixed skill rotation with the XP threshold per skill
BOTW_WEEKS = "BoTW Weeks"            # Staff: per week the boss(es) and the password
BOTW_DROPS = "BoTW Drops"            # Staff: per boss the drops and their BoTW points
BOTW_THRESHOLDS = "BoTW Thresholds"  # Staff: BoTW score -> PvM and Community points
BOTW_ENTRIES = "BoTW Entries"        # bot: approved BoTW drops per person (the weekly score)
WEEKLY_LOG = "Weekly Log"            # bot: which weekly step was done (so nothing runs twice after a restart)
RANK_HISTORY = "Rank History"        # bot: every rank change (for the monthly congratulations)
WEEKLY_TABS = {
    SOTW_ROTATION: ["order", "skill", "xp_threshold", "notes", "icon_rank"],
    BOTW_WEEKS: ["week_start", "bosses", "password", "message", "notes"],
    BOTW_DROPS: ["boss", "item", "points", "aliases"],
    BOTW_THRESHOLDS: ["botw_points", "pvm", "community"],
    BOTW_ENTRIES: ["entry_id", "week_start", "date", "discord_id", "rsn", "boss", "item", "role", "botw_points",
                   "source", "staff_id"],
    WEEKLY_LOG: ["week_start", "step", "done_at", "info"],
    RANK_HISTORY: ["date", "discord_id", "rsn", "from_rank", "to_rank", "how", "staff_id"],
}

# date columns the weekly check looks at; they must be written as YYYY-MM-DD (or YYYY-MM-DD HH:MM)
DATE_COLUMNS = {MEMBERS: ("join_date", "status_date"), POINT_SUBMISSIONS: ("date",)}
SHEETS_EPOCH = datetime(1899, 12, 30)  # day 0 of Google's date numbers (a date typed by hand into a cell)

# languages whose locales write decimals with a point, so formula arguments use ','
DECIMAL_POINT_LANGUAGES = {"en", "ja", "zh", "ko", "th", "he", "iw", "hi", "ms", "fil", "ga", "cy", "mt", "sw"}

_HISTORY = "'Point Submissions'"  # quoted for formulas
# formulas of a new Points (totals) row (same as sheet/clan-dummy-sheet.xlsx); {r} = row number
TOTALS_ROW = [
    "'{id}",  # leading ' keeps the Discord ID as text
    '=IFERROR(INDEX(Members!$B:$B,MATCH($A{r},Members!$A:$A,0)),"")',
    '=IFERROR(INDEX(Members!$F:$F,MATCH($A{r},Members!$A:$A,0)),"")',
    "0",
    "0",
    f'=D{{r}}+SUMPRODUCT(({_HISTORY}!$C$2:$C$5000=$A{{r}})*({_HISTORY}!$E$2:$E$5000="PvM")*{_HISTORY}!$F$2:$F$5000)',
    f'=E{{r}}+SUMPRODUCT(({_HISTORY}!$C$2:$C$5000=$A{{r}})*({_HISTORY}!$E$2:$E$5000="Community")*{_HISTORY}!$F$2:$F$5000)',
    '=IFERROR(INDEX(Ranks!$B$2:$B$50,SUMPRODUCT((Ranks!$C$2:$C$50<=F{r})*(Ranks!$D$2:$D$50<=G{r})*(Ranks!$B$2:$B$50<>""))),"")',
    '=IFERROR(INDEX(Ranks!$B$2:$B$50,MATCH(H{r},Ranks!$B$2:$B$50,0)+1)&"","")',
]


def is_iso_date(text: str) -> bool:
    """True for a real date written as YYYY-MM-DD or YYYY-MM-DD HH:MM, the only forms the bot reads reliably."""
    for form in ("%Y-%m-%d", "%Y-%m-%d %H:%M"):
        try:
            datetime.strptime(text, form)
            return True
        except ValueError:
            pass
    return False


def date_text(value) -> str:
    """A date cell as text: Google turns a date typed by hand into a day number, which becomes YYYY-MM-DD HH:MM."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (SHEETS_EPOCH + timedelta(days=value)).strftime("%Y-%m-%d %H:%M")
    return str(value).strip()


class Sheet:
    """The clan sheet; one shared connection used by every part of the bot."""

    def __init__(self, service_account_file: str, sheet_id: str):
        # every request waits in line under Google's per-minute limit and is retried instead of failing
        # only the Sheets permission (not all of Google Drive), and no request waits longer than a minute
        self._client = gspread.service_account(filename=service_account_file, http_client=ThrottledHTTPClient,
                                               scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self._client.set_timeout(60)
        self._sheet_id = sheet_id
        self._book = None  # the spreadsheet, opened on first use
        self._members_cache: list[dict[str, str]] = []  # copy of the Members tab (see cached_members)
        self._cache_lock = asyncio.Lock()  # one refresh of that copy at a time
        self._points_lock = asyncio.Lock()  # entry ids are numbered from the rows already there
        self._config_cache: dict[str, tuple[float, object]] = {}  # tab -> (when read, rows) of the config tabs

    def _open(self):
        """The spreadsheet, opened once and then reused."""
        if self._book is None:
            self._book = self._client.open_by_key(self._sheet_id)
        return self._book

    def _records(self, tab: str) -> list[dict[str, str]]:
        """All rows of a tab as {column header: text}."""
        # numericise_ignore=["all"] keeps Discord IDs as text instead of rounding them
        rows = self._open().worksheet(tab).get_all_records(numericise_ignore=["all"])
        return [{k: str(v).strip() for k, v in row.items()} for row in rows]

    # gspread is blocking, so every public method runs it in a thread

    # ---------- members ----------

    async def tab_names(self) -> list[str]:
        """Names of all tabs (for /clan-staff test sheet)."""
        return await asyncio.to_thread(lambda: [ws.title for ws in self._open().worksheets()])

    async def members(self) -> list[dict[str, str]]:
        """All rows of the Members tab, read fresh from the sheet."""
        return await asyncio.to_thread(self._records, MEMBERS)

    # Name suggestions must answer Discord within 3 seconds, too fast for a sheet read, so they use a
    # copy of the Members tab. It is refreshed every 30 minutes (bot loop) and after the bot writes to it;
    # rows added to the sheet by hand show up at the next refresh.

    def cached_members(self) -> list[dict[str, str]]:
        """The copy of the Members tab as it is now (may be empty right after start-up)."""
        return self._members_cache

    async def refresh_members_cache(self):
        """Read the Members tab again into the copy; on an error the old copy is kept."""
        async with self._cache_lock:
            try:
                self._members_cache = await self.members()
                log.info("Member name list refreshed: %d rows", len(self._members_cache))
            except Exception:
                log.exception("Refreshing the member name list failed; keeping the old list")

    async def totals(self) -> list[dict[str, str]]:
        """All rows of the Points tab (point totals and rank per member)."""
        return await asyncio.to_thread(self._records, TOTALS)

    async def find_member(self, name: str) -> dict[str, str] | None:
        """Look up a member by in-game name, then old name (aliases), alt account, then Discord name. The current
        name wins over someone's old name, so a kick or ban by name never hits an older row with that alias."""
        wanted = normalize(name)
        rows = await self.members()
        for column in ("rsn", "aliases", "alts", "discord_name"):
            for row in rows:
                if any(c.strip() and normalize(c) == wanted for c in row.get(column, "").split(";")):
                    return row
        return None

    async def member_by_discord_id(self, discord_id: int) -> dict[str, str] | None:
        """The Members row of this Discord user, or None if they're not in the sheet."""
        return next((r for r in await self.members() if r.get("discord_id") == str(discord_id)), None)

    async def totals_for(self, discord_id: str) -> dict[str, str] | None:
        """The Points row of this member (for /clan points check)."""
        return next((r for r in await self.totals() if r.get("discord_id") == discord_id), None)

    async def requirements(self) -> list[tuple[str, int]]:
        """The minimum levels for applicants from the Requirements tab, e.g. [("Ranged", 90), ("Total", 1750)]."""
        rows = await asyncio.to_thread(self._records, REQUIREMENTS)
        return [(r["skill"], int(r["min_level"])) for r in rows if r.get("skill") and r.get("min_level", "").isdigit()]

    # ---------- points (section 5 and 9.2) ----------

    def _numbers(self, tab: str) -> list[dict]:
        """All rows of a tab with numbers as real numbers (for the config tabs and totals)."""
        # unformatted, so "1.000.000" / "0,5" in a sheet with another locale arrive as numbers
        return self._open().worksheet(tab).get_all_records(value_render_option="UNFORMATTED_VALUE")

    async def _cached_numbers(self, tab: str) -> list[dict]:
        """Staff-edited config tabs, read at most every CONFIG_CACHE_SECONDS (sheet read quota)."""
        stamp, rows = self._config_cache.get(tab, (0.0, None))
        if rows is None or time.monotonic() - stamp > CONFIG_CACHE_SECONDS:
            rows = await asyncio.to_thread(self._numbers, tab)
            self._config_cache[tab] = (time.monotonic(), rows)
        return rows

    async def members_cached(self) -> list[dict[str, str]]:
        """The member copy used for name suggestions (refreshed every 30 min and after bot writes)."""
        if not self._members_cache:
            await self.refresh_members_cache()
        return self._members_cache

    async def point_rules(self) -> dict[str, float]:
        """The Point Rules tab as {key: value}, e.g. {"gp_per_point": 1000000}; rows without a number are skipped."""
        rows = await self._cached_numbers(POINT_RULES)
        return {str(r["key"]).strip(): r["value"] for r in rows if str(r.get("key", "")).strip()
                and isinstance(r.get("value"), (int, float))}

    async def learner_caps(self) -> dict[str, int]:
        """The Learner Caps tab: up to which kill count a raid still gives learner points, e.g. {"tob": 50}."""
        rows = await self._cached_numbers(LEARNER_CAPS)
        return {normalize(str(r["raid"])): int(r["kc_cap"]) for r in rows
                if str(r.get("raid", "")).strip() and isinstance(r.get("kc_cap"), (int, float))}

    async def ranks(self) -> list[dict]:
        """The Ranks tab rows (requirements per rank; read at most every 10 minutes)."""
        return await self._cached_numbers(RANKS)

    async def rank_names(self) -> list[str]:
        """Rank names from low to high (Ranks tab, by its order column)."""
        rows = await self._cached_numbers(RANKS)
        rows = [r for r in rows if str(r.get("rank", "")).strip()]
        return [str(r["rank"]).strip() for r in sorted(rows, key=lambda r: float(r.get("order") or 0))]

    async def point_entries(self) -> list[dict[str, str]]:
        """All rows of Point Submissions (approved points not yet merged into the totals by the weekly check)."""
        return await asyncio.to_thread(self._records, POINT_SUBMISSIONS)

    async def add_point_entries(self, entries: list[dict]) -> list[str]:
        """Append rows to Point Submissions (entry_id is filled in here); returns the new entry ids."""
        async with self._points_lock:
            return await asyncio.to_thread(self._add_point_entries, entries)

    def _add_point_entries(self, entries: list[dict], tab: str = POINT_SUBMISSIONS, prefix: str = "P") -> list[str]:
        # next entry id = highest P-number (B- for BoTW Entries) in the tab + 1 (hence the lock)
        ws = self._open().worksheet(tab)
        values = ws.get_all_values()
        headers = values[0]
        numbers = [int(m.group(1)) for row in values[1:] if row and (m := re.match(rf"{prefix}-(\d+)", row[0]))]
        next_no = max(numbers, default=0) + 1
        rows, ids = [], []
        for i, entry in enumerate(entries):
            entry_id = f"{prefix}-{next_no + i:06d}"
            ids.append(entry_id)
            # RAW: IDs and dates stay text, amount is a number for the totals formulas
            rows.append([entry_id if h == "entry_id" else entry.get(h, "") for h in headers])
        ws.append_rows(rows, value_input_option="RAW", table_range="A1")
        return ids

    # ---------- Skill of the Week / Boss of the Week ----------

    async def ensure_member_columns(self) -> list[str]:
        """Add Members and Ranks columns a newer version uses (alts; the rank requirements) after the existing ones;
        returns the ones added."""
        return await asyncio.to_thread(self._ensure_member_columns)

    def _ensure_member_columns(self) -> list[str]:
        return self._add_columns(MEMBERS, MEMBER_COLUMNS_ADDED) + self._add_columns(RANKS, RANK_COLUMNS_ADDED)

    async def set_member_dropdowns(self, lists: dict[str, list[str]]):
        """The dropdowns of the Members tab: column -> the allowed values, e.g. every
        rank (with Minion and Staff, which aren't in the Ranks tab) and every status. Set at start-up and every week,
        so they follow the Ranks tab. Other values only show Google's warning; the bot's writes are never blocked."""
        await asyncio.to_thread(self._set_member_dropdowns, lists)

    def _set_member_dropdowns(self, lists: dict[str, list[str]]):
        self._set_dropdowns(MEMBERS, lists)

    async def set_dropdowns(self, tab: str, lists: dict[str, list[str]]):
        """Dropdowns of any tab: column -> allowed values (e.g. Point Submissions' category). Others only warn."""
        await asyncio.to_thread(self._set_dropdowns, tab, lists)

    def _set_dropdowns(self, tab: str, lists: dict[str, list[str]]):
        book = self._open()
        ws = book.worksheet(tab)
        headers = ws.row_values(1)
        requests = [{"setDataValidation": {
            "range": {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": ws.row_count,
                      "startColumnIndex": headers.index(column), "endColumnIndex": headers.index(column) + 1},
            "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": v} for v in values]},
                     "strict": False, "showCustomUi": True}}}
            for column, values in lists.items() if column in headers and values]
        if requests:
            book.batch_update({"requests": requests})

    async def set_member_values(self, column: str, values: dict[str, str]):
        """Write one column for several members at once ({discord_id: value}), in a single sheet request."""
        if values:
            await asyncio.to_thread(self._set_member_values, column, values)
            await self.refresh_members_cache()

    def _set_member_values(self, column: str, values: dict[str, str]):
        ws = self._open().worksheet(MEMBERS)
        rows = ws.get_all_values()
        headers = rows[0]
        id_col, col = headers.index("discord_id"), headers.index(column) + 1
        cells = [gspread.Cell(i, col, values[row[id_col].strip()]) for i, row in enumerate(rows[1:], start=2)
                 if len(row) > id_col and row[id_col].strip() in values]
        if cells:
            ws.update_cells(cells, value_input_option="RAW")

    def _add_columns(self, tab: str, wanted: list[str]) -> list[str]:
        ws = self._open().worksheet(tab)
        header = ws.row_values(1)
        missing = [h for h in wanted if h not in header]
        if missing:  # new columns go after the existing ones, so nothing Staff typed moves
            if ws.col_count < len(header) + len(missing):
                ws.add_cols(len(header) + len(missing) - ws.col_count)
            ws.update(values=[missing], value_input_option="RAW",
                      range_name=gspread.utils.rowcol_to_a1(1, len(header) + 1))
        return [f"{tab}: {h}" for h in missing]

    async def ensure_weekly_tabs(self) -> list[str]:
        """Create the weekly tabs that don't exist yet (with their headers) and add headers that a newer version
        uses to existing tabs (e.g. message in BoTW Weeks); returns what was created or added."""
        return await asyncio.to_thread(self._ensure_weekly_tabs)

    def _ensure_weekly_tabs(self) -> list[str]:
        book = self._open()
        existing = {ws.title for ws in book.worksheets()}
        created = []
        for tab, headers in WEEKLY_TABS.items():
            if tab not in existing:
                ws = book.add_worksheet(title=tab, rows=200, cols=len(headers))
                ws.update(values=[headers], range_name="A1", value_input_option="RAW")
                ws.freeze(rows=1)
                created.append(tab)
                continue
            ws = book.worksheet(tab)
            header = ws.row_values(1)
            missing = [h for h in headers if h not in header]
            if missing:  # new columns go after the existing ones, so nothing Staff typed moves
                if ws.col_count < len(header) + len(missing):
                    ws.add_cols(len(header) + len(missing) - ws.col_count)
                ws.update(values=[missing], value_input_option="RAW",
                          range_name=gspread.utils.rowcol_to_a1(1, len(header) + 1))
                created.append(f"{tab} ({', '.join(missing)})")
        return created

    async def sotw_rotation(self) -> list[dict]:
        """The SoTW Rotation tab (numbers as numbers)."""
        return await self._cached_numbers(SOTW_ROTATION)

    async def botw_weeks(self) -> list[dict[str, str]]:
        """The BoTW Weeks tab as text (dates as the sheet shows them; passwords exactly as typed). Not cached:
        Staff fill it in shortly before the week starts."""
        return await asyncio.to_thread(self._records, BOTW_WEEKS)

    async def set_botw_week(self, week: str, fields: dict[str, str]):
        """Write a week's row in BoTW Weeks (/clan-staff botw week and password): the row whose
        week_start is this week (YYYY-MM-DD, any date form the sheet already has) gets these columns, else a new row
        is added. Written as typed (RAW), so a password stays exactly as Staff wrote it."""
        await asyncio.to_thread(self._set_botw_week, week, fields)

    def _set_botw_week(self, week: str, fields: dict[str, str]):
        ws = self._open().worksheet(BOTW_WEEKS)
        values = ws.get_all_values()
        headers = values[0]
        start = headers.index("week_start")
        target = parse_date(week)
        row_number = next((n for n, row in enumerate(values[1:], start=2)
                           if len(row) > start and parse_date(row[start]) == target), None)
        if row_number is None:
            ws.append_row([week if h == "week_start" else str(fields.get(h, "")) for h in headers],
                          value_input_option="RAW", table_range="A1")
            return
        for column, value in fields.items():  # RAW: Google would turn a password like "1-2" into a date
            if column in headers:
                cell = gspread.utils.rowcol_to_a1(row_number, headers.index(column) + 1)
                ws.update(values=[[str(value)]], range_name=cell, value_input_option="RAW")

    async def botw_drops(self) -> list[dict]:
        return await self._cached_numbers(BOTW_DROPS)

    async def botw_thresholds(self) -> list[dict]:
        return await self._cached_numbers(BOTW_THRESHOLDS)

    async def botw_entries(self) -> list[dict[str, str]]:
        """All approved BoTW drops (one row per person), for the weekly score."""
        return await asyncio.to_thread(self._records, BOTW_ENTRIES)

    async def add_botw_entries(self, entries: list[dict]) -> list[str]:
        """Append approved BoTW drops (entry ids B-000001, …); returns the new ids."""
        async with self._points_lock:
            return await asyncio.to_thread(self._add_point_entries, entries, BOTW_ENTRIES, "B")

    async def delete_botw_entries(self, weeks: set[str]) -> int:
        """Delete the BoTW Entries rows of these weeks (week_start as YYYY-MM-DD) in one update; returns how many.
        Only after the leaderboard holds those weeks (weekly.py)."""
        async with self._points_lock:
            return await asyncio.to_thread(self._delete_botw_entries, weeks)

    def _delete_botw_entries(self, weeks: set[str]) -> int:
        ws = self._open().worksheet(BOTW_ENTRIES)
        rows = ws.get_all_values()
        at = rows[0].index("week_start")
        old = [n for n, row in enumerate(rows[1:], start=2) if date_text(row[at])[:10] in weeks]
        if old:  # bottom up, so row numbers stay valid; one request, all or nothing
            ws.spreadsheet.batch_update({"requests": [
                {"deleteDimension": {"range": {"sheetId": ws.id, "dimension": "ROWS", "startIndex": n - 1,
                                               "endIndex": n}}} for n in sorted(old, reverse=True)]})
        return len(old)

    async def set_botw_drops(self, boss: str, drops: list[tuple[str, int]]):
        """Replace the drop list of one boss in BoTW Drops (/clan-staff botw drops); other bosses stay."""
        await asyncio.to_thread(self._set_botw_drops, boss, drops)
        self._config_cache.pop(BOTW_DROPS, None)  # the next read sees the new list right away

    def _set_botw_drops(self, boss: str, drops: list[tuple[str, int]]):
        ws = self._open().worksheet(BOTW_DROPS)
        values = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
        headers, rows = values[0], values[1:]
        b = headers.index("boss")
        kept = [r for r in rows if len(r) > b and normalize(str(r[b])) != normalize(boss)]
        # an item that stays on the list keeps its aliases (the pop-up only edits names and points)
        i, a = headers.index("item"), headers.index("aliases") if "aliases" in headers else None
        aliases = {normalize(str(r[i])): r[a] for r in rows
                   if a is not None and len(r) > max(a, b) and normalize(str(r[b])) == normalize(boss)}
        new = [[boss if h == "boss" else item if h == "item" else points if h == "points"
                else aliases.get(normalize(item), "") if h == "aliases" else "" for h in headers]
               for item, points in drops]
        table = [headers] + kept + new
        ws.update(values=table, range_name="A1", value_input_option="RAW")
        if len(rows) + 1 > len(table):  # the list got shorter: empty the rows below it
            ws.batch_clear([f"A{len(table) + 1}:{gspread.utils.rowcol_to_a1(len(rows) + 1, len(headers))}"])

    async def rank_history(self) -> list[dict[str, str]]:
        return await asyncio.to_thread(self._records, RANK_HISTORY)

    async def add_rank_history(self, row: list[str]):
        """One rank change: date, discord_id, rsn, from_rank, to_rank, how (automatic/request/manual), staff_id."""
        await asyncio.to_thread(lambda: self._open().worksheet(RANK_HISTORY).append_row(
            row, value_input_option="RAW", table_range="A1"))

    async def weekly_log(self) -> list[dict[str, str]]:
        return await asyncio.to_thread(self._records, WEEKLY_LOG)

    async def add_weekly_log(self, week: str, step: str, info: str = ""):
        """Remember that a weekly step was done (or that Staff were told about a problem)."""
        row = [week, step, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), info]
        await asyncio.to_thread(lambda: self._open().worksheet(WEEKLY_LOG).append_row(
            row, value_input_option="RAW", table_range="A1"))

    async def non_iso_dates(self) -> list[tuple[str, int, str, str]]:
        """Weekly check: dates in the DATE_COLUMNS that aren't written as YYYY-MM-DD (HH:MM), as they show in the sheet.
        Returns (tab, row number, column, value) per wrong date; empty cells are fine."""
        return await asyncio.to_thread(self._non_iso_dates)

    def _non_iso_dates(self) -> list[tuple[str, int, str, str]]:
        wrong = []
        for tab, columns in DATE_COLUMNS.items():
            values = self._open().worksheet(tab).get_all_values()
            if not values:
                continue
            headers = values[0]
            for column in columns:
                if column not in headers:
                    continue
                c = headers.index(column)
                for row_no, row in enumerate(values[1:], start=2):
                    value = row[c].strip() if len(row) > c else ""
                    if value and not is_iso_date(value):
                        wrong.append((tab, row_no, column, value))
        return wrong

    async def merge_old_entries(self, days: int) -> dict[str, dict[str, float]]:
        """Weekly check: entries older than `days` are added to pvm_merged / community_merged in the Points tab
        and removed from Point Submissions, in one atomic sheet update so totals never change or double.
        Returns {discord_id: {"PvM": amount, "Community": amount}} of what was merged."""
        async with self._points_lock:
            return await asyncio.to_thread(self._merge_old_entries, days)

    def _merge_old_entries(self, days: int) -> dict[str, dict[str, float]]:
        # 1. add up the old entries per member and point type
        book = self._open()
        history = book.worksheet(POINT_SUBMISSIONS)
        rows = history.get_all_values(value_render_option="UNFORMATTED_VALUE")
        h = rows[0]
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
        merged: dict[str, dict[str, float]] = {}
        old_rows = []
        for row_no, row in enumerate(rows[1:], start=2):
            date = date_text(row[h.index("date")])
            amount = row[h.index("amount")]
            # a date in another form can't be compared: it stays until Staff fix it (the weekly check lists it)
            if not is_iso_date(date) or date >= cutoff or not isinstance(amount, (int, float)):
                continue
            discord_id, point_type = str(row[h.index("discord_id")]).strip(), str(row[h.index("type")]).strip()
            if point_type not in ("PvM", "Community"):
                continue
            merged.setdefault(discord_id, {"PvM": 0, "Community": 0})[point_type] += amount
            old_rows.append(row_no)
        if not old_rows:
            return {}
        # 2. every member involved needs a Points row to add the sums to
        for discord_id in merged:
            self._ensure_totals_row(discord_id)
        totals = book.worksheet(TOTALS)
        t_rows = totals.get_all_values(value_render_option="UNFORMATTED_VALUE")
        th = t_rows[0]
        where = {str(r[th.index("discord_id")]).strip(): i for i, r in enumerate(t_rows[1:], start=1)}
        # 3. one batch: raise pvm_merged / community_merged, then delete the old rows
        requests = []
        for discord_id, sums in merged.items():
            r = where[discord_id]
            for point_type, column in (("PvM", "pvm_merged"), ("Community", "community_merged")):
                if not sums[point_type]:
                    continue
                c = th.index(column)
                current = t_rows[r][c] if isinstance(t_rows[r][c], (int, float)) else 0
                requests.append({"updateCells": {
                    "range": {"sheetId": totals.id, "startRowIndex": r, "endRowIndex": r + 1,
                              "startColumnIndex": c, "endColumnIndex": c + 1},
                    "rows": [{"values": [{"userEnteredValue": {"numberValue": current + sums[point_type]}}]}],
                    "fields": "userEnteredValue"}})
        for row_no in sorted(old_rows, reverse=True):  # bottom up, so row numbers stay valid
            requests.append({"deleteDimension": {"range": {"sheetId": history.id, "dimension": "ROWS",
                                                           "startIndex": row_no - 1, "endIndex": row_no}}})
        book.batch_update({"requests": requests})  # all or nothing
        return merged

    async def delete_points(self, discord_id: str) -> dict[str, float]:
        """A ban (the points of a banned member are deleted): pvm_merged / community_merged become 0 and the
        member's Point Submissions rows are removed, in one atomic sheet update. Returns what was removed."""
        async with self._points_lock:
            return await asyncio.to_thread(self._delete_points, str(discord_id))

    def _delete_points(self, discord_id: str) -> dict[str, float]:
        book = self._open()
        removed = {"PvM": 0.0, "Community": 0.0}
        requests = []
        history = book.worksheet(POINT_SUBMISSIONS)
        rows = history.get_all_values(value_render_option="UNFORMATTED_VALUE")
        h = rows[0]
        mine = []
        for row_no, row in enumerate(rows[1:], start=2):
            if str(row[h.index("discord_id")]).strip() != discord_id:
                continue
            mine.append(row_no)
            amount, point_type = row[h.index("amount")], str(row[h.index("type")]).strip()
            if isinstance(amount, (int, float)) and point_type in removed:
                removed[point_type] += amount
        totals = book.worksheet(TOTALS)
        t_rows = totals.get_all_values(value_render_option="UNFORMATTED_VALUE")
        th = t_rows[0]
        r = next((i for i, row in enumerate(t_rows[1:], start=1) if str(row[th.index("discord_id")]).strip()
                  == discord_id), None)
        if r is not None:
            for point_type, column in (("PvM", "pvm_merged"), ("Community", "community_merged")):
                c = th.index(column)
                current = t_rows[r][c]
                removed[point_type] += current if isinstance(current, (int, float)) else 0
                requests.append({"updateCells": {
                    "range": {"sheetId": totals.id, "startRowIndex": r, "endRowIndex": r + 1,
                              "startColumnIndex": c, "endColumnIndex": c + 1},
                    "rows": [{"values": [{"userEnteredValue": {"numberValue": 0}}]}], "fields": "userEnteredValue"}})
        for row_no in sorted(mine, reverse=True):  # bottom up, so row numbers stay valid
            requests.append({"deleteDimension": {"range": {"sheetId": history.id, "dimension": "ROWS",
                                                           "startIndex": row_no - 1, "endIndex": row_no}}})
        if requests:
            book.batch_update({"requests": requests})  # all or nothing
        return removed

    async def save_member(self, discord_id: int, fields: dict[str, str]):
        """Update the member's row in Members (or add one) and make sure the Points tab has a row.
        Used by applications (accept, trial, name on submit) and name changes; refreshes the name copy after."""
        async with self._points_lock:  # the Points row of a new member is numbered from the rows already there
            await asyncio.to_thread(self._save_member, str(discord_id), fields)
        await self.refresh_members_cache()

    def _save_member(self, discord_id: str, fields: dict[str, str]):
        # names are stored in lower case; all lookups ignore case anyway
        fields = {k: v.lower() if k in NAME_COLUMNS else v for k, v in fields.items()}
        ws = self._open().worksheet(MEMBERS)
        values = ws.get_all_values()
        headers = values[0]
        missing = [k for k in fields if k not in headers]
        if missing:
            raise ValueError(f"Members tab has no column(s): {', '.join(missing)}")
        id_col = headers.index("discord_id")
        # the member's row number, or None for a new member (then a row is added at the bottom)
        row_no = next((i for i, row in enumerate(values[1:], start=2)
                       if len(row) > id_col and row[id_col].strip() == discord_id), None)
        if row_no is None:
            row = [""] * len(headers)
            row[id_col] = discord_id
            for k, v in fields.items():
                row[headers.index(k)] = v
            # RAW keeps IDs and dates as text
            ws.append_row(row, value_input_option="RAW", table_range="A1")
        else:
            cells = [gspread.Cell(row_no, headers.index(k) + 1, v) for k, v in fields.items()]
            ws.update_cells(cells, value_input_option="RAW")
        self._ensure_totals_row(discord_id)

    def _ensure_totals_row(self, discord_id: str):
        """Add a Points row with the totals formulas for this member, unless they already have one."""
        ws = self._open().worksheet(TOTALS)
        ids = [v.strip() for v in ws.col_values(1)]
        if discord_id in ids:
            return
        r = len(ids) + 1
        self._write_totals_formulas(ws, r, discord_id)

    def _write_totals_formulas(self, ws, r: int, discord_id: str):
        """Write the TOTALS_ROW formulas into row r of the Points tab, in the sheet's own formula language."""
        row = [c.format(r=r, id=discord_id) for c in TOTALS_ROW]
        separator = self._formula_separator()
        row = [c.replace(",", separator) if c.startswith("=") else c for c in row]
        ws.update(values=[row], range_name=f"A{r}:I{r}", value_input_option="USER_ENTERED")

    def _formula_separator(self) -> str:
        # USER_ENTERED formulas are parsed in the sheet's locale: locales with a decimal comma
        # (e.g. nl_NL, de_DE) need ';' between arguments
        language = (self._open().locale or "en_US").split("_")[0].lower()
        return "," if language in DECIMAL_POINT_LANGUAGES else ";"
