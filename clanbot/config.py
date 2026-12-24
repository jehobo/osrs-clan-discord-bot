"""Settings read from environment variables (.env), once when the bot starts: the Discord token, server,
role and channel IDs, the Google Sheet, Wise Old Man, and the test switches. See .env.example for each one."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    """All settings of the bot; every part gets this. `None` means the optional setting is left empty."""
    discord_token: str
    guild_id: int
    staff_role_id: int
    service_account_file: str
    sheet_id: str
    wom_group_id: int
    wom_api_key: str
    wom_user_agent: str
    application_category_id: int
    recruit_role_id: int
    guest_role_id: int | None
    staff_notify_channel_id: int | None
    loot_channel_id: int | None
    community_channel_id: int | None
    learner_channel_id: int | None
    points_review_channel_id: int | None
    weekly_events_channel_id: int | None   # Skill/Boss of the Week announcements, password, results
    botw_channel_id: int | None            # Boss of the Week submissions
    rankup_channel_id: int | None          # rank-up requests (a submission channel; congratulations)
    general_channel_id: int | None         # general chat: the monthly list of rank-ups
    google_calendar_id: str                # clan agenda; empty = no calendar events
    wom_verification_code: str             # SECRET: lets the bot create the SoTW competition on WOM
    sweep_minutes: int        # how often application channels are checked for reminders and deletion
    # test switches (leave empty in normal use)
    sheet_writes: bool        # off: applications don't write to the Members tab
    trial_ping_now: bool      # on: the trial-end ping is sent right after "Accept on trial"
    test_submissions: bool    # on: the bot's own "🧪 test ..." posts act as members and Staff
    features_off: frozenset[str] = frozenset()  # FEATURES_OFF: parts of the bot that don't run (see FEATURES)

    def on(self, feature: str) -> bool:
        """True when this part of the bot runs (it isn't listed in FEATURES_OFF)."""
        return feature not in self.features_off


# the parts of the bot that FEATURES_OFF can switch off, e.g. to go live step by step; slash commands and the
# buttons on messages already posted keep working, only the automatic part stops
FEATURES = {
    "applications": "application channels: reminders, clean-up, moving the Submit button",
    "points": "point submissions in the loot, community and learner channels, re-posting old reviews",
    "weekly": "Skill/Boss of the Week: announcements, start, payouts, BoTW submissions",
    "ranks": "rank-up requests, automatic ranks and the monthly rank messages",
    "name_changes": "the hourly Wise Old Man name change check",
    "wom_left": "members who left the WOM group: status left and kicked from Discord (hourly)",
    "milestones": "max total level: checked on the 1st, for the monthly message in general chat",
    "nightly": "the weekly check (Monday 03:30 UTC) and the monthly rank messages on the 1st",
    "inactivity": "the weekly inactivity check (Monday)",
    "summary": "the Summary tab, rewritten every 15 minutes",
}


def parse_features_off(text: str) -> frozenset[str]:
    """FEATURES_OFF: names from FEATURES separated by commas or spaces; stops the bot on an unknown name."""
    names = {n.strip().lower() for n in text.replace(",", " ").split() if n.strip()}
    unknown = sorted(names - FEATURES.keys())
    if unknown:
        raise SystemExit(f"FEATURES_OFF in .env: unknown {', '.join(unknown)} (known: {', '.join(FEATURES)})")
    return frozenset(names)


def has_staff_role(user, staff_role_id: int) -> bool:
    """True when this Discord member has the Staff role: the only role the bot checks (so leaders
    need it too). Every Staff command, button and pop-up uses this."""
    return any(r.id == staff_role_id for r in getattr(user, "roles", None) or [])


def _optional_int(name: str, default: int | None) -> int | None:
    """A number setting that may be left empty; stops the bot with a clear message if it isn't a number."""
    value = os.getenv(name, "").strip()
    if not value:
        return default
    if not value.isdigit():
        raise SystemExit(f"Setting {name} in .env must be a number, got {value!r}")
    return int(value)


def _required(name: str) -> str:
    """A setting the bot can't run without; stops the bot with a clear message if it's missing."""
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Missing setting {name} in .env (see .env.example)")
    return value


def _required_int(name: str) -> int:
    value = _required(name)
    if not value.isdigit():
        raise SystemExit(f"Setting {name} in .env must be a number, got {value!r}")
    return int(value)


def load_config() -> Config:
    """Read the .env file and return all settings (called once at start-up)."""
    load_dotenv()
    return Config(
        discord_token=_required("DISCORD_TOKEN"),
        guild_id=_required_int("DISCORD_GUILD_ID"),
        staff_role_id=_required_int("STAFF_ROLE_ID"),
        service_account_file=_required("GOOGLE_SERVICE_ACCOUNT_FILE"),
        sheet_id=_required("SHEET_ID"),
        wom_group_id=_required_int("WOM_GROUP_ID"),
        wom_api_key=os.getenv("WOM_API_KEY", "").strip(),
        wom_user_agent=os.getenv("WOM_USER_AGENT", "").strip() or "clanbot",
        application_category_id=_required_int("APPLICATION_CATEGORY_ID"),
        recruit_role_id=_required_int("RECRUIT_ROLE_ID"),
        guest_role_id=_optional_int("GUEST_ROLE_ID", None),
        staff_notify_channel_id=_optional_int("STAFF_NOTIFY_CHANNEL_ID", None),
        loot_channel_id=_optional_int("LOOT_CHANNEL_ID", None),
        community_channel_id=_optional_int("COMMUNITY_CHANNEL_ID", None),
        learner_channel_id=_optional_int("LEARNER_CHANNEL_ID", None),
        points_review_channel_id=_optional_int("POINTS_REVIEW_CHANNEL_ID", None),
        weekly_events_channel_id=_optional_int("WEEKLY_EVENTS_CHANNEL_ID", None),
        botw_channel_id=_optional_int("BOTW_CHANNEL_ID", None),
        rankup_channel_id=_optional_int("RANKUP_CHANNEL_ID", None),
        general_channel_id=_optional_int("GENERAL_CHANNEL_ID", None),
        google_calendar_id=os.getenv("GOOGLE_CALENDAR_ID", "").strip(),
        wom_verification_code=os.getenv("WOM_VERIFICATION_CODE", "").strip(),
        sweep_minutes=_optional_int("APPLICATION_SWEEP_MINUTES", 240),
        sheet_writes=os.getenv("SHEET_WRITES", "").strip().lower() not in ("off", "false", "no", "0"),
        trial_ping_now=os.getenv("TEST_TRIAL_PING_NOW", "").strip().lower() in ("on", "true", "yes", "1"),
        test_submissions=os.getenv("TEST_SUBMISSIONS", "").strip().lower() in ("on", "true", "yes", "1"),
        features_off=parse_features_off(os.getenv("FEATURES_OFF", "")),
    )
