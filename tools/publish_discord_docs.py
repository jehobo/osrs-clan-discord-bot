"""Publish the Discord documentation in docs/discord/ as the bot.

- docs/discord/staff/*.md: one post each in the Staff guides forum (title = the file's first "# " line)
- docs/discord/clan-points-info.md: the clan points info for members, in its own channel
- docs/discord/member-commands.md: the commands everyone can use, in its own channel
- docs/discord/application-info.md: the requirements (with docs/discord/images/clan-requirements.webp, if there)
  and how to apply as embeds ("# " = one embed, "## " = a field) with the "Open application" button under them,
  in the application info channel

The first run creates the posts; later runs edit the same messages in place (their ids are kept in
docs/discord/published.json), so the old text is replaced instead of a new copy being posted. A text that
grew gets extra messages at the end; one that shrank loses its last messages. Application info is a single
message; its first run deletes any older "Open application" button message in that channel.

Where it posts comes from .env (STAFF_GUIDES_FORUM_ID, POINTS_INFO_CHANNEL_ID, COMMANDS_CHANNEL_ID,
APPLICATION_INFO_CHANNEL_ID), so moving to another server only changes .env (and published.json is deleted).

Placeholders in the texts are filled in from .env before posting, so the same texts work on every server:
{CLAN_NAME}, {COMMAND} (e.g. /clan), {STAFF_COMMAND} (e.g. /clan-staff), {BOTW_WINNER_RANK}, {ACCEPTED_EMOJI}
and any {..._CHANNEL_ID} setting, which becomes a channel link (e.g. {LOOT_CHANNEL_ID} -> #loot).

Usage (from the repo root):  python tools/publish_discord_docs.py [--dry-run]
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DOCS = ROOT / "docs" / "discord"
STATE_FILE = DOCS / "published.json"
APPLY_IMAGE = DOCS / "images" / "clan-requirements.webp"
EMBED_COLOUR = 0x9B1B1B                 # dark red, like the requirements picture
# the "Open application" button; the bot answers it by its custom_id, also when this script posted it
OPEN_BUTTON = [{"type": 1, "components": [
    {"type": 2, "style": 1, "label": "Open application", "custom_id": "app:open"}]}]
API = "https://discord.com/api/v10"
LIMIT = 1900                            # Discord allows 2000 characters per message; keep a margin
NO_PINGS = {"parse": []}


def chunks(text: str) -> list[str]:
    """Split a text into messages of at most LIMIT characters: at "## " headings where possible, else at blank
    lines, else at line ends."""
    return [c.strip() for c in _split(text.strip(), 0) if c.strip()]


SEPARATORS = ["\n## ", "\n\n", "\n"]  # from coarse to fine


def _split(block: str, level: int) -> list[str]:
    if len(block) <= LIMIT:
        return [block]
    if level == len(SEPARATORS):  # a single line that is too long: cut it
        return [block[i:i + LIMIT] for i in range(0, len(block), LIMIT)]
    sep = SEPARATORS[level]
    parts = block.split(sep)
    if sep == "\n## ":
        parts = parts[:1] + ["## " + part for part in parts[1:]]
        sep = "\n"
    out, current = [], ""
    for part in parts:
        candidate = f"{current}{sep}{part}" if current else part
        if len(candidate) <= LIMIT:
            current = candidate
            continue
        if current:
            out.append(current)
        pieces = _split(part, level + 1)  # the part alone may still be too long
        out += pieces[:-1]
        current = pieces[-1]
    if current:
        out.append(current)
    return out


class Discord:
    def __init__(self, token: str):
        self.headers = {"Authorization": f"Bot {token}"}

    def call(self, method: str, path: str, **kwargs) -> dict:
        while True:
            r = requests.request(method, f"{API}{path}", headers=self.headers, timeout=30, **kwargs)
            if r.status_code == 429:  # rate limited: wait as long as Discord says
                time.sleep(r.json().get("retry_after", 2) + 0.5)
                continue
            if not r.ok:
                raise RuntimeError(f"{method} {path}: {r.status_code} {r.text}")
            return r.json() if r.content else {}

    def sync_messages(self, channel: str, old_ids: list[str], texts: list[str]) -> list[str]:
        """Edit the existing messages, post extra ones, delete the ones no longer needed."""
        ids = []
        for i, text in enumerate(texts):
            body = {"content": text, "allowed_mentions": NO_PINGS, "flags": 4}  # 4 = no link previews
            if i < len(old_ids):
                self.call("PATCH", f"/channels/{channel}/messages/{old_ids[i]}", json=body)
                ids.append(old_ids[i])
            else:
                ids.append(self.call("POST", f"/channels/{channel}/messages", json=body)["id"])
        for extra in old_ids[len(texts):]:
            self.call("DELETE", f"/channels/{channel}/messages/{extra}")
        return ids


def split_title(text: str) -> tuple[str, str]:
    first, _, rest = text.strip().partition("\n")
    return first.lstrip("# ").strip(), rest.strip()


PLACEHOLDER = re.compile(r"\{([A-Z_]+)\}")


def fill(text: str) -> str:
    """The text with its placeholders filled in from .env (see the top of this file); stops on an unknown one."""
    sys.path.insert(0, str(ROOT))
    from clanbot import naming  # after load_dotenv, so it reads this .env

    names = {"CLAN_NAME": naming.CLAN_NAME, "COMMAND": naming.command(), "STAFF_COMMAND": naming.staff_command(),
             "BOTW_WINNER_RANK": naming.BOTW_WINNER_RANK or "Boss of the Week", "ACCEPTED_EMOJI": naming.ACCEPTED_EMOJI}

    def one(match: re.Match) -> str:
        name = match.group(1)
        if name in names:
            return names[name]
        if name.endswith("_CHANNEL_ID"):
            return f"<#{setting(name)}>"
        sys.exit(f"Unknown placeholder {{{name}}} in docs/discord.")
    return PLACEHOLDER.sub(one, text)


def setting(name: str) -> str:
    """A channel id from .env; stops with a clear message when it's missing."""
    value = os.getenv(name, "").strip()
    if not value.isdigit():
        sys.exit(f"Set {name} in .env (the Discord channel id) before publishing.")
    return value


def main():
    dry_run = "--dry-run" in sys.argv
    # titles contain emoji; a Windows console can't always print them, so those show as "?" instead of crashing
    sys.stdout.reconfigure(errors="replace")
    load_dotenv(ROOT / ".env")
    staff_forum = setting("STAFF_GUIDES_FORUM_ID")              # forum "guides-for-staff"
    apply_channel = setting("APPLICATION_INFO_CHANNEL_ID")      # channel "application-info"
    # member documents, each in its own channel: file -> channel
    channel_docs = {"clan-points-info.md": setting("POINTS_INFO_CHANNEL_ID"),
                    "member-commands.md": setting("COMMANDS_CHANNEL_ID")}
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    discord = Discord(os.environ["DISCORD_TOKEN"].strip())

    # forum posts: created newest-last in reverse order, so "01 Start here" ends up on top of the forum
    for path in sorted((DOCS / "staff").glob("*.md"), reverse=True):
        key = f"staff/{path.name}"
        title, body = split_title(fill(path.read_text(encoding="utf-8")))
        texts = chunks(body)
        print(f"{key}: '{title}', {len(texts)} message(s) {[len(t) for t in texts]}")
        if dry_run:
            continue
        record = state.get(key)
        if record is None:
            thread = discord.call("POST", f"/channels/{staff_forum}/threads", json={
                "name": title[:100], "message": {"content": texts[0], "allowed_mentions": NO_PINGS, "flags": 4}})
            record = {"thread": thread["id"], "messages": [thread["id"]]}  # the first message has the post's id
            record["messages"] += discord.sync_messages(thread["id"], [], texts[1:])
        else:
            discord.call("PATCH", f"/channels/{record['thread']}", json={"archived": False, "name": title[:100]})
            first, rest = record["messages"][0], record["messages"][1:]
            discord.sync_messages(record["thread"], [first], texts[:1])
            record["messages"] = [first] + discord.sync_messages(record["thread"], rest, texts[1:])
        state[key] = record
        STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    # member documents (clan points info, commands), each in its own channel
    for name, channel in channel_docs.items():
        texts = chunks(fill((DOCS / name).read_text(encoding="utf-8")))
        print(f"{name}: {len(texts)} message(s) {[len(t) for t in texts]}")
        if dry_run:
            continue
        old = state.get(name, {}).get("messages", [])
        if state.get(name, {}).get("channel") not in (None, channel):
            old = []  # the channel changed: post new messages there
        state[name] = {"channel": channel, "messages": discord.sync_messages(channel, old, texts)}
        STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    publish_application_info(discord, state, dry_run, apply_channel)


def info_embeds(text: str, image_url: str | None) -> list[dict]:
    """One embed per "# " section: the text before its first "## " is the description, each "## " part a field.
    The picture goes into the first embed."""
    embeds = []
    for section in ("\n" + text.strip()).split("\n# ")[1:]:
        title, _, rest = section.partition("\n")
        description, *parts = ("\n" + rest).split("\n## ")
        embeds.append({"title": title.strip(), "description": description.strip(), "color": EMBED_COLOUR,
                       "fields": [{"name": part.partition("\n")[0].strip(), "value": part.partition("\n")[2].strip(),
                                   "inline": False} for part in parts]})
    if image_url:
        embeds[0]["image"] = {"url": image_url}
    return embeds


def publish_application_info(discord: Discord, state: dict, dry_run: bool, apply_channel: str):
    """Application info: one message with the requirements and how to apply as embeds (picture in the first one)
    and the "Open application" button under them."""
    text = fill((DOCS / "application-info.md").read_text(encoding="utf-8"))
    image = APPLY_IMAGE.read_bytes() if APPLY_IMAGE.exists() else None  # the picture is optional
    embeds = info_embeds(text, f"attachment://{APPLY_IMAGE.name}" if image else None)
    print(f"application-info.md: 1 message, embeds {[e['title'] for e in embeds]} + button")
    if dry_run:
        return
    path = f"/channels/{apply_channel}/messages"
    record = state.get("application-info.md")
    # the picture is uploaded along every time (also on edits), so the embed always has its own file
    body = {"embeds": embeds, "allowed_mentions": NO_PINGS, "components": OPEN_BUTTON,
            "attachments": [{"id": 0, "filename": APPLY_IMAGE.name}] if image else []}
    upload = ({"data": {"payload_json": json.dumps(body)},
               "files": {"files[0]": (APPLY_IMAGE.name, image, "image/webp")}} if image else {"json": body})
    if record and len(record["messages"]) == 1:  # already posted: edit it in place
        discord.call("PATCH", f"{path}/{record['messages'][0]}", **upload)
        return
    # first run: remove older messages of ours and any older "Open application" button message, then post
    old = set(record["messages"] if record else [])
    for message in discord.call("GET", f"{path}?limit=100"):
        if any(c.get("custom_id") == "app:open" for row in message.get("components", []) for c in row["components"]):
            old.add(message["id"])
    for message_id in old:
        try:
            discord.call("DELETE", f"{path}/{message_id}")
        except RuntimeError:
            pass  # already gone
    state["application-info.md"] = {"channel": apply_channel, "messages": [discord.call("POST", path, **upload)["id"]]}
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
