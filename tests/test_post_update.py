import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("post_update", Path(__file__).parent.parent / "tools" / "post_update.py")
post_update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(post_update)

LOG = """# Changelog

## 1.2.0 (2026-11-14)
- First change, written over
  two lines.
- Second change:
  - a detail,
    on two lines.

## 1.1.0 (2026-11-13)
- Old change.

## 1.0.0 (2026-11-05)
First version: a paragraph
over two lines.
"""


def test_changelog_entry_and_embed():
    day, lines = post_update.changelog_entry(LOG, "1.2.0")
    assert day == "2026-11-14"
    assert lines == ["• First change, written over two lines.", "• Second change:", "  ◦ a detail, on two lines."]
    embed = post_update.update_embed("Example Clan", "1.2.0", day, lines)
    assert embed["title"] == "🤖 Example Clan bot 1.2.0 (2026-11-14)"
    assert embed["description"].startswith("• First change, written over two lines.\n• Second change:")
    assert post_update.changelog_entry(LOG, "v1.1.0")[1] == ["• Old change."]
    assert post_update.changelog_entry(LOG, "1.0.0")[1] == ["First version: a paragraph over two lines."]


def test_the_real_changelog_has_the_current_version():
    from clanbot import __version__
    text = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    day, lines = post_update.changelog_entry(text, __version__)
    assert day and lines
