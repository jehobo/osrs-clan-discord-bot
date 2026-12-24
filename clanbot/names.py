"""RSN matching: case-insensitive, and spaces, '_' and '-' count as the same. Used everywhere the bot
compares in-game names (sheet, Wise Old Man, forms, Discord nicknames) and for the name pop-up lists."""
import re


def normalize(name: str) -> str:
    """'Iron_Ingrid', 'iron-ingrid' and 'IRON  INGRID' all become 'iron ingrid'."""
    return re.sub(r"[\s_\-]+", " ", name).strip().lower()


def same_name(a: str, b: str) -> bool:
    return normalize(a) == normalize(b)


def alts_of(row: dict[str, str]) -> list[str]:
    """A member's alt accounts (Members tab, column alts, separated by ';')."""
    return [a.strip() for a in row.get("alts", "").split(";") if a.strip()]


def alt_owner(members: list[dict[str, str]], name: str) -> dict[str, str] | None:
    """The member who has this name as an alt account, or None."""
    return next((r for r in members if any(same_name(a, name) for a in alts_of(r))), None)


def name_owner(members: list[dict[str, str]], name: str) -> dict[str, str] | None:
    """The member who uses this name in any way: in-game name, old name (aliases) or alt account."""
    for row in members:
        names = [row.get("rsn", "")] + row.get("aliases", "").split(";") + alts_of(row)
        if any(n.strip() and same_name(n, name) for n in names):
            return row
    return None


def suggest(members: list[dict[str, str]], typed: str, statuses: set[str], limit: int = 25) -> list[tuple[str, str]]:
    """Name suggestions while typing a slash command: (label, rsn) for members with one of the statuses whose
    RSN or old RSN contains the typed text. Names that start with it come first; old RSNs show the current one."""
    wanted = normalize(typed)
    starts, contains = [], []
    for row in members:
        rsn = row.get("rsn", "")
        if not rsn or row.get("status") not in statuses:
            continue
        for name in [rsn] + [a.strip() for a in row.get("aliases", "").split(";") if a.strip()]:
            n = normalize(name)
            if wanted not in n:
                continue
            label = rsn if name == rsn else f"{rsn} (was {name})"
            (starts if n.startswith(wanted) else contains).append((label, rsn))
            break  # one suggestion per member
    result = sorted(starts, key=lambda s: s[0].lower()) + sorted(contains, key=lambda s: s[0].lower())
    return result[:limit]


def display_name(guild, user_id) -> str:
    """A member's Discord nickname (display name) for Staff messages, instead of a mention
    (mentions in embeds only show as a name when the reader's Discord app has that member loaded)."""
    member = guild.get_member(int(user_id)) if guild is not None and str(user_id).isdigit() else None
    return member.display_name if member is not None else f"{user_id} (not in the server)"
