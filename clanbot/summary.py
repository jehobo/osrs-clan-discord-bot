"""The Summary tab: the first tab of the clan sheet, an overview of the clan per rank. Each rank
has a title row (rank, "Total Members: N", the rank's PvM and Community points minimums), a header row (Username,
PvM points, Community points, Alt accounts) and its members, most PvM points first; blank rows between the
ranks. Alt accounts are the approved alts of the Members tab (column alts). Only members still in the clan are
listed: active, trial and on break (not inactive, left, kicked, banned, trial-denied or archived). Order: ranks that
aren't in the Ranks tab (e.g. Leader) first, then Staff, then the Ranks tab from the highest rank down, then the hand
ranks below the Ranks tab (HAND_RANKS after Staff), then Minion (trial). The bot rewrites the whole tab every 15
minutes; formatting by hand there is lost."""
import asyncio
import logging
from dataclasses import dataclass, field

import gspread
from discord.ext import tasks

from .names import alts_of, normalize
from .sheets import Sheet
from . import naming

log = logging.getLogger("clanbot.summary")

TAB = "Summary"
SHOWN = {"active", "trial", "on break"}   # statuses listed (not inactive, archived, kicked or banned)
# above Staff when members have them: the hand ranks above Staff (HAND_RANKS in .env) first, highest first
TOP_RANKS = [r for r in naming.HIGH_HAND_RANKS if r != naming.STAFF_RANK]
TOP_RANKS += [r for r in ["Owner", "Leader", "Co-leader", "Deputy leader"] if r not in TOP_RANKS]
BOTTOM_RANKS = naming.LOW_HAND_RANKS  # below the Ranks tab (and above Minion) when members have them
HEADER = ["Username", "PvM points", "Community points", "Alt accounts"]
WIDTH = len(HEADER)
GAP = 3                                    # blank rows between two ranks
EVERY_MINUTES = 15                         # how often the tab is rewritten
# one colour per rank block (title row darker, member rows alternate white and light); cycles after the last
PALETTE = [(0.79, 0.85, 0.97), (0.85, 0.85, 0.85), (0.80, 0.80, 0.98), (0.80, 0.94, 0.96), (0.85, 0.92, 0.83),
           (1.0, 0.95, 0.80), (0.99, 0.90, 0.80), (0.96, 0.84, 0.90), (0.88, 0.85, 0.95)]
HEADER_COLOUR = {"red": 0.17, "green": 0.27, "blue": 0.43}  # dark blue, white bold text


@dataclass
class Block:
    rank: str
    pvm_min: str = "–"                 # the rank's minimums, or "–" (Staff, Leader, Minion)
    community_min: str = "–"
    members: list[tuple[str, float, float, str]] = field(default_factory=list)  # (name, PvM, Community, alts)


def _points(value) -> float:
    try:
        return float(str(value).replace(",", "") or 0)
    except ValueError:
        return 0.0


def build(members: list[dict[str, str]], totals: list[dict[str, str]], ranks: list[dict]) -> list[Block]:
    """The rank blocks, in order; every rank of the Ranks tab is shown (also with 0 members), other ranks only
    when someone has them. Members without a rank count as the lowest rank of the Ranks tab (Recruit)."""
    points = {t.get("discord_id"): (_points(t.get("pvm_total")), _points(t.get("community_total"))) for t in totals}
    tab = [r for r in sorted(ranks, key=lambda r: float(r.get("order") or 0)) if str(r.get("rank", "")).strip()]
    lowest = str(tab[0]["rank"]).strip() if tab else naming.ACCEPTED_RANK
    known = {normalize(str(r["rank"])): str(r["rank"]).strip() for r in tab}
    by_rank: dict[str, list[tuple[str, float, float, str]]] = {}
    for row in members:
        if row.get("status") not in SHOWN or not row.get("rsn"):
            continue
        rank = str(row.get("rank") or "").strip() or lowest
        rank = known.get(normalize(rank), rank)
        pvm, community = points.get(row["discord_id"], (0.0, 0.0))
        by_rank.setdefault(rank, []).append((row["rsn"], pvm, community, ", ".join(alts_of(row))))
    bottom = {normalize(r): r for r in BOTTOM_RANKS}
    for rank in list(by_rank):  # a low hand rank typed in another case counts as that hand rank
        if normalize(rank) in bottom and rank != bottom[normalize(rank)]:
            by_rank.setdefault(bottom[normalize(rank)], []).extend(by_rank.pop(rank))
    extra = [r for r in by_rank if normalize(r) not in known and normalize(r) not in bottom
             and normalize(r) not in (normalize(naming.STAFF_RANK), normalize(naming.TRIAL_RANK))]
    order = sorted(extra, key=lambda r: (TOP_RANKS.index(r) if r in TOP_RANKS else len(TOP_RANKS), r.lower()))
    blocks = [Block(r) for r in order] + [Block(naming.STAFF_RANK)]
    blocks += [Block(str(r["rank"]).strip(), f"{_points(r.get('pvm_min')):g}", f"{_points(r.get('community_min')):g}")
               for r in reversed(tab)]
    blocks += [Block(r) for r in BOTTOM_RANKS if by_rank.get(r)]
    if by_rank.get(naming.TRIAL_RANK):
        blocks.append(Block(naming.TRIAL_RANK))
    for block in blocks:
        block.members = sorted(by_rank.get(block.rank, []), key=lambda m: (-m[1], m[0]))
    return blocks


def _number(value: float) -> float | int:
    return int(value) if value == int(value) else value


def table(blocks: list[Block]) -> list[list]:
    """The values of the tab: per block a title row, the header and the members, then GAP blank rows."""
    rows: list[list] = []
    for block in blocks:
        minimums = f"min. {block.pvm_min} PvM / {block.community_min} Community" if block.pvm_min != "–" else "–"
        rows.append([block.rank, f"Total Members: {len(block.members)}", minimums, ""])
        rows.append(list(HEADER))
        rows += [[name, _number(pvm), _number(community), alts] for name, pvm, community, alts in block.members]
        rows += [[""] * WIDTH for _ in range(GAP)]
    return rows


class Summary:
    """Writes the Summary tab (created when it's missing, kept as the first tab)."""

    def __init__(self, sheet: Sheet, spreadsheet_id: str):
        self.sheet, self.spreadsheet_id = sheet, spreadsheet_id
        self._lock = asyncio.Lock()  # one rewrite at a time
        # every 15 minutes, the first time right at start-up (started by the bot)
        self.loop = tasks.loop(minutes=EVERY_MINUTES)(self._refresh)

    async def _refresh(self):
        """The loop's run: an error (sheet or network down) is logged and the next run tries again; a loop that
        raises would stop for good."""
        try:
            log.info("Summary tab: %s", await self.update())
        except Exception:
            log.exception("Summary tab not written")

    async def update(self) -> str:
        """Rewrite the tab from the Members, Points and Ranks tabs; a short result line."""
        async with self._lock:
            blocks = build(await self.sheet.members(), await self.sheet.totals(), await self.sheet.ranks())
            await asyncio.to_thread(self._write, blocks)
        listed = sum(len(b.members) for b in blocks)
        return f"{listed} member(s) in {len(blocks)} rank(s)."

    def _write(self, blocks: list[Block]):
        book = self.sheet._client.open_by_key(self.spreadsheet_id)
        values = table(blocks)
        height = max(len(values), 1)
        try:
            ws = book.worksheet(TAB)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(title=TAB, rows=height + 20, cols=WIDTH, index=0)
        if ws.row_count < height or ws.col_count < WIDTH:
            ws.resize(rows=max(ws.row_count, height + 20), cols=max(ws.col_count, WIDTH))
        # the new values first, then only what's left of the old table (never an empty tab after a failed write)
        ws.update(values=values, range_name="A1", value_input_option="RAW")
        if ws.row_count > height:
            ws.batch_clear([f"A{height + 1}:{gspread.utils.rowcol_to_a1(ws.row_count, ws.col_count)}"])
        grid = {"sheetId": ws.id}
        requests = [
            {"updateSheetProperties": {"properties": {"sheetId": ws.id, "index": 0},  # always the first tab
                                       "fields": "index"}},
            {"repeatCell": {"range": grid, "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}},
            {"updateDimensionProperties": {"range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": 0,
                                                     "endIndex": WIDTH},
                                           "properties": {"pixelSize": 200}, "fields": "pixelSize"}},
        ]

        def paint(row: int, colour: tuple | dict, bold=False, white=False, align=None, end_row: int | None = None):
            fill = colour if isinstance(colour, dict) else dict(zip(("red", "green", "blue"), colour))
            text = {"bold": bold}
            if white:
                text["foregroundColor"] = {"red": 1, "green": 1, "blue": 1}
            fmt = {"backgroundColor": fill, "textFormat": text}
            if align:
                fmt["horizontalAlignment"] = align
            requests.append({"repeatCell": {
                "range": {**grid, "startRowIndex": row, "endRowIndex": end_row or row + 1,
                          "startColumnIndex": 0, "endColumnIndex": WIDTH},
                "cell": {"userEnteredFormat": fmt},
                "fields": "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment)"}})

        row = 0
        for n, block in enumerate(blocks):
            colour = PALETTE[n % len(PALETTE)]
            paint(row, colour, bold=True)                                       # title row
            paint(row + 1, HEADER_COLOUR, bold=True, white=True, align="CENTER")  # header row
            for i in range(len(block.members)):                                 # members: light / white
                light = tuple(1 - (1 - c) * 0.45 for c in colour)
                paint(row + 2 + i, light if i % 2 == 0 else (1.0, 1.0, 1.0))
            if block.members:  # the points right-aligned, like the example
                requests.append({"repeatCell": {
                    "range": {**grid, "startRowIndex": row + 2, "endRowIndex": row + 2 + len(block.members),
                              "startColumnIndex": 1, "endColumnIndex": 3},
                    "cell": {"userEnteredFormat": {"horizontalAlignment": "RIGHT"}},
                    "fields": "userEnteredFormat.horizontalAlignment"}})
            row += 2 + len(block.members) + GAP
        book.batch_update({"requests": requests})
