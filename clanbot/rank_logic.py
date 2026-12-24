"""Rank rules, without Discord or the sheet, so they
can be tested. The Ranks tab holds per rank: the PvM and Community minimums and the extra requirements (total level,
Combat Achievement tier, kill counts, items). Requirements are incremental: a rank needs everything of the ranks
below it too. Corporal and Sergeant are only points and given by the bot itself ("automatic"); higher ranks are
requested by the member and checked by Staff. The hand ranks (Staff and any others in HAND_RANKS in .env) are set
by hand only and never checked."""
import difflib
import re
from dataclasses import dataclass, field

from .names import normalize
from . import naming

STAFF = naming.STAFF_RANK  # set by hand only (the Staff "rank set" command); never part of the automatic checks
HAND_RANKS = naming.HAND_RANKS  # Staff and the other ranks outside the Ranks tab (highest first): set by hand only
DEFAULT_RANK = naming.ACCEPTED_RANK  # an active member without a rank in the sheet
CA_TIERS = ["easy", "medium", "hard", "elite", "master", "grandmaster"]
# items the hiscores prove: a TzKal-Zuk kill gives the Infernal cape, a Sol Heredit kill Dizana's quiver
HISCORE_ITEMS = {"infernal cape": "TzKal-Zuk", "dizana's quiver": "Sol Heredit"}
OK, MISSING, SCREENSHOT = "ok", "missing", "screenshot"
ICONS = {OK: "✅", MISSING: "❌", SCREENSHOT: "📸"}


@dataclass(frozen=True)
class ItemGroup:
    """"need" of the "options" (e.g. 1 of Scythe of vitur, Twisted bow, Tumeken's shadow)."""
    need: int
    options: tuple[str, ...]

    def text(self) -> str:
        if len(self.options) == 1:
            return self.options[0]
        return f"{self.need} of: {', '.join(self.options)}"


@dataclass
class Rank:
    order: float
    name: str
    pvm: int = 0
    community: int = 0
    total_level: int = 0
    ca_tier: str = ""                                  # "" or one of CA_TIERS
    kc: dict[str, int] = field(default_factory=dict)   # hiscores name -> minimum kill count
    items: list[ItemGroup] = field(default_factory=list)
    automatic: bool = False                            # only points; the bot gives it (Corporal, Sergeant)
    role_id: int | None = None                         # the Discord role of this rank (empty = roles left alone)
    icon: str = ""                                     # the in-game rank icon as a Discord emoji (<:rank_x:id>)


@dataclass
class Check:
    status: str  # OK, MISSING or SCREENSHOT
    text: str

    def line(self) -> str:
        return f"{ICONS[self.status]} {self.text}"


def _int(value) -> int:
    text = re.sub(r"[^\d]", "", str(value))
    return int(text) if text else 0


def parse_items(text: str) -> list[ItemGroup]:
    """"1 of Scythe of vitur, Twisted bow, Tumeken's shadow; Infernal cape" → two item groups."""
    groups = []
    for part in str(text).split(";"):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+)\s+of\s*:?\s*(.+)$", part, re.IGNORECASE)
        need, rest = (int(m.group(1)), m.group(2)) if m else (1, part)
        options = tuple(o.strip() for o in rest.split(",") if o.strip())
        if options:
            groups.append(ItemGroup(min(need, len(options)), options))
    return groups


def parse_kc(text: str) -> dict[str, int]:
    """"Theatre of Blood: 50; Chambers of Xeric: Challenge Mode: 50" → {boss: kill count} (the number is after the
    last colon, so boss names may have colons)."""
    kc = {}
    for part in str(text).split(";"):
        name, _, number = part.strip().rpartition(":")
        if name.strip() and _int(number):
            kc[name.strip()] = _int(number)
    return kc


def parse_ranks(rows: list[dict]) -> list[Rank]:
    """The Ranks tab, low to high (column order). Columns: order, rank, pvm_min, community_min, total_level_min,
    ca_tier, kc, items, automatic (yes/no), discord_role_id, icon."""
    ranks = []
    for r in rows:
        name = str(r.get("rank", "")).strip()
        if not name:
            continue
        tier = normalize(str(r.get("ca_tier", ""))).replace(" ", "")
        role = _int(r.get("discord_role_id", ""))
        ranks.append(Rank(order=float(r.get("order") or 0), name=name, pvm=_int(r.get("pvm_min")),
                          community=_int(r.get("community_min")), total_level=_int(r.get("total_level_min")),
                          ca_tier=tier if tier in CA_TIERS else "", kc=parse_kc(r.get("kc", "")),
                          items=parse_items(r.get("items", "")),
                          automatic=normalize(str(r.get("automatic", ""))) in ("yes", "y", "true", "1", "x"),
                          role_id=role or None, icon=str(r.get("icon", "")).strip()))
    return sorted(ranks, key=lambda k: k.order)


def find_rank(ranks: list[Rank], name: str) -> Rank | None:
    """The rank with this name (ignoring case; a close spelling is fine), or None."""
    wanted = normalize(name)
    by_name = {normalize(r.name): r for r in ranks}
    if wanted in by_name:
        return by_name[wanted]
    close = difflib.get_close_matches(wanted, list(by_name), n=1, cutoff=0.8)
    return by_name[close[0]] if close else None


def hand_rank(name: str) -> str | None:
    """The hand rank (as written in HAND_RANKS) with this name, ignoring case; None for other ranks."""
    return next((r for r in HAND_RANKS if normalize(r) == normalize(name)), None)


def current_rank(ranks: list[Rank], member: dict) -> Rank | None:
    """The member's rank from the Members tab (empty = Recruit); None for a hand rank (Staff, …) or an unknown rank
    name."""
    name = str(member.get("rank", "")).strip() or DEFAULT_RANK
    if hand_rank(name):
        return None
    return next((r for r in ranks if normalize(r.name) == normalize(name)), None)


def above(ranks: list[Rank], rank: Rank) -> list[Rank]:
    return [r for r in ranks if r.order > rank.order]


def below_the_ranks(member: dict) -> bool:
    """A member with a hand rank below the Ranks tab (LOW_HAND_RANKS, e.g. a rank that marks
    inactive members): they can request any rank like a normal rank-up, as if they're below the lowest rank; the
    automatic ranks aren't given to them by themselves (they request those too)."""
    name = normalize(str(member.get("rank", "")))
    return bool(name) and name in {normalize(r) for r in naming.LOW_HAND_RANKS}


def ranks_above(ranks: list[Rank], member: dict) -> list[Rank] | None:
    """The ranks this member can rank up to: those above their rank, every rank for a member below the Ranks tab
    (LOW_HAND_RANKS), None when their rank isn't part of the rank-up system (Staff, Leader, an unknown name)."""
    if below_the_ranks(member):
        return list(ranks)
    now = current_rank(ranks, member)
    return None if now is None else above(ranks, now)


def given_automatically(rank: Rank, member: dict) -> bool:
    """True when the bot gives this rank to this member by itself (so it isn't requested): an automatic rank on
    points only, and not for a member below the Ranks tab (they request it)."""
    return rank.automatic and not needs_hiscores(rank) and not below_the_ranks(member)


def reached_by_points(ranks: list[Rank], pvm: float, community: float) -> list[Rank]:
    """The ranks whose PvM and Community minimums these points reach."""
    return [r for r in ranks if pvm >= r.pvm and community >= r.community]


def hiscores_only(rank: Rank) -> bool:
    """True when everything a rank adds besides points can be read from the hiscores (total level, kill counts,
    Infernal cape, Dizana's quiver): such a rank can be given automatically (Captain)."""
    return not rank.ca_tier and all(all(normalize(o) in HISCORE_ITEMS for o in g.options) for g in rank.items)


def needs_hiscores(rank: Rank) -> bool:
    return bool(rank.total_level or rank.kc or rank.items)


def own_met(rank: Rank, total_level: int | None, activities: dict[str, int] | None) -> bool:
    """Whether the hiscores show what this rank adds itself (the ranks below are already held)."""
    if not needs_hiscores(rank):
        return True
    if total_level is None and rank.total_level or activities is None and (rank.kc or rank.items):
        return False
    if rank.total_level and total_level < rank.total_level:
        return False
    if any(max(activities.get(boss, 0), 0) < count for boss, count in rank.kc.items()):
        return False
    return all(sum(_proven(o, activities) for o in g.options) >= g.need for g in rank.items)


def automatic_rankup(ranks: list[Rank], member: dict, pvm: float, community: float,
                     total_level: int | None = None, activities: dict[str, int] | None = None,
                     ) -> tuple[Rank | None, bool]:
    """(the automatic rank the bot gives now or None, whether the hiscores are needed to go further). Only active
    members (not Staff), only through consecutive automatic ranks above their rank: Corporal and Sergeant on
    points; Captain only for a Lieutenant, whose Combat Achievements Staff already checked, when the
    hiscores show the total level. Call again with the hiscores when the second value is True."""
    if member.get("status") != "active":
        return None, False
    now = current_rank(ranks, member)
    if now is None:
        return None, False
    best = None
    for rank in above(ranks, now):
        if not rank.automatic or not hiscores_only(rank) or pvm < rank.pvm or community < rank.community:
            break
        if needs_hiscores(rank) and total_level is None and activities is None:
            return best, True
        if not own_met(rank, total_level, activities):
            break
        best = rank
    return best, False


@dataclass
class Requirements:
    """Everything a rank needs, including the ranks below it (incremental)."""
    rank: Rank
    pvm: int
    community: int
    total_level: int
    ca_tier: str
    kc: dict[str, int]
    items: list[ItemGroup]


def requirements_for(ranks: list[Rank], target: Rank) -> Requirements:
    below = [r for r in ranks if r.order <= target.order]
    kc: dict[str, int] = {}
    items: list[ItemGroup] = []
    for r in below:
        for boss, count in r.kc.items():
            kc[boss] = max(kc.get(boss, 0), count)
        items += [g for g in r.items if g not in items]
    tiers = [r.ca_tier for r in below if r.ca_tier]
    return Requirements(target, target.pvm, target.community, max((r.total_level for r in below), default=0),
                        max(tiers, key=CA_TIERS.index) if tiers else "", kc, items)


def check(req: Requirements, pvm: float, community: float, total_level: int | None,
          activities: dict[str, int] | None) -> list[Check]:
    """Each requirement: met (✅), not met (❌) or to be shown on a screenshot (📸). total_level / activities are
    None when the hiscores weren't reachable: those requirements are then left to Staff (📸)."""
    checks = [Check(OK if pvm >= req.pvm else MISSING, f"{req.pvm:,} PvM points (has {pvm:g})"),
              Check(OK if community >= req.community else MISSING,
                    f"{req.community:,} Community points (has {community:g})")]
    if req.total_level:
        if total_level is None:
            checks.append(Check(SCREENSHOT, f"{req.total_level:,} total level (hiscores not reachable)"))
        else:
            checks.append(Check(OK if total_level >= req.total_level else MISSING,
                                f"{req.total_level:,} total level (has {total_level:,})"))
    if req.ca_tier:
        checks.append(Check(SCREENSHOT, f"{req.ca_tier.capitalize()} Combat Achievements"))
    for boss, count in req.kc.items():
        if activities is None:
            checks.append(Check(SCREENSHOT, f"{count} {boss} kc (hiscores not reachable)"))
        else:
            has = max(activities.get(boss, 0), 0)
            checks.append(Check(OK if has >= count else MISSING, f"{count} {boss} kc (has {has})"))
    for group in req.items:
        proven = [o for o in group.options if _proven(o, activities)]
        provable = activities is not None and all(normalize(o) in HISCORE_ITEMS for o in group.options)
        if len(proven) >= group.need:
            checks.append(Check(OK, f"{group.text()} ({', '.join(proven)}: on the hiscores)"))
        elif provable:
            checks.append(Check(MISSING, f"{group.text()} (not on the hiscores)"))
        else:
            checks.append(Check(SCREENSHOT, group.text()))
    return checks


def _proven(item: str, activities: dict[str, int] | None) -> bool:
    boss = HISCORE_ITEMS.get(normalize(item))
    return bool(boss and activities and activities.get(boss, 0) >= 1)


def rank_differences(members: list[dict], ranks: list[Rank], discord_ranks: dict[str, str | None],
                     wom_roles: dict[str, str], wom_rank_roles: dict[str, str] | None = None,
                     ignored_roles: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Active members whose rank differs between the sheet, Discord and Wise Old Man: a line per member.
    discord_ranks: discord id -> the rank whose Discord role they have (None: no rank role; a missing id: Discord
    roles aren't set up, not compared). wom_roles: in-game name (normalized) -> WOM role. wom_rank_roles: WOM role
    (normalized) -> the rank it stands for (WOM_RANK_ROLES in .env, e.g. administrator -> Staff); other roles count
    by their own name. Hand ranks have no Discord rank role, so for them only the sheet and WOM are compared: Staff
    and the hand ranks above it only when wom_rank_roles has a WOM role for them, the hand ranks below the Ranks tab
    always (their WOM role has the same name)."""
    n = normalize
    by_role = {n(role): rank for role, rank in (naming.WOM_RANK_ROLES if wom_rank_roles is None
                                                else wom_rank_roles).items()}
    lines = []
    for row in members:
        sheet = str(row.get("rank", "")).strip() or DEFAULT_RANK
        if row.get("status") != "active":
            continue
        if (n(sheet) in {n(r) for r in naming.HIGH_HAND_RANKS}
                and n(sheet) not in {n(r) for r in by_role.values()}):
            continue  # Staff or a hand rank above it without a WOM role in WOM_RANK_ROLES: not compared
        seen = {"sheet": sheet}
        compared = {n(sheet)}
        if row.get("discord_id") in discord_ranks and not hand_rank(sheet):
            seen["Discord"] = discord_ranks[row["discord_id"]] or "no rank role"
            compared.add(n(seen["Discord"]))
        # a special in-game icon (event winner, inactivity marker): their WOM role isn't a rank
        ignored = {n(r) for r in ignored_roles}
        if n(row.get("rsn", "")) in wom_roles and n(wom_roles[n(row["rsn"])] or "") not in ignored:
            role = wom_roles[n(row["rsn"])] or "no role"
            rank = by_role.get(n(role))
            seen["WOM"] = f"{role} ({rank})" if rank else role
            compared.add(n(rank or role))
        if len(compared) > 1:
            seen_text = ", ".join(f"{k} {v}" for k, v in seen.items())
            lines.append(f"{row.get('rsn')} (<@{row['discord_id']}>): {seen_text}")
    return lines


def with_icon(ranks: list[Rank], name: str) -> str:
    """"<icon> Captain" when the Ranks tab has an icon for the rank, else just the name."""
    rank = next((r for r in ranks if normalize(r.name) == normalize(name)), None)
    return f"{rank.icon} {name}" if rank and rank.icon else name


def monthly_rankups(history: list[dict], ranks: list[Rank], month: str) -> list[str]:
    """For the monthly congratulations: "• <@id> name: <icon> Sergeant → <icon> General" per member who
    ranked up in this month (YYYY-MM), from their first old rank to their last new rank; Staff and downward changes
    are left out."""
    order = {normalize(r.name): r.order for r in ranks}
    first: dict[str, dict] = {}
    last: dict[str, dict] = {}
    for row in history:
        if not str(row.get("date", "")).startswith(month) or not row.get("discord_id"):
            continue
        first.setdefault(row["discord_id"], row)
        last[row["discord_id"]] = row
    lines = []
    for member, row in last.items():
        old, new = first[member].get("from_rank", ""), row.get("to_rank", "")
        if normalize(new) not in order or order[normalize(new)] <= order.get(normalize(old), 0):
            continue
        old, new = with_icon(ranks, old or DEFAULT_RANK), with_icon(ranks, new)
        lines.append(f"• <@{member}> {row.get('rsn')}: {old} → **{new}**")
    return lines


REQUIREMENTS_TITLE = "Rank requirements"


def requirements_fields(ranks: list[Rank]) -> list[tuple[str, str]]:
    """The pinned "Rank requirements" message in the rank-up channel: (rank, what it adds)
    for every rank above the lowest, lowest first. A rank also needs everything of the ranks below it."""
    fields = []
    for rank in sorted(ranks, key=lambda r: r.order)[1:]:
        lines = [f"• {part}" for part in own_requirements(rank)]
        if rank.automatic and not needs_hiscores(rank):
            lines.append("*Given automatically when your points reach it.*")
        elif rank.automatic:  # e.g. Captain: only from the rank below, once the hiscores show it
            lines.append("*Given automatically from the rank below when your points and the hiscores reach it.*")
        fields.append((rank.name, ((rank.icon + " ") if rank.icon else "") + "\n".join(lines)))
    return [(name, value[:1024]) for name, value in fields[:25]]


def own_requirements(rank: Rank) -> list[str]:
    """What this rank adds itself (for the monthly reminder, which lists every rank)."""
    parts = [f"{rank.pvm:,} PvM + {rank.community:,} Community points"]
    if rank.total_level:
        parts.append(f"{rank.total_level:,} total level")
    if rank.ca_tier:
        parts.append(f"{rank.ca_tier.capitalize()} Combat Achievements")
    parts += [f"{count} {boss} kc" for boss, count in rank.kc.items()]
    parts += [g.text() for g in rank.items]
    return parts
