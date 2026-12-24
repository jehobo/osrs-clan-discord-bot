"""Check a clan's set-up before (or after) the bot starts: .env, the Google Sheet, Wise Old Man and Discord.

It only reads: nothing is posted, written or changed. Every line starts with OK, WARN or ERROR and says what to fix;
the exit code is 1 when there is an ERROR. An AI agent can run it after each set-up step.

Usage (from the repo root):  python tools/check_setup.py"""
import asyncio
import os
import re
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")  # before the bot's modules: naming.py reads the clan's names when imported

from clanbot import naming, rank_logic, sheets  # noqa: E402
from clanbot.config import Config, load_config  # noqa: E402
from clanbot.wom import Wom  # noqa: E402

# what the bot needs in the whole server; the invite link in docs/setup.md has the same permissions
PERMISSIONS = discord.Permissions(
    view_channel=True, send_messages=True, send_messages_in_threads=True, create_public_threads=True,
    create_private_threads=True, embed_links=True, attach_files=True, read_message_history=True, add_reactions=True,
    pin_messages=True, mention_everyone=True, manage_roles=True, manage_channels=True, manage_nicknames=True,
    kick_members=True, ban_members=True, view_audit_log=True, create_events=True)
IN_CHANNEL = discord.Permissions(view_channel=True, send_messages=True, embed_links=True, read_message_history=True)

# tabs the bot can't make itself, with the columns it reads (missing weekly tabs are created at start-up)
REQUIRED = {
    sheets.MEMBERS: ["discord_id", "rsn", "aliases", "discord_name", "rank", "status", "join_date", "status_date",
                     "trial_missing", "ban_reason", "notes"],
    sheets.POINT_SUBMISSIONS: ["entry_id", "date", "discord_id", "rsn", "type", "amount", "category", "reason",
                               "source", "staff_id"],
    sheets.TOTALS: ["discord_id", "rsn", "status", "pvm_merged", "community_merged", "pvm_total", "community_total",
                    "eligible_rank", "next_rank"],
    sheets.RANKS: ["order", "rank", "pvm_min", "community_min", "discord_role_id"],
    sheets.REQUIREMENTS: ["skill", "min_level"],
    sheets.POINT_RULES: ["key", "value"],
    sheets.LEARNER_CAPS: ["raid", "kc_cap"],
}
EXAMPLE_ID = re.compile(r"1000000000000001\d\d")  # the fictional members of the template sheet
LAST_RANK_ROW = 50  # the formulas of the Points tab look at Ranks rows 2 to 50


def rank_rows(rows: list[list]) -> list[dict]:
    """The rows of the Ranks tab as {column: value}."""
    return [dict(zip(rows[0], row)) for row in rows[1:]] if rows else []


def sheet_problems(tabs: dict[str, list[list]]) -> list[tuple[str, str]]:
    """(level, text) per problem in the sheet; tabs = {tab name: rows, the header row first}."""
    found = []
    for tab, columns in {**sheets.WEEKLY_TABS, **REQUIRED}.items():
        if tab not in tabs:
            found.append(("ERROR", f"tab '{tab}' is missing") if tab in REQUIRED
                         else ("WARN", f"tab '{tab}' is missing; the bot creates it at start-up"))
            continue
        header = [str(c).strip() for c in tabs[tab][0]] if tabs[tab] else []
        missing = [c for c in columns if c not in header]
        if missing:
            found.append(("ERROR", f"tab '{tab}': missing column(s) {', '.join(missing)} in row 1"))
    examples = [tab for tab, rows in tabs.items()
                if any(EXAMPLE_ID.fullmatch(str(cell).strip()) for row in rows for cell in row)]
    if examples:
        found.append(("ERROR", f"example members are still in: {', '.join(examples)}; delete those rows, keep row 1"))
    rows = tabs.get(sheets.RANKS) or []
    at = [n for n, row in enumerate(rank_rows(rows), start=2) if str(row.get("rank", "")).strip()]
    if not at:
        found.append(("ERROR", "the Ranks tab has no ranks"))
    elif at != list(range(2, 2 + len(at))) or at[-1] > LAST_RANK_ROW:
        found.append(("ERROR", f"the ranks must be in rows 2 to {LAST_RANK_ROW} of the Ranks tab, without empty rows"))
    else:
        order = [float(row.get("order") or 0) for row in rank_rows(rows)[:len(at)]]
        if order != sorted(order):
            found.append(("ERROR", "the Ranks tab must run from the lowest to the highest rank (column order)"))
    return found


def read_tabs(config: Config) -> dict[str, list[list]]:
    """Every tab of the clan sheet, in two requests."""
    book = sheets.Sheet(config.service_account_file, config.sheet_id)._open()
    names = [ws.title for ws in book.worksheets()]
    ranges = book.values_batch_get(["'" + n.replace("'", "''") + "'" for n in names])["valueRanges"]
    return {name: r.get("values", []) for name, r in zip(names, ranges)}


def env_problems(config: Config) -> list[tuple[str, str]]:
    """Settings the bot starts without, but that a clan usually wants."""
    found = [("WARN", f"{name} is empty") for name in ("CLAN_NAME", "COMMAND_NAME", "WOM_USER_AGENT")
             if not os.getenv(name, "").strip()]
    if not re.fullmatch(r"[a-z0-9_-]{1,26}", naming.COMMAND):  # "-staff" is added; Discord allows 32 characters
        found.append(("ERROR", "COMMAND_NAME may only have letters, digits, - and _ (at most 26)"))
    if not config.sheet_writes or config.trial_ping_now or config.test_submissions:
        found.append(("WARN", "a test switch is on (SHEET_WRITES, TEST_TRIAL_PING_NOW, TEST_SUBMISSIONS); "
                              "leave them empty on the real server"))
    if config.on("weekly") and not config.wom_verification_code:
        found.append(("WARN", "WOM_VERIFICATION_CODE is empty: the bot can't create the weekly competitions"))
    if config.on("weekly") and not config.google_calendar_id:
        found.append(("WARN", "GOOGLE_CALENDAR_ID is empty: no calendar events (fine if you don't use a calendar)"))
    return found


# part of the bot -> its channels in .env
CHANNELS = {
    None: ["staff_notify_channel_id"],
    "points": ["points_review_channel_id", "loot_channel_id", "community_channel_id", "learner_channel_id"],
    "weekly": ["points_review_channel_id", "weekly_events_channel_id", "botw_channel_id"],
    "ranks": ["points_review_channel_id", "rankup_channel_id", "general_channel_id"],
}


def missing_permissions(have: discord.Permissions, need: discord.Permissions) -> list[str]:
    """The names of the needed permissions the bot doesn't have (Administrator has them all)."""
    return [] if have.administrator else [name for name, on in need if on and not getattr(have, name)]


async def discord_problems(config: Config, role_ids: dict[str, int]) -> list[tuple[str, str]]:
    """Log in (without going online) and check the intents, permissions, roles and channels."""
    found = []
    client = discord.Client(intents=discord.Intents.none())
    try:
        await client.login(config.discord_token)
        flags = (await client.application_info()).flags
        if not (flags.gateway_guild_members or flags.gateway_guild_members_limited):
            found.append(("ERROR", "turn on Server Members Intent (Developer Portal -> Bot)"))
        if not (flags.gateway_message_content or flags.gateway_message_content_limited):
            found.append(("ERROR", "turn on Message Content Intent (Developer Portal -> Bot)"))
        try:
            guild = await client.fetch_guild(config.guild_id)
            me = await guild.fetch_member(client.user.id)
        except (discord.NotFound, discord.Forbidden):
            link = discord.utils.oauth_url(client.application_id, permissions=PERMISSIONS,
                                           scopes=("bot", "applications.commands"))
            return found + [("ERROR", f"the bot isn't in the server DISCORD_GUILD_ID; invite it with {link}")]
        missing = missing_permissions(me.guild_permissions, PERMISSIONS)
        if missing:
            found.append(("ERROR", f"the bot's role misses: {', '.join(missing)}"))
        if guild.get_role(config.staff_role_id) is None:
            found.append(("ERROR", "STAFF_ROLE_ID is not a role of this server"))
        for name, role_id in role_ids.items():  # the roles the bot hands out
            role = guild.get_role(role_id)
            if role is None:
                found.append(("ERROR", f"{name}: role {role_id} is not in this server"))
            elif role >= me.top_role:
                found.append(("ERROR", f"{name}: drag the bot's role above '{role.name}' in Server Settings -> Roles"))

        async def channel(channel_id: int):
            try:  # one at a time: a list of every channel fails on a channel type discord.py doesn't know
                return await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.InvalidData):
                return None
        category = await channel(config.application_category_id)
        if not isinstance(category, discord.CategoryChannel):
            found.append(("ERROR", "APPLICATION_CATEGORY_ID is not a category the bot can see"))
        names = dict.fromkeys(n for part, group in CHANNELS.items() if part is None or config.on(part) for n in group)
        for name in names:
            channel_id = getattr(config, name)
            if channel_id is None:
                found.append(("WARN", f"{name.upper()} is empty: that part of the bot does nothing"))
            elif (target := await channel(channel_id)) is None:
                found.append(("ERROR", f"{name.upper()}: the bot can't find or see this channel"))
            else:
                missing = missing_permissions(target.permissions_for(me), IN_CHANNEL)
                if missing:
                    found.append(("ERROR", f"{name.upper()}: the bot misses {', '.join(missing)} in that channel"))
    finally:
        await client.close()
    return found


async def run() -> bool:
    """Every check; one that crashes is shown as an ERROR and the others still run. True when nothing is wrong."""
    config = load_config()  # stops with a clear message when a required setting is missing
    clean = True

    def show(part: str, problems: list[tuple[str, str]]):
        nonlocal clean
        clean = clean and not any(level == "ERROR" for level, _ in problems)
        for level, text in problems or [("OK", "nothing to fix")]:
            print(f"{level:<5} {part}: {text}")

    show(".env", env_problems(config))
    role_ids = {"RECRUIT_ROLE_ID": config.recruit_role_id}
    if config.guest_role_id:
        role_ids["GUEST_ROLE_ID"] = config.guest_role_id
    try:
        tabs = await asyncio.to_thread(read_tabs, config)
        show("Google Sheet", sheet_problems(tabs))
        ranks = rank_logic.parse_ranks(rank_rows(tabs.get(sheets.RANKS) or []))
        role_ids |= {f"Ranks tab, {rank.name}": rank.role_id for rank in ranks if rank.role_id}
    except Exception as e:
        show("Google Sheet", [("ERROR", f"{type(e).__name__}: {e} (is the sheet a Google Sheet, shared with the "
                                        "service account as Editor, and is the Sheets API on?)")])
    try:
        group = await Wom(config.wom_api_key, config.wom_user_agent).group(config.wom_group_id)
        show("Wise Old Man", [] if group.members else [("WARN", "the group has no members")])
    except Exception as e:
        show("Wise Old Man", [("ERROR", f"{type(e).__name__}: {e}")])
    try:
        show("Discord", await discord_problems(config, role_ids))
    except Exception as e:
        show("Discord", [("ERROR", f"{type(e).__name__}: {e}")])
    return clean


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # a Windows console can't print every character
    sys.exit(0 if asyncio.run(run()) else 1)
