"""The clan's own names, from .env: the clan's name, the slash command names and the in-game ranks the bot uses
itself. They're read once when the bot starts (__main__ loads .env before anything else). The defaults are generic,
so the code works for any clan; a clan sets its own values in .env (see .env.example)."""
import os


def _setting(name: str, default: str) -> str:
    return os.getenv(name, "").strip() or default


CLAN_NAME = _setting("CLAN_NAME", "Clan")                    # e.g. "Welcome to <CLAN_NAME>!"
COMMAND = _setting("COMMAND_NAME", "clan").lower().replace(" ", "-")  # /<COMMAND> for members
STAFF_COMMAND = f"{COMMAND}-staff"                           # /<COMMAND>-staff for Staff
ACCEPTED_RANK = _setting("ACCEPTED_RANK", "Recruit")         # in-game rank after an accepted application
TRIAL_RANK = _setting("TRIAL_RANK", "Minion")                # in-game rank during a trial
ALT_RANK = _setting("ALT_RANK", "Smiley")                    # in-game rank of alt accounts
STAFF_RANK = _setting("STAFF_RANK", "Staff")                 # the Staff rank in the sheet (set by hand only)
# ranks outside the Ranks tab, highest first, e.g. "Leader,Staff,Inactive": only set by hand
# (/<COMMAND>-staff rank set), never requested or checked; the Staff rank is always one of them. The ones before
# Staff rank above the Ranks tab (e.g. Leader); the ones after Staff rank below it (e.g. a rank that marks members
# in the inactivity check)
HAND_RANKS = [r.strip() for r in _setting("HAND_RANKS", STAFF_RANK).split(",") if r.strip()]
if STAFF_RANK.lower() not in (r.lower() for r in HAND_RANKS):
    HAND_RANKS.append(STAFF_RANK)
_STAFF_AT = [r.lower() for r in HAND_RANKS].index(STAFF_RANK.lower())
HIGH_HAND_RANKS = HAND_RANKS[:_STAFF_AT + 1]  # Staff and the ranks above the Ranks tab, highest first
LOW_HAND_RANKS = HAND_RANKS[_STAFF_AT + 1:]   # the ranks below the Ranks tab, highest first


def _wom_rank_roles(text: str) -> dict[str, str]:
    """"Staff:administrator;Leader:owner,deputy_owner" -> {"administrator": "Staff", "owner": "Leader",
    "deputy owner": "Leader"} (WOM role names in lower case, '_' as a space)."""
    roles = {}
    for part in text.split(";"):
        rank, _, names = part.partition(":")
        for name in names.split(","):
            if rank.strip() and name.strip():
                roles[name.strip().lower().replace("_", " ")] = rank.strip()
    return roles


# Wise Old Man roles that stand for a rank with another name (the weekly rank comparison), e.g.
# "Staff:administrator;Leader:owner,deputy_owner"; other WOM roles must have the rank's own name
WOM_RANK_ROLES = _wom_rank_roles(_setting("WOM_RANK_ROLES", ""))
# Wise Old Man roles that are a special in-game icon rather than a rank: event winners and the
# inactivity marker, e.g. "champion,inactive". The weekly rank comparison skips WOM for members with such a
# role (sheet and Discord are still compared). The SoTW skill icons (SoTW Rotation column icon_rank) and
# BOTW_WINNER_RANK are skipped too, without listing them here.
WOM_IGNORED_ROLES = [r.strip() for r in _setting("WOM_IGNORED_ROLES", "").split(",") if r.strip()]
# the in-game rank (icon) the Boss of the Week winner gets for a week, e.g. "Champion";
# empty = "the Boss of the Week icon"
BOTW_WINNER_RANK = _setting("BOTW_WINNER_RANK", "")
# the emoji the bot puts on an approved submission or rank request and in its thread: a unicode emoji or one of
# the server's own as <:name:id> (e.g. <:accepted:123>); empty = ✅
ACCEPTED_EMOJI = _setting("ACCEPTED_EMOJI", "✅")


def accepted_reaction():
    """ACCEPTED_EMOJI as discord.py wants it for a reaction (a server emoji needs its id)."""
    import discord  # here, so naming.py stays usable without discord.py (the docs script)
    return discord.PartialEmoji.from_str(ACCEPTED_EMOJI)


# the host name of the bot's hidden-state links in its own messages (never shown or visited); a clan keeps the same
# value once it's live, or older reviews and applications can't be read any more
STATE_HOST = _setting("STATE_HOST", "clanbot.invalid")


def command(path: str = "") -> str:
    """A member command as members type it, e.g. command("rank") -> "/clan rank"."""
    return f"/{COMMAND} {path}".strip()


def staff_command(path: str = "") -> str:
    """A Staff command as Staff type it, e.g. staff_command("member ban") -> "/clan-staff member ban"."""
    return f"/{STAFF_COMMAND} {path}".strip()


def state_url(kind: str) -> str:
    """The base of a hidden-state link, e.g. state_url("points") -> "https://clanbot.invalid/points"."""
    return f"https://{STATE_HOST}/{kind}"
