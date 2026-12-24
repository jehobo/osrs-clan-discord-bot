"""Skill of the Week and Boss of the Week rules that don't need Discord
: the weekly cycle around the OSRS game update, the
skill rotation, the BoTW drop lists and thresholds, who wins what, and which weekly step is due. weekly.py does
the Discord, sheet, WOM and calendar side; keeping this apart lets the tests check the rules and the schedule
without any of those."""
import difflib
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .names import normalize

UK = ZoneInfo("Europe/London")  # the game update time is UK time (summer and winter time)
UPDATE_TIME = time(11, 30)      # the weekly OSRS game update on Wednesday: the week starts and ends here
ANNOUNCE_BEFORE = timedelta(days=1)         # announcement and Discord event one day before (Tue 11:30 UK)
REMIND_BEFORE = timedelta(days=1)           # Staff reminder one day before the announcement (Mon 11:30 UK)
SECOND_REMINDER_BEFORE = timedelta(hours=2)  # and once more two hours before the announcement (Tue 09:30 UK)
CALENDAR_WEEKS = 5                          # the clan agenda shows the coming 5 weeks
BOTW_ENTRIES_KEPT = timedelta(weeks=4)      # BoTW Entries of a week are deleted 4 weeks after it ended;
                                            # the leaderboard keeps the points per member and week
WEEK = timedelta(days=7)
START_WINDOW = timedelta(hours=6)          # a week is only started this long after 11:30 (bot was offline)
SOTW_UPDATE_BEFORE = timedelta(minutes=20)  # ask WOM to update everyone 20 min before the end (11:10 UK)
SOTW_PAYOUT_AFTER = timedelta(hours=1)     # hand out SoTW at 12:30 UK, after the update and the logouts
LATE_SUBMISSIONS = timedelta(0)  # BoTW drops must be posted before the week ends (Wed 11:30 UK)
CATCH_UP_WEEKS = 2                         # finished weeks the bot still pays out if it was offline

# the 24 skills, as Wise Old Man names them in lower case (its competition "metric")
SKILLS = ["Attack", "Defence", "Strength", "Hitpoints", "Ranged", "Prayer", "Magic", "Cooking", "Woodcutting",
          "Fletching", "Fishing", "Firemaking", "Crafting", "Smithing", "Mining", "Herblore", "Agility", "Thieving",
          "Slayer", "Farming", "Runecrafting", "Hunter", "Construction", "Sailing"]  # Sailing: WOM metric "sailing"


# ---------- the weekly cycle ----------

def week_of(moment: datetime) -> date:
    """The week a moment belongs to, named by its first day: the Wednesday of the 11:30 UK update it started at."""
    local = moment.astimezone(UK)
    wednesday = local.date() - timedelta(days=(local.weekday() - 2) % 7)
    if local < start_of(wednesday):
        wednesday -= WEEK
    return wednesday


def start_of(week: date) -> datetime:
    return datetime.combine(week, UPDATE_TIME, tzinfo=UK)


def end_of(week: date) -> datetime:
    return start_of(week + WEEK)


def announce_at(week: date) -> datetime:
    """One day before the week starts: Tuesday 11:30 UK."""
    return datetime.combine(week - ANNOUNCE_BEFORE, UPDATE_TIME, tzinfo=UK)


def reminder_at(week: date) -> datetime:
    """One day before the announcement: Staff are pinged if the week's Boss of the Week isn't set up."""
    return datetime.combine(week - ANNOUNCE_BEFORE - REMIND_BEFORE, UPDATE_TIME, tzinfo=UK)


def parse_date(text) -> date | None:
    """A date from the sheet: 2026-11-04, or as a sheet with another locale shows it (4-11-2026, 04/11/2026)."""
    text = str(text).strip()
    for pattern, order in ((r"(\d{4})-(\d{1,2})-(\d{1,2})", "ymd"), (r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "dmy")):
        m = re.fullmatch(pattern, text)
        if m:
            a, b, c = (int(x) for x in m.groups())
            try:
                return date(a, b, c) if order == "ymd" else date(c, b, a)
            except ValueError:
                return None
    return None


# ---------- Skill of the Week ----------

@dataclass(frozen=True)
class RotationSkill:
    order: int
    skill: str        # e.g. "Woodcutting"
    threshold: int    # XP to gain in the week for the reward
    icon: str = ""    # the in-game rank (skill icon) the week's winner gets, column icon_rank

    @property
    def metric(self) -> str:
        """The Wise Old Man name of the skill."""
        return self.skill.lower()


def parse_rotation(rows: list[dict]) -> list[RotationSkill]:
    """The SoTW Rotation tab, in rotation order; rows with an unknown skill or no threshold are skipped."""
    known = {s.lower(): s for s in SKILLS}
    rotation = []
    for row in rows:
        skill = known.get(str(row.get("skill", "")).strip().lower())
        order, threshold = _number(row.get("order")), _number(row.get("xp_threshold"))
        if skill and order is not None and threshold:
            rotation.append(RotationSkill(int(order), skill, int(threshold), str(row.get("icon_rank", "")).strip()))
    return sorted(rotation, key=lambda s: s.order)


def next_skill(rotation: list[RotationSkill], previous: str | None) -> RotationSkill | None:
    """The skill after last week's in the fixed rotation (the first one when there was none); wraps around."""
    if not rotation:
        return None
    names = [s.skill.lower() for s in rotation]
    if previous and previous.lower() in names:
        return rotation[(names.index(previous.lower()) + 1) % len(rotation)]
    return rotation[0]


def skills_ahead(rotation: list[RotationSkill], previous: str | None, weeks: list[date],
                 announced: dict[date, str]) -> dict[date, RotationSkill]:
    """The skill of each coming week, as the bot will pick them: an announced week keeps its skill, the others
    follow the rotation from there (for the clan agenda, which shows weeks ahead)."""
    by_name = {s.skill.lower(): s for s in rotation}
    skills = {}
    for week in sorted(weeks):
        skill = by_name.get(announced[week].lower()) if announced.get(week) else next_skill(rotation, previous)
        if skill:
            skills[week] = skill
            previous = skill.skill
    return skills


def sotw_winners(gains: list[tuple[str, int]], members: list[dict[str, str]], threshold: int):
    """Who reached the XP threshold: (winners [(member row, xp)], unknown [(name, xp)], not active [(name, xp)]).
    WOM names are matched to the Members tab by in-game name or old names."""
    by_name = {}
    for row in members:
        for name in [row.get("rsn", "")] + row.get("aliases", "").split(";"):
            if name.strip():
                by_name.setdefault(normalize(name), row)
    winners, unknown, inactive = [], [], []
    for name, gained in sorted(gains, key=lambda g: -g[1]):
        if gained < threshold:
            continue
        row = by_name.get(normalize(name))
        if row is None:
            unknown.append((name, gained))
        elif row.get("status") not in ("active", "trial"):
            inactive.append((name, gained))
        else:
            winners.append((row, gained))
    return winners, unknown, inactive


def top_scorers(scored: list[tuple[object, float]]) -> list[object]:
    """The week's winner(s): everyone with the highest score (several on a tie); none for an empty list. The caller
    only passes members who reached the threshold."""
    if not scored:
        return []
    best = max(score for _, score in scored)
    return [who for who, score in scored if score == best]


def winners_info(winners: list[dict]) -> str:
    """The Weekly Log text of a week's winners: "discord_id:rsn;..." (read back by parse_winners)."""
    return ";".join(f"{w.get('discord_id', '')}:{w.get('rsn', '')}" for w in winners)


def parse_winners(info: str) -> list[tuple[str, str]]:
    """(discord id, in-game name) per winner from winners_info's text."""
    pairs = [part.partition(":") for part in str(info or "").split(";") if part.strip()]
    return [(did.strip(), rsn.strip()) for did, _, rsn in pairs]


def icon_swap_lines(event: str, winners: list[tuple[str, str]], previous: list[tuple[str, str, str]],
                    icon: str) -> list[str]:
    """The Staff message after a week: give the winner(s) the event's in-game icon and give the
    previous winner(s) their normal rank back. winners: (discord id, name); previous: (discord id, name, rank in
    the sheet). A previous winner who won again keeps an icon (for SoTW the new skill's icon)."""
    lines = []
    for did, rsn in winners:
        again = any(p[0] == did for p in previous)
        lines.append(f"**{rsn}** (<@{did}>) has won {event}: please change their rank in game to the **{icon}**"
                     + (" (won the previous one too)." if again else "."))
    if not winners:
        lines.append(f"Nobody won {event} (nobody reached the threshold).")
    winner_ids = {did for did, _ in winners}
    for did, rsn, rank in previous:
        if did not in winner_ids:
            lines.append(f"**{rsn}** (<@{did}>) won the previous {event.split(' (')[0]}: take the icon away and give "
                         f"them their normal rank **{rank}** back in game.")
    return lines


# ---------- Boss of the Week ----------

@dataclass(frozen=True)
class BotwWeek:
    week: date
    bosses: list[str]
    password: str


@dataclass(frozen=True)
class Drop:
    boss: str
    item: str
    points: int
    # other items that count as this drop ("Any bandos piece" = chestplate, tassets, boots), so
    # the list and the announcement stay short; BoTW Drops column `aliases`, separated by ';'
    aliases: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        """The drop's name and its aliases: what a member may write for it."""
        return (self.item,) + self.aliases

    @property
    def kc(self) -> int | None:
        """A KC reward instead of a drop: item "25 KC" gives its points once to everyone with at
        least 25 kills of the boss that week, counted by Wise Old Man; None for a normal drop."""
        m = re.fullmatch(r"(\d+)\s*kc", self.item, re.IGNORECASE)
        return int(m.group(1)) if m else None


@dataclass(frozen=True)
class Threshold:
    botw_points: int
    pvm: int
    community: int


# the bosses cell of a week Staff decided has no Boss of the Week; an empty or missing row means
# "not decided yet", and then the announcement says it follows later
NO_BOTW = "No Boss of the Week"


def no_botw(cell: str) -> bool:
    return normalize(str(cell or "")) == normalize(NO_BOTW)


def parse_weeks(rows: list[dict]) -> dict[date, BotwWeek]:
    """The BoTW Weeks tab: {first Wednesday: week}; bosses separated by ';' or ','. A week marked NO_BOTW is in it
    with no bosses (decided: no Boss of the Week); a row without bosses isn't (not decided yet)."""
    weeks = {}
    for row in rows:
        day = parse_date(row.get("week_start", ""))
        cell = str(row.get("bosses", ""))
        bosses = [] if no_botw(cell) else [b.strip() for b in re.split(r"[;,]", cell) if b.strip()]
        if day and (bosses or no_botw(cell)):
            weeks[day] = BotwWeek(day, bosses, str(row.get("password", "")).strip())
    return weeks


def botw_set_later(now: datetime, done: set[tuple[date, str]], announced: dict[date, str],
                   weeks: dict[date, BotwWeek]) -> list[date]:
    """Weeks announced before their Boss of the Week was set up (Weekly Log info "botw=later") whose bosses are in the
    sheet now: the bot posts the Boss of the Week then, once, until the week ends."""
    current = week_of(now)
    return [week for week in (current, current + WEEK)
            if "botw=later" in str(announced.get(week, "")).split(";") and weeks.get(week) and weeks[week].bosses
            and (week, "botw_late") not in done and now < end_of(week)]



def week_message(rows: list[dict], week: date) -> str:
    """Staff's own text for the week's announcement (BoTW Weeks, column message). A row may have only a
    message (no bosses: no Boss of the Week that week)."""
    for row in rows:
        if parse_date(row.get("week_start", "")) == week and str(row.get("message", "")).strip():
            return str(row["message"]).strip()
    return ""

def parse_drops(rows: list[dict]) -> list[Drop]:
    drops = []
    for row in rows:
        boss, item = str(row.get("boss", "")).strip(), str(row.get("item", "")).strip()
        points = _number(row.get("points"))
        aliases = tuple(a.strip() for a in str(row.get("aliases", "") or "").split(";") if a.strip())
        if boss and item and points:
            drops.append(Drop(boss, item, int(points), aliases))
    return drops


def parse_thresholds(rows: list[dict]) -> list[Threshold]:
    found = []
    for row in rows:
        values = [_number(row.get(k)) for k in ("botw_points", "pvm", "community")]
        if values[0]:
            found.append(Threshold(int(values[0]), int(values[1] or 0), int(values[2] or 0)))
    return sorted(found, key=lambda t: t.botw_points)


# bosses whose Wise Old Man metric isn't just their name, or whose kills are counted on more than one metric
WOM_METRICS = {
    "barrows": ["barrows_chests"], "moons of peril": ["lunar_chests"], "the nightmare": ["nightmare"],
    "royal titans": ["the_royal_titans"], "hueycoatl": ["the_hueycoatl"], "leviathan": ["the_leviathan"],
    "whisperer": ["the_whisperer"], "gauntlet": ["the_gauntlet"], "corrupted gauntlet": ["the_corrupted_gauntlet"],
    "fractured archive": ["the_fractured_archive"],
    "chambers of xeric": ["chambers_of_xeric", "chambers_of_xeric_challenge_mode"],
    "theatre of blood": ["theatre_of_blood", "theatre_of_blood_hard_mode"],
    "tombs of amascut": ["tombs_of_amascut", "tombs_of_amascut_expert"],
}


def botw_metrics(bosses: list[str]) -> list[str]:
    """The Wise Old Man metrics that count the kills of these bosses ("K'ril Tsutsaroth" → kril_tsutsaroth). A new
    boss follows its name; WOM refuses a name it doesn't know, and Staff are told then."""
    metrics = []
    for boss in bosses:
        name = re.sub(r"[^a-z0-9 ]", "", normalize(boss))
        metrics += WOM_METRICS.get(name) or [name.replace(" ", "_")]
    return list(dict.fromkeys(metrics))


def drops_of(week: BotwWeek, drops: list[Drop]) -> list[Drop]:
    """The drops members can submit in this week: those of its bosses (KC rewards aren't submitted)."""
    bosses = {normalize(b) for b in week.bosses}
    return [d for d in drops if normalize(d.boss) in bosses and d.kc is None]


def kc_rewards(week: BotwWeek, drops: list[Drop]) -> list[Drop]:
    """The KC rewards of this week's bosses."""
    bosses = {normalize(b) for b in week.bosses}
    return [d for d in drops if normalize(d.boss) in bosses and d.kc is not None]


def match_drop(text: str, drops: list[Drop]) -> tuple[Drop | None, bool] | None:
    """(drop, exact) for the item in the form; a close spelling is allowed but not exact. (None, True): the item is
    known, but several bosses drop it and the post names none of them, so Staff choose."""
    wanted = normalize(re.sub(r"\(.*?\)", " ", text))
    # a drop's aliases count like its name ("Bandos tassets" → Any bandos piece); several bosses may have the same
    # item (Godsword shard at every GWD boss): all of them are kept, in list order
    keys: dict[str, list[Drop]] = {}
    exact: dict[str, list[Drop]] = {}
    for d in drops:
        for n in d.names:
            keys.setdefault(normalize(re.sub(r"\(.*?\)", " ", n)), []).append(d)
            exact.setdefault(normalize(n), []).append(d)
    if normalize(text) in exact:
        return pick_boss(exact[normalize(text)], text), True
    if wanted in keys:
        return pick_boss(keys[wanted], text), True
    close = difflib.get_close_matches(wanted, list(keys), n=1, cutoff=0.8)
    if not close:
        return None
    drop = pick_boss(keys[close[0]], text)
    return (drop, False) if drop else (None, True)


def pick_boss(candidates: list[Drop], text: str) -> Drop | None:
    """One of the drops with the same name at different bosses: the boss the member named in
    the post (e.g. "Godsword shard from Zilyana"); None when they named none, so the bot suggests nothing and
    Staff pick the boss's list themselves."""
    if len({d.boss for d in candidates}) == 1:
        return candidates[0]
    words = set(re.findall(r"[a-z0-9']+", normalize(text)))
    named = [d for d in candidates if any(len(w) >= 4 and w in words for w in normalize(d.boss).split())]
    return named[0] if named else None


GUESS_MIN = 0.6  # how alike the member's words and a drop must be for the bot to pre-select that drop


def guess_drop(text: str, drops: list[Drop]) -> tuple[Drop | None, bool]:
    """(drop, exact) for what the member wrote; members rarely use the exact wording, so the bot also
    guesses from short forms and partial words ("vambs" → Zaryte vambraces, "nex hilt" → Ancient hilt). Staff
    confirm or change the guess on the review; (None, False) when nothing looks alike."""
    found = match_drop(text, drops)
    if found:
        return found
    scored = sorted(((_drop_score(text, d), i, d) for i, d in enumerate(drops)), key=lambda s: (-s[0], s[1]))
    if not scored or scored[0][0] < GUESS_MIN:
        return None, False
    # the same item at several bosses scores the same: only a boss named in the post decides
    top, name = scored[0][0], normalize(scored[0][2].item)
    best = [d for score, _, d in scored if score == top and normalize(d.item) == name]
    drop = pick_boss(best, text)
    return (drop, False) if drop else (None, True)


def _drop_score(text: str, drop: Drop) -> float:
    """0..1: how much the member's words look like this drop. Boss names in the text are ignored; a word counts
    when it shares its first 4 letters with a word of the drop (vambs / vambraces)."""
    boss_words = set(normalize(drop.boss).split())
    words = [w for w in re.findall(r"[a-z0-9']+", normalize(re.sub(r"\(.*?\)", " ", text)))
             if w not in boss_words]
    best = 0.0
    for name in drop.names:  # the drop's name and each alias; the best one counts
        item_words = re.findall(r"[a-z0-9']+", normalize(re.sub(r"\(.*?\)", " ", name)))
        if not words or not item_words:
            continue
        whole = difflib.SequenceMatcher(None, " ".join(words), " ".join(item_words)).ratio()
        matched = sum(1 for w in words if len(w) >= 3 and any(i[:4] == w[:4] for i in item_words if len(i) >= 3))
        by_words = 0.4 + 0.5 * matched / len(words) + 0.05 * matched / len(item_words) if matched else 0.0
        best = max(best, whole, by_words)
    return best


def choose_week(item: str, posted: datetime, weeks: dict[date, BotwWeek], drops: list[Drop]):
    """The BoTW week a drop counts for: (week, drop or None, exact, late). The running week first; during the
    first LATE_SUBMISSIONS after a week ended, a drop of the previous week still counts there (late). When no
    drop looks like the member's words, the drop is None and Staff choose it on the review. Raises LookupError
    with the reason for the member when there's no Boss of the Week running."""
    current, previous = week_of(posted), week_of(posted) - WEEK
    candidates = [(weeks.get(current), False)]
    if posted < start_of(current) + LATE_SUBMISSIONS:
        candidates.append((weeks.get(previous), True))
    candidates = [(w, late) for w, late in candidates if w and w.bosses]  # "No Boss of the Week" counts as none
    if not candidates:
        raise LookupError("There's no Boss of the Week running right now.")
    for week, late in candidates:
        drop, exact = guess_drop(item, drops_of(week, drops))
        if drop or exact:  # exact without a drop: known item, several bosses, none named: this week, Staff choose
            return week, drop, exact, late
    return candidates[0][0], None, False, candidates[0][1]


def team_points(points: int) -> int:
    """the others in the team get half of the drop's points (default: rounded up)."""
    return math.ceil(points / 2)


def reward_for(score: int, thresholds: list[Threshold]) -> Threshold | None:
    """The highest threshold a BoTW score reaches (only that one counts), or None."""
    reached = [t for t in thresholds if score >= t.botw_points]
    return reached[-1] if reached else None


def score_line(name: str, score: int, thresholds: list[Threshold]) -> str:
    """A member's BoTW score so far this week, for the thread after an approval, with what it
    reaches and the next threshold, e.g. "zezima: 190 BoTW points this week · reaches 150 (20/20) · next 300"."""
    ordered = sorted(thresholds, key=lambda t: t.botw_points)
    reached = reward_for(score, ordered)
    following = next((t for t in ordered if t.botw_points > score), None)
    parts = [f"{name}: **{score}** BoTW points this week"]
    if reached:
        parts.append(f"reaches {reached.botw_points} ({reached.pvm} PvM + {reached.community} Community)")
    parts.append(f"next threshold {following.botw_points} ({following.botw_points - score} to go)" if following
                 else "highest threshold reached 🎉")
    return " · ".join(parts) if ordered else parts[0]


def tally(entries: list[dict], week: date) -> dict[str, int]:
    """BoTW points per member (discord id) of one week, from the BoTW Entries rows."""
    scores: dict[str, int] = {}
    for row in entries:
        points = _number(row.get("botw_points"))
        if parse_date(row.get("week_start", "")) == week and points:
            member = str(row.get("discord_id", "")).strip()
            scores[member] = scores.get(member, 0) + int(points)
    return scores


# ---------- which step is due ----------

def due_steps(now: datetime, done: set[tuple[date, str]], botw_weeks: set[date]) -> list[tuple[str, date]]:
    """The weekly steps to run now, in order. `done` holds (week, step) pairs from the Weekly Log tab, so a step
    runs once even when the bot restarts. Steps: remind_botw_1/2 (BoTW not set up: Monday 11:30 and Tuesday
    09:30 UK), announce (Tuesday 11:30 UK, a day before),
    start (11:30 UK: password), sotw_update (11:10 UK on the last day), sotw_finish (12:30 UK after the week),
    botw_finish (after the late submissions; waits for every BoTW review)."""
    current = week_of(now)
    upcoming = current + WEEK
    steps = []
    # the coming week: reminders and the announcement
    if reminder_at(upcoming) <= now and upcoming not in botw_weeks and (upcoming, "remind_botw_1") not in done:
        steps.append(("remind_botw_1", upcoming))
    if announce_at(upcoming) - SECOND_REMINDER_BEFORE <= now < start_of(upcoming) \
            and upcoming not in botw_weeks and (upcoming, "remind_botw_2") not in done:
        steps.append(("remind_botw_2", upcoming))
    if announce_at(upcoming) <= now < start_of(upcoming) and (upcoming, "announce") not in done:
        steps.append(("announce", upcoming))
    # the running week: start it (late announcement included) and get WOM up to date before the end
    if now < start_of(current) + START_WINDOW and (current, "start") not in done:
        steps.append(("start", current))
    if end_of(current) - SOTW_UPDATE_BEFORE <= now and (current, "start") in done \
            and (current, "sotw_update") not in done:
        steps.append(("sotw_update", current))
    # finished weeks: pay out
    for back in range(1, CATCH_UP_WEEKS + 1):
        week = current - back * WEEK
        if (week, "start") in done and now >= end_of(week) + SOTW_PAYOUT_AFTER and (week, "sotw_finish") not in done:
            steps.append(("sotw_finish", week))
        if week in botw_weeks and now >= end_of(week) + LATE_SUBMISSIONS and (week, "botw_finish") not in done:
            steps.append(("botw_finish", week))
        # one results text for Staff to post in general chat (SoTW and BoTW, a divider in between), only once
        # all of it is known: the SoTW points are handed out (if there was one) and the BoTW points too (they wait
        # for every BoTW review)
        sotw_ready = (week, "start") not in done or (week, "sotw_finish") in done
        botw_ready = week not in botw_weeks or (week, "botw_finish") in done
        paid = (week, "sotw_finish") in done or (week, "botw_finish") in done
        if sotw_ready and botw_ready and paid and (week, "results") not in done:
            steps.append(("results", week))
    return steps


def _number(value) -> float | None:
    """A number from the sheet: 250000, "250.000", "250,000" or "1,5"; None when it isn't one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value or "").strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", text):  # thousands separators
        text = re.sub(r"[.,]", "", text)
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def parse_drop_lines(text: str) -> tuple[list[tuple[str, int]], list[str]]:
    """The /clan-staff botw drops form: one drop per line, "Zaryte vambraces: 100" (also "- 100", "= 100" or
    just "100" at the end). Returns ([(item, points)], [lines that couldn't be read])."""
    drops, problems, seen = [], [], set()
    for line in text.splitlines():
        line = line.strip().lstrip("•*- ").strip()
        if not line:
            continue
        m = re.fullmatch(r"(.+?)\s*[:=\-–]?\s*(\d+)\s*(?:points?|pts?)?", line, re.IGNORECASE)
        if not m or not m.group(1).strip(" :=-–"):
            problems.append(line)
            continue
        item = m.group(1).strip(" :=-–")
        if normalize(item) in seen:
            problems.append(f"{line} (listed twice)")
            continue
        seen.add(normalize(item))
        drops.append((item, int(m.group(2))))
    return drops, problems


RESULTS_LISTED = 30  # members listed by name in the results message; the rest are counted
RESULTS_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"  # between the Skill and the Boss of the Week results


def botw_results(bosses: str, week: date, ranked: list[tuple[str, str, int, "Threshold | None"]],
                 thresholds: list["Threshold"], points_command: str, kc: list[tuple[str, int]] = (),
                 link: str = "") -> tuple[str, str]:
    """The Boss of the Week results for general chat after the points are handed out: (title,
    text), posted as a normal message so the @mentions always show as names. ranked: (discord
    id, in-game name, BoTW points, reward or None) per participant, highest first. The
    winner(s): the top scorer(s) who reached a threshold; equal scores are all named. kc: (discord id, kills this
    week) from the Wise Old Man competition at link, most first."""
    title = f"⚔️ Boss of the Week results · {bosses} (week of {week.day} {week:%b})"
    winners = top_scorers([((did, rsn), score) for did, rsn, score, reward in ranked if reward is not None])
    if not winners:
        head = "Nobody reached a threshold this week. Better luck next week!"
    elif len(winners) == 1:
        head = f"🏆 **Winner: <@{winners[0][0]}> with {ranked[0][2]} BoTW points!** Congratulations!"
    else:
        names = ", ".join(f"<@{did}>" for did, rsn in winners)
        head = f"🏆 **Winners: {names} with {ranked[0][2]} BoTW points each!** Congratulations!"
    medals = {0: "🥇", 1: "🥈", 2: "🥉"}
    lines = []
    for place, (did, rsn, score, reward) in enumerate(ranked[:RESULTS_LISTED]):
        gets = f"{reward.pvm} PvM + {reward.community} Community" if reward else "below the lowest threshold"
        lines.append(f"{medals.get(place, '•')} <@{did}> · **{score}** → {gets}")
    if len(ranked) > RESULTS_LISTED:
        lines.append(f"… and {len(ranked) - RESULTS_LISTED} more")
    # no thresholds line; each member's reward is in the list
    kills = "\n".join(f"{medals[place]} <@{did}> · **{n:,} KC**" for place, (did, n) in enumerate(kc[:3]))
    text = (head + "\n\n**Results** (BoTW points → reward)\n" + ("\n".join(lines) or "Nobody took part.")
            + (f"\n\n**Most kills**\n{kills}" if kills else "")
            + (f"\n\n[Wise Old Man competition]({link})" if link else "")
            + f"\n\nThe points are in the clan sheet: check yours with `{points_command}`. "
              "Thanks to everyone who took part!")
    return title, text[:4000]


def sotw_results(skill: str, week: date, winners: list[tuple[str, str, int]], threshold: int, reward: int,
                 link: str, points_command: str) -> tuple[str, str]:
    """The Skill of the Week results for general chat after the points are handed out: (title,
    text). winners: (discord id, in-game name, XP gained) of everyone who reached the threshold, most XP first; the
    top one(s) win the week."""
    title = f"📈 Skill of the Week results · {skill} (week of {week.day} {week:%b})"
    if not winners:
        text = (f"Nobody gained the {threshold:,} XP needed this week. Better luck next week!\n\n"
                f"[Wise Old Man competition]({link})")
        return title, text
    top = top_scorers([((did, rsn), xp) for did, rsn, xp in winners])
    names = ", ".join(f"<@{did}>" for did, rsn in top)
    head = (f"🏆 **{'Winner' if len(top) == 1 else 'Winners'}: {names} with {winners[0][2]:,} {skill} XP!** "
            "Congratulations!")
    medals = {0: "🥇", 1: "🥈", 2: "🥉"}
    lines = [f"{medals.get(n, '•')} <@{did}> · **{xp:,} XP**" for n, (did, rsn, xp) in
             enumerate(winners[:RESULTS_LISTED])]
    if len(winners) > RESULTS_LISTED:
        lines.append(f"… and {len(winners) - RESULTS_LISTED} more")
    text = (head + f"\n\n**{len(winners)} member(s) gained at least {threshold:,} XP and get {reward} Community "
            f"points:**\n" + "\n".join(lines) + f"\n\n[Wise Old Man competition]({link}) · check your points with "
            f"`{points_command}`. Thanks to everyone who took part!")
    return title, text[:4000]


def split_message(text: str, limit: int = 2000) -> list[str]:
    """A long text as Discord messages of at most `limit` characters, split between lines (a single line that is too
    long is cut)."""
    parts, current = [], ""
    for line in text.splitlines():
        line = line[:limit]
        if current and len(current) + 1 + len(line) > limit:
            parts.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    return parts + ([current] if current else [])


# ---------- Staff commands for the BoTW Weeks tab ----------

def upcoming_week(now: datetime) -> date:
    """The next week to start (its first Wednesday): what /clan-staff botw week fills in by default."""
    return week_of(now) + WEEK


def week_choices(now: datetime, count: int = 6) -> list[tuple[str, date]]:
    """(label, week) for the week list of the commands: the running week and the next ones."""
    current = week_of(now)
    labels = {current: "running now", current + WEEK: "next week"}
    weeks = [current + i * WEEK for i in range(count)]
    return [(f"{w:%a} {w.day} {w:%b %Y}" + (f" ({labels[w]})" if w in labels else ""), w) for w in weeks]


def password_week(now: datetime, weeks: dict[date, "BotwWeek"]) -> date:
    """The week /clan-staff botw password sets by default: the running week while it has a Boss of the Week without
    a password (it started without one), else the upcoming week."""
    current = week_of(now)
    if current in weeks and weeks[current].bosses and not weeks[current].password:
        return current
    return current + WEEK


def resolve_bosses(text: str, known: list[str]) -> tuple[list[str], list[str]]:
    """The bosses Staff typed (separated by ';', ',' or new lines) as their exact names in BoTW Drops, allowing small
    spelling differences ("kril" → K'ril Tsutsaroth); (bosses, problems) with a line per name that isn't known."""
    def plain(name: str) -> str:  # "K'ril Tsutsaroth" and "kril tsutsaroth" alike
        return re.sub(r"[^a-z0-9 ]", "", normalize(name))
    by_key = {plain(b): b for b in known}
    found, problems = [], []
    for name in [n.strip() for n in re.split(r"[;,\n]", text) if n.strip()]:
        key = plain(name)
        match = by_key.get(key) or next((b for k, b in by_key.items() if key and (key in k.split() or
                                                                                    k.startswith(key))), None)
        if match is None:
            close = difflib.get_close_matches(key, list(by_key), n=1, cutoff=0.7)
            match = by_key[close[0]] if close else None
        if match is None:
            hint = difflib.get_close_matches(key, list(by_key), n=3, cutoff=0.4)
            problems.append(f"{name}: not in BoTW Drops" + (f" (did you mean {', '.join(by_key[h] for h in hint)}?)"
                                                           if hint else ""))
        elif match not in found:
            found.append(match)
    return found, problems
