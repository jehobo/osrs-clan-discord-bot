"""tools/check_setup.py and the template sheet it checks (no network)."""
import importlib.util
import re
from pathlib import Path

import discord
import openpyxl

from clanbot import point_logic, rank_logic, sheets
from clanbot import weekly_logic as wl

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("check_setup", ROOT / "tools" / "check_setup.py")
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)

BLUE = ["Members", "Point Submissions", "Points", "BoTW Entries", "BoTW Leaderboard", "Weekly Log", "Rank History"]


def template() -> dict[str, list[list]]:
    book = openpyxl.load_workbook(ROOT / "sheet" / "clan-dummy-sheet.xlsx")
    return {ws.title: [["" if v is None else v for v in row] for row in ws.iter_rows(values_only=True)] for ws in book}


def emptied() -> dict[str, list[list]]:
    """The template after the example rows are deleted, as docs/setup.md says."""
    return {name: rows[:1] if name in BLUE else rows for name, rows in template().items()}


def test_the_template_only_needs_its_example_rows_deleted():
    problems = cs.sheet_problems(template())
    assert [level for level, _ in problems] == ["ERROR"] and "example members" in problems[0][1]
    assert cs.sheet_problems(emptied()) == []


def test_the_bot_understands_the_template_values():
    tabs = {name: cs.rank_rows(rows) for name, rows in template().items()}
    assert [r.name for r in rank_logic.parse_ranks(tabs[sheets.RANKS])][::8] == ["Recruit", "Admiral"]
    assert {r["raid"].lower(): r["kc_cap"] for r in tabs[sheets.LEARNER_CAPS]} == point_logic.DEFAULT_CAPS
    assert point_logic.DEFAULT_RULES.keys() <= {r["key"] for r in tabs[sheets.POINT_RULES]}
    assert len(wl.parse_rotation(tabs[sheets.SOTW_ROTATION])) == len(tabs[sheets.SOTW_ROTATION])
    drops = wl.parse_drops(tabs[sheets.BOTW_DROPS])
    assert len(drops) == len(tabs[sheets.BOTW_DROPS]) and [d.kc for d in drops if d.kc] == [25]


def test_problems_in_the_sheet():
    def texts(**changed):
        return " | ".join(text for _, text in cs.sheet_problems({**emptied(), **changed}))
    header, *ranks = [row for row in emptied()["Ranks"] if row[0]]
    assert "without empty rows" in texts(Ranks=[header, [""] * 11, *ranks])
    assert "lowest to the highest" in texts(Ranks=[header, *ranks[::-1]])
    assert "no ranks" in texts(Ranks=[header])
    assert "missing column(s) rsn" in texts(Members=[[c for c in emptied()["Members"][0] if c != "rsn"]])
    tabs = emptied()
    del tabs["Members"], tabs["Weekly Log"]
    assert dict(cs.sheet_problems(tabs)).keys() == {"ERROR", "WARN"}  # the bot makes the Weekly Log itself


def test_permissions():
    link = re.search(r"permissions=(\d+)", (ROOT / "docs" / "setup.md").read_text(encoding="utf-8"))
    assert int(link.group(1)) == cs.PERMISSIONS.value
    some = discord.Permissions(view_channel=True, send_messages=True)
    assert cs.missing_permissions(some, cs.IN_CHANNEL) == ["embed_links", "read_message_history"]
    assert cs.missing_permissions(discord.Permissions(administrator=True), cs.PERMISSIONS) == []
