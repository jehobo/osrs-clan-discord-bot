"""Application rules that don't need Discord: the template applicants
fill in, the statuses and time limits, reading the in-game name, the level requirements check, channel names,
and how an application's state is stored. applications.py uses this; it's kept apart so the tests can check it."""
import math
import re
from dataclasses import dataclass, fields
from datetime import date, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

from .names import normalize
from . import naming

# The embed above the "Open application" button posted by /clan-staff applications post-button, with what
# to do when the bot doesn't answer. (The full application info is docs/discord/application-info.md.)
APPLY_TITLE = f"Apply to {naming.CLAN_NAME}"
APPLY_TEXT = ("Click the button below to open your private application channel.\n\n"
              "**Button not working?** Does it say **This interaction failed**, or nothing happens? Then the bot is "
              "offline. Visit the clan in game as a **guest** and message any Staff member that the application "
              "flow in Discord is not working properly, or report it in the **send message to staff** channel.")

# the application form posted in every new application channel; the applicant copies and fills it in
TEMPLATE = """Name (As appears in-game):

Combat Level:
Total Level:
Range Level:
Magic Level:
Prayer Level:
Herblore Level:
Do you have all the requirements? (Inc iron):

What is your timezone?:

What is your favorite content? E.G: PVM/PVP/Skilling:

Name your most played Content/Boss:

What were your previous clans? If any, what was your reason for leaving?:

What drew you to us and how did you find out about us? (If referred by a member please list their name):

OPTIONAL: Feel free to tell us a bit more about yourself and share your thoughts on what you hope to get out of being part of our community.

Please include the following screenshots with your application ensuring that your name is visible in each:
-Required Gear.
-Required Skills.
-Prayer Book."""

def ingame_step(rank: str) -> str:
    """What a new (or trial) member still has to do in game after Staff accepted them: join
    the clan as a guest and ask a Staff member who is online for the rank."""
    return (f"**Last step, in game:** join the {naming.CLAN_NAME} clan as a **guest** and ask a Staff member who is "
            f"online to give you the **{rank}** rank.")


def ingame_task(rsn: str, rank: str) -> str:
    """The same step as Staff's in-game task in the Staff notes thread."""
    return f"When **{rsn}** joins the clan as a guest and asks, give them the **{rank}** rank"


# statuses of the application channel (not the Members tab)
OPEN = "open"
SUBMITTED = "submitted"
INFO_NEEDED = "info-needed"
TRIAL = "trial"
ACCEPTED = "accepted"
DENIED = "denied"
WAITING_ON_APPLICANT = {OPEN, INFO_NEEDED}  # the Submit for review button is active
IN_PROGRESS = {OPEN, SUBMITTED, INFO_NEEDED, TRIAL}  # the applicant can't open a second application

# time limits, checked by the application sweep (every APPLICATION_SWEEP_MINUTES)
DELETE_AFTER_ACCEPT = timedelta(days=5)
DELETE_AFTER_DENY = timedelta(days=7)
APPLICANT_IDLE_DELETE = timedelta(days=7)
APPLICANT_IDLE_WARN = timedelta(days=5)
STAFF_IDLE_REMIND = timedelta(days=2)
TRIAL_REMIND = timedelta(days=14)      # a first trial lasts 2 weeks
TRIAL_PING = timedelta(days=30)        # second Staff ping 30 days after the start, so 16 days after the end
TRIAL_PING_AFTER_END = TRIAL_PING - TRIAL_REMIND
MAX_EXTENSION_DAYS = 90                # the longest one "Extend trial" may add

# Members-tab statuses that trigger a staff warning on a new application
PREVIOUS_STATUS_WARNINGS = {
    "kicked": "previously kicked",
    "left": "previously left the clan",
    "inactive": "previously marked inactive",
    "trial-denied": "previously denied after trial",
    "archived": "previously banned, later unbanned",
}

# the "Name (As appears in-game):" line of the template, also with markdown around it
_RSN_LINE = re.compile(r"^[\s>*_`]*Name\s*\(\s*As appears in-game\s*\)\s*:[*_`\s]*(.*)$", re.IGNORECASE | re.MULTILINE)
_VALID_RSN = re.compile(r"^[A-Za-z0-9 _\-]{1,12}$")


def is_valid_rsn(name: str) -> bool:
    """Could this be an OSRS name? 1-12 letters, numbers, spaces, '-' or '_'."""
    return _VALID_RSN.match(name) is not None


def has_rsn_line(text: str) -> bool:
    """Does this message look like a filled-in application (has the name line)?"""
    return _RSN_LINE.search(text) is not None


def extract_rsn(text: str) -> tuple[str | None, str | None]:
    """Return (rsn, None) or (None, reason) from a filled-in application."""
    match = _RSN_LINE.search(text)
    if match is None:
        return None, "The line `Name (As appears in-game):` is missing."
    rsn = match.group(1).strip().strip("*_`").strip()
    if not rsn:
        return None, "The line `Name (As appears in-game):` is empty."
    if not _VALID_RSN.match(rsn):
        return None, f"`{rsn}` is not a valid in-game name (1–12 letters, numbers, spaces, `-` or `_`)."
    return rsn, None


def rename_aliases(aliases: str, old_name: str, new_name: str) -> str:
    """Aliases after a name change from old_name to new_name (`;`-separated, lower case): the old name is
    added once, and a new name that was an old alias (changing back) is removed from the aliases."""
    names = [a.strip().lower() for a in aliases.split(";") if a.strip()]
    names = [a for a in names if normalize(a) != normalize(new_name)]
    if not any(normalize(a) == normalize(old_name) for a in names):
        names.append(old_name.lower())
    return "; ".join(names)


def combat_level(levels: dict[str, int]) -> int:
    """The OSRS combat level formula, from the hiscores levels (for a "Combat" requirement)."""
    get = lambda s: levels.get(s, 1)
    base = 0.25 * (get("Defence") + get("Hitpoints") + math.floor(get("Prayer") / 2))
    melee = 0.325 * (get("Attack") + get("Strength"))
    ranged = 0.325 * math.floor(get("Ranged") * 1.5)
    magic = 0.325 * math.floor(get("Magic") * 1.5)
    return math.floor(base + max(melee, ranged, magic))


def below_requirements(levels: dict[str, int], requirements: list[tuple[str, int]]) -> list[str]:
    """Names of the requirements that are not met (levels are never shown to the applicant)."""
    by_name = {k.lower(): v for k, v in levels.items()}
    below = []
    for skill, minimum in requirements:
        key = skill.strip().lower()
        if key == "combat":
            level = combat_level(levels)
        elif key == "total":
            level = by_name.get("overall", 0)
        else:
            level = by_name.get(key, 0)
        if level < minimum:
            below.append(skill)
    return below


def channel_name(status: str, name: str) -> str:
    """Application channel name: status + name, e.g. submitted-zezima (only characters Discord allows)."""
    slug = re.sub(r"[^a-z0-9_\-]", "", re.sub(r"\s+", "-", name.strip().lower())) or "applicant"
    return f"{status}-{slug}"[:100]


def trial_end(decided: date) -> date:
    """A first trial lasts 14 days from the "Accept on trial" click."""
    return decided + TRIAL_REMIND


def current_trial_end(state: "AppState") -> date | None:
    """The trial's end date: the extended one when Staff extended it, else 14 days after the
    start. None when the trial hasn't started."""
    if state.trial_end:
        return state.trial_end
    return trial_end(state.decided) if state.decided else None


def extended_end(end: date, today_: date, days: int) -> date:
    """"Extend trial" by `days`: from the current end date, or from today when that end has already passed."""
    return max(end, today_) + timedelta(days=days)


def parse_days(text: str) -> int | None:
    """The number of days typed in the "Extend trial" pop-up (1 to MAX_EXTENSION_DAYS), else None."""
    text = text.strip().lower().removesuffix("days").removesuffix("day").strip()
    return int(text) if text.isdigit() and 1 <= int(text) <= MAX_EXTENSION_DAYS else None


def trial_channel_name(rsn: str, end: date) -> str:
    """Trial channels show their end date, e.g. trial-zezima-ends-2026-11-13."""
    return channel_name("trial", rsn)[:84] + f"-ends-{end.isoformat()}"


# ---------- application state ----------

STATE_URL = naming.state_url("application")
# application channels keep the applicant in their topic: "<CLAN_NAME> application | applicant=<id>"; keep the
# clan name the same once live, or the bot no longer recognises the channels it made before
TOPIC_PREFIX = f"{naming.CLAN_NAME} application"  # fake address; only used to store the state


@dataclass
class AppState:
    """Stored as the (invisible) link of the status embed in the bot's first message in the channel,
    so it survives restarts. Discord keeps an embed link without showing it when the embed has no title."""
    applicant: int
    status: str
    opened: date
    rsn: str = ""
    decided: date | None = None
    delete_after: date | None = None
    warned: date | None = None     # applicant warned about deletion
    reminded: date | None = None   # staff reminded about a waiting application
    trial_reminded: int = 0        # 0, 14 or 30: last trial reminder sent (back to 0 when the trial is extended)
    trial_end: date | None = None  # set when Staff extended the trial; else the end is 14 days after the start

    def _pairs(self) -> list[tuple[str, str]]:
        """The state as (name, text) pairs; empty values are left out to keep it short."""
        parts = []
        for f in fields(self):
            value = getattr(self, f.name)
            if value in (None, "", 0) and f.name not in ("applicant", "status"):
                continue
            parts.append((f.name, value.isoformat() if isinstance(value, date) else str(value)))
        return parts

    def to_url(self) -> str:
        """The state as the hidden link of the status embed."""
        return f"{STATE_URL}?{urlencode(self._pairs())}"

    @classmethod
    def from_url(cls, url: str | None) -> "AppState | None":
        """Read the state back from the status embed's link; None if it isn't one."""
        if not url or not url.startswith(STATE_URL + "?"):
            return None
        return cls._from_raw(dict(parse_qsl(urlsplit(url).query)))

    def to_topic(self) -> str:
        """The old visible-text format (see from_topic); the bot no longer writes it."""
        return f"{TOPIC_PREFIX} | " + " | ".join(f"{k}={v}" for k, v in self._pairs())

    @classmethod
    def from_topic(cls, topic: str | None) -> "AppState | None":
        """Older channels kept the state as visible footer text in this format."""
        if not topic or not topic.startswith(f"{TOPIC_PREFIX} |"):
            return None
        return cls._from_raw(dict(p.strip().split("=", 1) for p in topic.split("|")[1:] if "=" in p))

    @classmethod
    def _from_raw(cls, raw: dict[str, str]) -> "AppState | None":
        """Build the state from its stored pairs; None if something required is missing or unreadable."""
        try:
            return cls(
                applicant=int(raw["applicant"]),
                status=raw["status"],
                opened=date.fromisoformat(raw["opened"]),
                rsn=raw.get("rsn", ""),
                decided=_date(raw.get("decided")),
                delete_after=_date(raw.get("delete_after")),
                warned=_date(raw.get("warned")),
                reminded=_date(raw.get("reminded")),
                trial_reminded=int(raw.get("trial_reminded", 0)),
                trial_end=_date(raw.get("trial_end")),
            )
        except (KeyError, ValueError):
            return None


def applicant_topic(applicant: int) -> str:
    """Channel topic, set once at creation (topic edits are heavily rate limited)."""
    return f"{TOPIC_PREFIX} | applicant={applicant}"


def applicant_from_topic(topic: str | None) -> int | None:
    """The applicant's Discord ID from the channel topic; None means it isn't an application channel."""
    match = re.match(re.escape(TOPIC_PREFIX) + r" \| applicant=(\d+)", topic or "")
    return int(match.group(1)) if match else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None
