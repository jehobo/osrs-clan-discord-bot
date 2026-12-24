"""Point submission rules that don't need Discord: reading the
forms, GP and kill counts, finding the people involved and calculating the points. points.py calls this for
every submission post; it is kept apart from Discord so the tests can check the rules directly."""
import difflib
import math
import re
from dataclasses import dataclass, field

from . import weekly_logic as wl
from .combat_achievements import KILL_COUNT, TIERS
from .names import normalize

LOOT, KIT_DUST, CA, LEARNER = "loot", "kit-dust", "ca", "learner"  # the four kinds of form
BOTW = "botw"                        # Boss of the Week drops (weekly score, turned into points after the week)
PVM, COMMUNITY = "PvM", "Community"  # the two kinds of points
BOTW_POINTS = "BoTW"                 # the weekly Boss of the Week score (not clan points itself)

# form fields of the four templates members fill in:
# key -> label as it starts a line (case-insensitive, markdown and "=" ignored)
LOOT_FIELDS = {
    "boss": r"boss attended",
    "loot": r"loot\(?s?\)? received",
    "receiver": r"in game name of who received( the)? drop",
    "split": r"name of members that received split",
    "sold": r"item sold for",
    "split_gp": r"split per team member",
    "screenshot": r"screenshot",
}
KIT_FIELDS = {
    "boss": r"boss attended",
    "item": r"kit/dust acquired",
    "receiver": r"who received loot",
    "present": r"name of members present",
    "screenshot": r"screenshot( proof)?",
}
CA_FIELDS = {
    "achievement": r"(?:combat )?achievement acquired",
    "tier": r"achievement tier",
    "present": r"name of members present",
    "screenshot": r"screenshot( proof)?",
}
LEARNER_FIELDS = {
    "raid": r"boss/raids\??",
    "teachers": r"who is teaching\??",
    "learners": r"name of learner\(?s\)?\??",
    "kc": r"starting (&|and) ending kill ?count\??",
    "screenshot": r"screenshot",
    "botw": r"amount of total learners",  # dropped: read so it doesn't end up in another field
}
BOTW_FIELDS = {  # Boss of the Week
    "loot": r"loot",
    "receiver": r"recipient",
    "present": r"in attendance",
    "screenshot": r"screenshot( proof)?",
}

# the templates as members copy them (also in docs/discord/clan-points-info.md); sent back when a post doesn't
# follow its template
TEMPLATES = {
    LOOT: """Boss attended:
Loot(s) received:
In game name of who received drop:
Name of members that received split (excluding receiver):
Item sold for:
Split per team member:
Screenshot:""",
    KIT_DUST: """Boss Attended:
Kit/Dust Acquired:
Who Received Loot:
Name of Members Present:
Screenshot Proof:""",
    CA: """Combat Achievement Acquired:
Achievement Tier (Elite, Master, GM):
Name of Members Present:
Screenshot Proof:""",
    LEARNER: """Boss/raids?:
Who is teaching?:
Name of learner(s)?:
Starting & ending Killcount?:
Screenshot(confirmation from learner):""",
    BOTW: """Loot:
Recipient:
In attendance:
Screenshot:""",
}
def thread_name(kind: str, submitter: str, day: str) -> str:
    """The name of the feedback thread on a submission post: the channel's kind, who posted it
    and the date, e.g. "Loot · Iron Ingrid · 2026-11-08" (Discord allows 100 characters)."""
    return " · ".join(part for part in (kind, submitter.strip(), day) if part)[:100]


TEMPLATE_NAMES = {LOOT: "Loot", KIT_DUST: "Kit/Dust", CA: "Combat Achievement", LEARNER: "Learner",
                  BOTW: "Boss of the Week", "rank": "Rank-up request"}
# the rank-up request form (ranks.py), here so the pinned forms and the copy buttons have every form
RANK_TEMPLATE = "Rank requested: \nScreenshots: (attach them to this post)"

# used when the Point Rules / Learner Caps tabs don't have a value (the tabs win)
DEFAULT_RULES = {
    "gp_per_point": 1_000_000, "round_up_from": 0.5, "loot_receiver_cap": 200, "loot_split_cap": 30,
    "kit_dust_points": 25, "ca_elite_points": 4, "ca_master_points": 5, "ca_gm_points": 6,
    "learner_points_per_raid": 5,
}
DEFAULT_CAPS = {"toa": 20, "cox": 20, "tob": 50, "tfa": 25, "cm cox": 10, "hm tob": 10}
RAID_NAMES = {"toa": "ToA", "cox": "CoX", "tob": "ToB", "tfa": "TFA", "cm cox": "CM CoX", "hm tob": "HM ToB"}
# hiscores entries whose kill counts add up to the raid's kc (checked against the hiscores 2026-12-16)
HISCORE_RAIDS = {"toa": ["Tombs of Amascut", "Tombs of Amascut: Expert Mode"], "cox": ["Chambers of Xeric"],
                 "tob": ["Theatre of Blood"], "tfa": ["The Fractured Archive"],
                 "cm cox": ["Chambers of Xeric: Challenge Mode"],
                 "hm tob": ["Theatre of Blood: Hard Mode"]}

SELF_WORDS = {"me", "myself", "i", "self"}  # words in a form that mean the submitter
MENTION = re.compile(r"<@!?(\d+)>")  # a Discord @mention as it appears in the message text


class EarlyStop(Exception):
    """The submission can't be processed; the message tells the member what to fix."""


class WrongTemplate(EarlyStop):
    """The post doesn't follow its template (a field is missing, or the form isn't recognised): it is denied
    automatically and the member gets the template(s) to post again. `forms` = which templates to send."""

    def __init__(self, message: str, forms: list[str] | None = None):
        super().__init__(message)
        self.forms = forms or []


class AutoDeny(Exception):
    """The submission is denied without Staff (e.g. a kill-count combat achievement); the message says why."""


# ---------- reading the form ----------

LABEL_SIMILARITY = 0.8  # how close a mistyped label must be to the template's label to still count


def _label_key(label: str) -> str:
    """A label reduced for comparing: lower case, no "(...)", only letters and digits, single spaces."""
    label = re.sub(r"\([^)]*\)", " ", label.lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", label).split())


def _template_labels(fields: dict[str, str]) -> dict[str, str]:
    """field key -> its label as written in the templates (reduced), for recognising mistyped labels."""
    found = {}
    for template in TEMPLATES.values():
        for line in template.splitlines():
            for key, pattern in fields.items():
                if key not in found and re.match(rf"(?:{pattern})", line, re.IGNORECASE):
                    found[key] = _label_key(line.split(":")[0])
    return found


def parse_form(text: str, fields: dict[str, str]) -> dict[str, str]:
    """Field values of a filled-in template. A value may continue on the next lines until the next label.
    Small mistakes are allowed: capitals, extra or missing spaces, markdown, a dash or '='
    instead of the colon, and a mistyped label (e.g. "Boss atended:") that is close enough to the template's."""
    # label (any amount of spaces between its words), optional "(...)" like "(excluding receiver)", optional
    # colon / dash / '=', then the value
    labels = [(key, re.compile(r"^[\s>*_`~|#-]*(?:" + pattern.replace(" ", r"\s*") + r")\s*(?:\([^)]*\))?"
                               r"[\s*_`~]*[:=\-–]?[\s*_`~]*(?P<value>.*)$", re.IGNORECASE))
              for key, pattern in fields.items()]
    known = _template_labels(fields)
    values: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if re.fullmatch(r"[\s=*_`~-]*", line) or re.search(r"={3,}", line):
            continue  # empty lines and "=====Form=====" headers
        key, value = _match_label(line, labels, known, values)
        if key:
            current = key
            values[key] = [value]
        elif current:
            values[current].append(line.strip())
    return {k: "\n".join(v for v in vs if v).strip() for k, vs in values.items()}


def _match_label(line: str, labels, known: dict[str, str], found: dict) -> tuple[str | None, str]:
    """(field key, value) when the line starts with a field's label, else (None, "")."""
    for key, regex in labels:
        m = regex.match(line)
        if m:
            return key, m.group("value").strip()
    # a mistyped label: only before a colon, '=' or ' - ', and only for a field not found yet
    parts = re.split(r"\s*(?::|=|\s[-–]\s)\s*", line, maxsplit=1)
    if len(parts) == 2 and len(parts[0]) <= 80:
        label, value = parts
        typed = _label_key(label)
        scores = [(difflib.SequenceMatcher(None, typed, wanted).ratio(), key)
                  for key, wanted in known.items() if key not in found]
        if scores and max(scores)[0] >= LABEL_SIMILARITY:
            return max(scores)[1], value.strip(" *_`~")
    return None, ""


# the forms each submission channel accepts (the community channel has two)
FIELDS_BY_CHANNEL = {LOOT: [LOOT_FIELDS], "community": [KIT_FIELDS, CA_FIELDS], LEARNER: [LEARNER_FIELDS],
                     BOTW: [BOTW_FIELDS]}


def has_form_fields(text: str, kind: str) -> bool:
    """True when the post contains at least two fields of a template of this channel (else it's chat or a
    screenshot posted on its own). Screenshot labels don't count."""
    for fields in FIELDS_BY_CHANNEL[kind]:
        found = {k for k in parse_form(text, fields) if k != "screenshot"}
        if len(found) >= 2:
            return True
    return False


def community_form(text: str) -> str:
    """Which community form this is, by its fields: 'Kit/Dust Acquired' or '(Combat) Achievement Acquired'
    (read like any field, so small mistakes in the label are allowed)."""
    if "item" in parse_form(text, KIT_FIELDS):
        return KIT_DUST
    if "achievement" in parse_form(text, CA_FIELDS):
        return CA
    raise WrongTemplate("I don't recognise this form: it has no **Kit/Dust Acquired** or **Combat Achievement "
                        "Acquired** field.", [KIT_DUST, CA])


def parse_gp(text: str) -> int | None:
    """84.6m, 84,6m, 84,600,000, 84600k, 1.2b, 85 m gp -> GP. None if unreadable."""
    t = text.lower().replace(" ", "").replace("gp", "").replace("coins", "")
    m = re.fullmatch(r"(\d+(?:[.,]\d+)*)([kmb]?)", t)
    if not m:
        return None
    number, suffix = m.groups()
    if suffix:
        # one separator with 1-2 decimals is a decimal point (84.6m, 84,6m); otherwise thousands (1,000k)
        if re.fullmatch(r"\d+[.,]\d{1,2}", number):
            value = float(number.replace(",", "."))
        else:
            value = float(number.replace(",", "").replace(".", ""))
        return round(value * {"k": 1e3, "m": 1e6, "b": 1e9}[suffix])
    return int(number.replace(",", "").replace(".", ""))


def gp_to_points(gp: int, rules: dict) -> int:
    """1 point per 1m GP; a fraction of rules['round_up_from'] or more rounds up (2.49m -> 2, 2.5m -> 3)."""
    millions = gp / rules["gp_per_point"]
    whole = math.floor(millions)
    return whole + (1 if millions - whole >= rules["round_up_from"] - 1e-9 else 0)


def parse_tier(text: str) -> str | None:
    """CA tier on the form -> "elite", "master" or "gm"; None for tiers that don't give points."""
    t = normalize(text)
    if t in ("gm", "grandmaster", "grand master"):
        return "gm"
    return t if t in ("elite", "master") else None


def parse_kc(text: str) -> tuple[int, int] | None:
    """(start kc, end kc) from e.g. "45 - 55": the first two numbers in the text."""
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    return (numbers[0], numbers[1]) if len(numbers) >= 2 else None


def learner_cap(raid: str, caps: dict[str, int]) -> tuple[str, int] | None:
    """(raid name, kc cap) for the raid in the text; challenge/hard modes first."""
    t = normalize(raid)
    patterns = [
        ("cm cox", r"\bcm\b|challenge mode|\bcox ?cm\b"), ("hm tob", r"\bhm\b|hard mode|\bhmt\b"),
        ("toa", r"\btoa\b|tombs|amascut"), ("cox", r"\bcox\b|chambers|raids ?1\b|olm"),
        ("tob", r"\btob\b|theatre|theater|raids ?2\b|verzik"), ("tfa", r"\btfa\b|fractured|\barchive\b"),
    ]
    for name, pattern in patterns:
        if re.search(pattern, t) and name in caps:
            return name, caps[name]
    return None


# ---------- finding the people in a form ----------

@dataclass
class Person:
    """A registered clan member named in a submission."""
    discord_id: str
    rsn: str
    how: str  # how the bot found them: mention, "me", name


@dataclass
class People:
    """Everyone named in one field of a form, sorted into who gets points and who doesn't (and why)."""
    found: list[Person] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)      # text that isn't a registered member
    not_counted: list[str] = field(default_factory=list)    # registered, but not active/trial


ACTIVE = {"active", "trial"}


def find_people(text: str, members: list[dict[str, str]], submitter_id: str) -> People:
    """Mentions, "me" and names (RSN, old RSN or Discord name), separated by commas, new lines, "and" or "&".
    Only active and trial members get points."""
    by_id = {r.get("discord_id"): r for r in members}
    people = People()
    seen: set[str] = set()

    def add(row, how):
        # each member only once, even if named twice (e.g. a mention and their name)
        if row["discord_id"] in seen:
            return
        seen.add(row["discord_id"])
        if row.get("status") in ACTIVE:
            people.found.append(Person(row["discord_id"], row.get("rsn", ""), how))
        else:
            people.not_counted.append(f"{row.get('rsn') or row['discord_id']} ({row.get('status') or 'no status'})")

    for discord_id in MENTION.findall(text):
        row = by_id.get(discord_id)
        if row:
            add(row, "mention")
        else:
            people.not_found.append(f"<@{discord_id}>")
    # then the rest of the text (mentions removed), split into separate names
    rest = MENTION.sub(",", text)
    for part in re.split(r"[,;\n&+/]|\band\b", rest, flags=re.I):
        name = part.strip().strip("*_`@").strip()
        if not name or name in ("-", "n/a", "none", "na", "x"):
            continue
        if normalize(name) in SELF_WORDS:
            row = by_id.get(submitter_id)
            if row:
                add(row, "me")
            else:
                people.not_found.append(name)
            continue
        row = find_member(name, members)
        if row:
            add(row, "name")
        else:
            people.not_found.append(name)
    return people


def find_member(name: str, members: list[dict[str, str]]) -> dict[str, str] | None:
    """The Members row whose RSN, Discord name, old RSN (aliases) or alt account is this name, any status. An
    alt's drop counts for its owner: points go to the Discord account."""
    wanted = normalize(name)
    for row in members:
        names = [row.get("rsn", ""), row.get("discord_name", "")] + row.get("aliases", "").split(";")
        names += row.get("alts", "").split(";")
        if any(n.strip() and normalize(n) == wanted for n in names):
            return row
    return None


def find_one(text: str, members, submitter_id: str, what: str) -> Person:
    """Exactly one person (the drop receiver); early stop if not found."""
    if not text.strip():
        raise EarlyStop(f"**{what}** is empty.")
    people = find_people(text, members, submitter_id)
    if people.found:
        return people.found[0]
    if people.not_counted:
        raise EarlyStop(f"**{what}**: {people.not_counted[0]} is not an active clan member.")
    raise EarlyStop(f"**{what}**: I can't find `{text.strip()}` among the clan members. Use a mention, "
                    "`me`, or the exact in-game name.")


# ---------- calculating the points per form ----------

@dataclass
class Award:
    """One person who gets points, and in which role (the role decides how many)."""
    person: Person
    role: str  # receiver, split, member, teacher


@dataclass
class Calculation:
    """The bot's result for one submission: who gets how many points, plus notes; shown to Staff for review."""
    form: str
    point_type: str
    summary: str                     # one line for Staff, e.g. "Twisted bow · sold 84.6m · split 21.2m"
    awards: list[Award]
    amounts: dict[str, int]          # points per role
    notes: list[str] = field(default_factory=list)   # extra info for Staff (not counted, caps, ...)
    learners: list[str] = field(default_factory=list)  # learner RSNs, to check their kc on the hiscores
    raid: str = ""
    kc_end: int = 0
    item: str = ""                   # loot: item text (GE price check); CA: the achievement (Wiki check)
    sold: int = 0
    tier: str = ""                   # combat achievement: elite, master or gm, for the Wiki check
    week: str = ""                   # Boss of the Week: the week (its first Wednesday) the drop counts for
    wrote: str = ""                  # loot and BoTW: the Loot field exactly as the member wrote it


def need(values: dict[str, str], key: str, label: str) -> str:
    """A field that must be filled in. Missing from the post: the template wasn't followed (automatic deny);
    there but empty: early stop (the member edits the post)."""
    if key not in values:
        raise WrongTemplate(f"The field **{label}** is missing.")
    value = values[key].strip()
    if not value:
        raise EarlyStop(f"**{label}** is empty.")
    return value


def calc_loot(text, members, submitter_id, rules) -> Calculation:
    """Loot form (PvM points): the drop receiver gets points for the sold price, each split member for the
    split, both up to their cap. The receiver doesn't also count as a split member."""
    v = parse_form(text, LOOT_FIELDS)
    boss = need(v, "boss", "Boss attended")
    loot = need(v, "loot", "Loot(s) received")
    receiver = find_one(need(v, "receiver", "In game name of who received drop"), members, submitter_id,
                        "In game name of who received drop")
    sold_text = need(v, "sold", "Item sold for")
    split_text = need(v, "split_gp", "Split per team member")
    sold, split_gp = parse_gp(sold_text), parse_gp(split_text)
    if sold is None:
        raise EarlyStop(f"**Item sold for**: I can't read `{sold_text}`. Use e.g. `84.6m`, `84600k` or `84,600,000`.")
    if split_gp is None:
        raise EarlyStop(f"**Split per team member**: I can't read `{split_text}`. Use e.g. `21.2m`.")
    people = find_people(need(v, "split", "Name of members that received split"), members, submitter_id)
    splitters = [p for p in people.found if p.discord_id != receiver.discord_id]
    if not splitters:
        raise EarlyStop("Loot must be split between 2 or more clan members: tag the members that received a split.")
    calc = Calculation(LOOT, PVM, f"{boss} · {loot} · sold {sold_text} · split {split_text}",
                       [Award(receiver, "receiver")] + [Award(p, "split") for p in splitters],
                       {"receiver": min(gp_to_points(sold, rules), rules["loot_receiver_cap"]),
                        "split": min(gp_to_points(split_gp, rules), rules["loot_split_cap"])},
                       item=loot, sold=sold, wrote=loot)
    if gp_to_points(sold, rules) > rules["loot_receiver_cap"]:
        calc.notes.append(f"Receiver capped at {rules['loot_receiver_cap']}.")
    if gp_to_points(split_gp, rules) > rules["loot_split_cap"]:
        calc.notes.append(f"Split capped at {rules['loot_split_cap']}.")
    # the splits together shouldn't be more than the sold price (5% leeway for rounding)
    if sold and split_gp * (len(splitters) + 1) > sold * 1.05:
        calc.notes.append("⚠️ Split × members is more than the sold price.")
    add_people_notes(calc, people)
    return calc


def with_submitter(people: People, members, submitter_id: str):
    """Community forms: the submitter is always included (once)."""
    if submitter_id not in {p.discord_id for p in people.found}:
        row = next((r for r in members if r.get("discord_id") == submitter_id), None)
        if row and row.get("status") in ACTIVE:
            people.found.insert(0, Person(submitter_id, row.get("rsn", ""), "submitter"))


def calc_kit_dust(text, members, submitter_id, rules) -> Calculation:
    """Kit/Dust form (Community points): the receiver, everyone present and the submitter get the same points."""
    v = parse_form(text, KIT_FIELDS)
    boss = need(v, "boss", "Boss Attended")
    item = need(v, "item", "Kit/Dust Acquired")
    receiver = find_one(need(v, "receiver", "Who Received Loot"), members, submitter_id, "Who Received Loot")
    people = find_people(v.get("present", ""), members, submitter_id)
    if receiver.discord_id not in {p.discord_id for p in people.found}:
        people.found.insert(0, receiver)
    with_submitter(people, members, submitter_id)
    calc = Calculation(KIT_DUST, COMMUNITY, f"{boss} · {item}", [Award(p, "member") for p in people.found],
                       {"member": rules["kit_dust_points"]})
    add_people_notes(calc, people)
    return calc


def calc_ca(text, members, submitter_id, rules) -> Calculation:
    """Combat Achievement form (Community points): everyone present and the submitter get the points of the
    tier on the form (Elite, Master or GM only)."""
    v = parse_form(text, CA_FIELDS)
    achievement = need(v, "achievement", "Combat Achievement Acquired")
    tier_text = need(v, "tier", "Achievement Tier")
    tier = parse_tier(tier_text)
    if tier is None:
        raise EarlyStop(f"**Achievement Tier**: `{tier_text}` doesn't give points. Only **Elite**, **Master** and "
                        "**GM** (Grandmaster) count.")
    people = find_people(v.get("present", ""), members, submitter_id)
    with_submitter(people, members, submitter_id)
    calc = Calculation(CA, COMMUNITY, f"{achievement} · {tier.upper() if tier == 'gm' else tier.title()}",
                       [Award(p, "member") for p in people.found], {"member": rules[f"ca_{tier}_points"]})
    calc.item = achievement  # checked against the Wiki's CA list afterwards (ca_notes)
    calc.tier = tier
    add_people_notes(calc, people)
    return calc


def ca_notes(title: str, tier: str, match) -> list[str]:
    """Check a CA submission against the Wiki's list (match = (CombatAchievement, exact?) or None).
    A kill-count CA found by its exact name is denied automatically (AutoDeny); everything else becomes a
    note for Staff: a close spelling, a tier that differs from the form, or a name that isn't in the list."""
    if match is None:
        return [f"⚠️ `{title}` isn't in the Wiki's combat achievement list: check the name. "
                "Kill-count CAs don't give points."]
    ca, exact = match
    if ca.type == KILL_COUNT:
        if exact:
            raise AutoDeny(f"**{ca.name}** is a kill-count combat achievement; those don't give points.")
        return [f"⚠️ Probably **{ca.name}** ({ca.tier}), a kill-count CA: those don't give points. Check it."]
    notes = [f"✅ Wiki: {ca.name} is a {ca.tier} {ca.type.lower()} CA." if exact
             else f"Probably **{ca.name}** on the Wiki ({ca.tier}, {ca.type.lower()})."]
    wiki_tier = TIERS.get(ca.tier)
    if wiki_tier != tier:
        form_tier = tier.upper() if tier == "gm" else tier.title()
        notes.append(f"⚠️ The Wiki lists it as **{ca.tier}**, the form says {form_tier}: "
                     "the points use the form's tier, change them if needed.")
    return notes


def calc_learner(text, members, submitter_id, rules, caps) -> Calculation:
    """Learner form (Community points): the teachers get points per raid the learner did, but only for the
    raids below the raid's kc cap (Learner Caps tab). The learners themselves get nothing."""
    v = parse_form(text, LEARNER_FIELDS)
    raid_text = need(v, "raid", "Boss/raids")
    raid = learner_cap(raid_text, caps)
    if raid is None:
        raise EarlyStop(f"**Boss/raids**: `{raid_text}` isn't a raid with learner points "
                        f"({', '.join(c.upper() if len(c) == 3 else c.title() for c in caps)}).")
    raid_name, cap = raid
    kc_text = need(v, "kc", "Starting & ending Killcount")
    kc = parse_kc(kc_text)
    if kc is None or kc[1] <= kc[0]:
        raise EarlyStop(f"**Starting & ending Killcount**: I can't read `{kc_text}`. Use e.g. `45 - 55`.")
    start, end = kc
    if start >= cap:
        raise EarlyStop(f"The learner already had {start} kc; learner points stop at {cap} kc for "
                        f"{RAID_NAMES.get(raid_name, raid_name)}.")
    raids = min(end, cap) - start
    # no learner named, or "me": the submitter is the learner
    learners_text = v.get("learners", "").strip()
    if not learners_text or normalize(learners_text) in SELF_WORDS:
        learners = People(found=[p for p in [_self(members, submitter_id)] if p])
    else:
        learners = find_people(learners_text, members, submitter_id)
    learner_ids = {p.discord_id for p in learners.found}
    teachers = find_people(v.get("teachers", ""), members, submitter_id)
    # a submitter who isn't a learner counts as a teacher; a learner never gets teacher points
    if submitter_id not in learner_ids:
        with_submitter(teachers, members, submitter_id)
    teachers.found = [p for p in teachers.found if p.discord_id not in learner_ids]
    if not teachers.found:
        raise EarlyStop("**Who is teaching?**: no clan member found as teacher.")
    learner_names = ", ".join(p.rsn for p in learners.found) or learners_text or "?"
    calc = Calculation(LEARNER, COMMUNITY, f"{RAID_NAMES.get(raid_name, raid_name)} · "
                       f"learner {learner_names} · kc {start} → {end}",
                       [Award(p, "teacher") for p in teachers.found],
                       {"teacher": raids * rules["learner_points_per_raid"]})
    calc.learners = [p.rsn for p in learners.found if p.rsn] + learners.not_found
    calc.raid, calc.kc_end = raid_name, end
    if end > cap:
        calc.notes.append(f"Only kc up to {cap} counts: {raids} of {end - start} raids.")
    add_people_notes(calc, teachers)
    for name in learners.not_found:
        calc.notes.append(f"Learner `{name}` is not a registered member.")
    return calc


# ---------- extra checks: notes for Staff ----------

def kc_note(learner: str, activities: dict[str, int] | None, raid: str, kc_end: int) -> str:
    """Staff note comparing the learner's kc on the hiscores with the end kc of the submission."""
    if activities is None:
        return f"Hiscores: `{learner}` not found, kc not checked."
    scores = [activities.get(name, -1) for name in HISCORE_RAIDS.get(raid, [])]
    kc = sum(s for s in scores if s > 0)
    label = RAID_NAMES.get(raid, raid)
    if kc >= kc_end:
        return f"✅ Hiscores: {learner} has {kc} {label} kc (end kc {kc_end})."
    return f"⚠️ Hiscores: {learner} has {kc} {label} kc, less than the end kc {kc_end} (the hiscores may lag)."


PLAUSIBLE = (0.7, 1.3)  # sold price may be 30% below or above the GE price (quick sells, price swings)


def price_note(sold: int, item: str, ge_price: int) -> str:
    """Staff note: is the sold price within a plausible range of the GE price? (never a stop)"""
    ratio = sold / ge_price if ge_price else 0
    text = f"GE price of {item}: ~{ge_price / 1e6:,.1f}m, sold for {sold / 1e6:,.1f}m"
    if PLAUSIBLE[0] <= ratio <= PLAUSIBLE[1]:
        return f"✅ {text}."
    return f"⚠️ {text}: {'much lower' if ratio < PLAUSIBLE[0] else 'much higher'} than the GE price, please check."


def _self(members, submitter_id) -> Person | None:
    """The submitter as a Person (any status), or None if they're not in the sheet."""
    row = next((r for r in members if r.get("discord_id") == submitter_id), None)
    return Person(submitter_id, row.get("rsn", ""), "me") if row else None


def add_people_notes(calc: Calculation, people: People):
    """Tell Staff which names got no points: not in the sheet, or not an active/trial member."""
    if people.not_found:
        calc.notes.append("Not registered, no points: " + ", ".join(people.not_found))
    if people.not_counted:
        calc.notes.append("Not active, no points: " + ", ".join(people.not_counted))


# (form, role) -> the "category" column of Point Submissions; role -> label shown to Staff and members
CATEGORY = {("loot", "receiver"): "loot-receiver", ("loot", "split"): "loot-split",
            ("kit-dust", "member"): "kit-dust", ("ca", "member"): "ca", ("learner", "teacher"): "learner",
            ("botw", "receiver"): "botw-receiver", ("botw", "team"): "botw-team"}
ROLE_LABELS = {"receiver": "Drop receiver", "split": "Per split member", "member": "Per member",
               "teacher": "Per teacher", "team": "Per team member"}


# ---------- Boss of the Week drops ----------

NO_DROP = "❓ choose the drop"  # summary of a BoTW review until Staff choose the drop


def calc_botw(text, members, submitter_id, posted, weeks, drops) -> Calculation:
    """A Boss of the Week drop: the recipient gets the drop's BoTW points from this week's
    drop list, everyone else in attendance half of them. `posted` (the post's time) decides the week; the
    password and date on the screenshot are checked by Staff."""
    v = parse_form(text, BOTW_FIELDS)
    item = need(v, "loot", "Loot")
    receiver = find_one(need(v, "receiver", "Recipient"), members, submitter_id, "Recipient")
    if "present" not in v:
        raise WrongTemplate("The field **In attendance** is missing.")
    try:
        week, drop, _, _ = wl.choose_week(item, posted, weeks, drops)  # an inexact guess or a late post: no note
    except LookupError as e:
        raise EarlyStop(str(e)) from e
    people = find_people(v.get("present", ""), members, submitter_id)
    team = [p for p in people.found if p.discord_id != receiver.discord_id]
    awards = [Award(receiver, "receiver")] + [Award(p, "team") for p in team]
    points = drop.points if drop else 0  # no drop recognised: 0 until Staff choose it on the review
    amounts = {"receiver": points}
    if team:
        amounts["team"] = wl.team_points(points)
    # no drop recognised (or a drop of several bosses with none named): what the member wrote, so Staff see it
    # in the review's first line
    summary = (f"{drop.boss} · {drop.item}" if drop
               else f"{', '.join(week.bosses)} · {NO_DROP} (written: \"{item[:80]}\")")
    calc = Calculation(BOTW, BOTW_POINTS, summary, awards, amounts, item=drop.item if drop else "",
                       week=week.week.isoformat(), wrote=item)
    # only what Staff must act on: the week, its password and the bot's guess of the drop aren't shown (Staff see
    # the drop in the review's first line and can choose another one in the list)
    if drop is None:
        calc.notes.append("❓ No drop on this week's list matches: choose it in the list below, or deny.")
    add_people_notes(calc, people)
    return calc


# ---------- points added or removed by Staff (/clan-staff points add / remove) ----------

# every value the "category" column of Point Submissions may hold: its dropdown in the sheet;
# "event" and "migration" are for rows Staff type by hand
POINT_CATEGORIES = ["loot-receiver", "loot-split", "kit-dust", "ca", "learner", "botw", "sotw", "event", "bonus",
                    "removal", "migration"]
STAFF_CATEGORIES = {True: "bonus", False: "removal"}  # the "category" column (sheet design, section 9)
STAFF_SOURCE = "Staff command"                                  # the "source" column (no post to link to)


def staff_entry(member: dict[str, str], point_type: str, amount: int, add: bool, reason: str, staff_id: int,
                date: str) -> dict:
    """The Point Submissions row for points Staff add or remove by hand; removed points are a negative amount,
    so the totals in the Points tab go down by that much."""
    if point_type not in (PVM, COMMUNITY):
        raise ValueError(f"Unknown point type: {point_type}")
    if amount <= 0:
        raise ValueError("The amount must be more than 0.")
    return {"date": date, "discord_id": member["discord_id"], "rsn": member.get("rsn", ""), "type": point_type,
            "amount": amount if add else -amount, "category": STAFF_CATEGORIES[add], "reason": reason.strip(),
            "source": STAFF_SOURCE, "staff_id": str(staff_id)}
