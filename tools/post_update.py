"""Post what changed in a bot version in a Discord channel (BOT_UPDATES_CHANNEL_ID in .env), as the bot, so the
clan sees what's new after an update.

The text is the version's entry in CHANGELOG.md ("## X.Y.Z (date)" and its bullets), as one embed. Run it after
the new version runs on the server. Mentions are switched off.

Usage (from the repo root):  python tools/post_update.py [version] [--dry-run]
Without a version it posts the current one (clanbot/__init__.py)."""
import os
import re
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 4000  # Discord allows 4096 characters in an embed description


def changelog_entry(text: str, version: str) -> tuple[str, list[str]]:
    """(date, lines) of one version in the CHANGELOG: one line per bullet, sub-bullets indented with "◦"; a bullet's
    continuation lines are joined to it. A version without bullets (a paragraph) gives that paragraph."""
    version = version.lstrip("v")
    head = re.search(rf"^## v?{re.escape(version)} \(([^)\n]*)\)[^\n]*$", text, flags=re.M)
    if not head:
        raise SystemExit(f"{version} isn't in CHANGELOG.md")
    body = text[head.end():].split("\n## ", 1)[0]
    lines: list[str] = []
    for line in body.splitlines():
        if line.startswith("- "):
            lines.append("• " + line[2:].strip())
        elif line.startswith("  - "):
            lines.append("  ◦ " + line[4:].strip())
        elif line.strip() and lines and (line.startswith(" ") or not lines[-1].startswith(("•", "  ◦"))):
            lines[-1] += " " + line.strip()  # the next line of a bullet or of a paragraph
        elif line.strip():
            lines.append(line.strip())       # a paragraph
    return head.group(1).strip(), lines


def update_embed(clan: str, version: str, day: str, lines: list[str]) -> dict:
    """The update message: "🤖 <clan> bot <version>" with the date, and the changes as a list."""
    text = "\n".join(lines)
    if len(text) > LIMIT:
        text = text[:LIMIT - 40].rsplit("\n", 1)[0] + "\n… (the rest is in the changelog)"
    return {"title": f"🤖 {clan} bot {version} ({day})"[:256], "description": text or "No details.",
            "color": 0x5865F2}


def main():
    load_dotenv(ROOT / ".env")
    sys.path.insert(0, str(ROOT))
    from clanbot import __version__, naming  # after load_dotenv: naming reads the clan's names
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    version = (args[0] if args else __version__).lstrip("v")
    day, lines = changelog_entry((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    embed = update_embed(naming.CLAN_NAME, version, day, lines)
    if "--dry-run" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")  # the emoji, also in a Windows console
        print(embed["title"])
        print(embed["description"])
        return
    channel = os.getenv("BOT_UPDATES_CHANNEL_ID", "").strip()
    if not channel.isdigit():
        raise SystemExit("Set BOT_UPDATES_CHANNEL_ID in .env (the channel for bot updates) before posting.")
    r = requests.post(f"https://discord.com/api/v10/channels/{channel}/messages", timeout=30,
                      headers={"Authorization": f"Bot {os.environ['DISCORD_TOKEN'].strip()}"},
                      json={"embeds": [embed], "allowed_mentions": {"parse": []}})
    print("posted" if r.ok else f"failed: {r.status_code} {r.text}", r.json().get("id") if r.ok else "")


if __name__ == "__main__":
    main()
