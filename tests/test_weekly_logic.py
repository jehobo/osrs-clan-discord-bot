from datetime import date, datetime, timezone

import pytest

from clanbot import weekly_logic as wl

UTC = timezone.utc
NOV4 = date(2026, 11, 4)  # a Wednesday (UK winter time: 11:30 UK = 11:30 UTC)


def utc(*args):
    return datetime(*args, tzinfo=UTC)


def test_week_starts_at_the_wednesday_update_uk_time():
    assert wl.week_of(utc(2026, 11, 4, 11, 29)) == date(2026, 10, 28)
    assert wl.week_of(utc(2026, 11, 4, 11, 30)) == NOV4
    assert wl.week_of(utc(2026, 11, 10, 23, 0)) == NOV4
    assert wl.week_of(utc(2026, 11, 11, 11, 30)) == date(2026, 11, 11)
    # summer time: 11:30 UK is 10:30 UTC
    assert wl.week_of(utc(2026, 7, 1, 10, 29)) == date(2026, 6, 24)
    assert wl.week_of(utc(2026, 7, 1, 10, 30)) == date(2026, 7, 1)
    assert wl.end_of(date(2026, 3, 25)).astimezone(UTC) == utc(2026, 4, 1, 10, 30)  # clocks change on 29 March


def test_dates_from_the_sheet():
    assert wl.parse_date("2026-11-04") == wl.parse_date("4-11-2026") == wl.parse_date("04/11/2026") == NOV4
    assert wl.parse_date("31-02-2026") is None and wl.parse_date("next week") is None


def test_rotation_goes_round():
    rows = [{"order": "2", "skill": "agility", "xp_threshold": "300.000"},
            {"order": "1", "skill": "Woodcutting", "xp_threshold": 1000000},
            {"order": "3", "skill": "Sailing", "xp_threshold": "840000"},  # the newest skill (2025)
            {"order": "4", "skill": "Fishing", "xp_threshold": ""},        # no threshold: skipped
            {"order": "5", "skill": "Fletch", "xp_threshold": "5"}]        # not a skill: skipped
    rotation = wl.parse_rotation(rows)
    assert [(s.skill, s.threshold) for s in rotation] == [("Woodcutting", 1000000), ("Agility", 300000),
                                                          ("Sailing", 840000)]
    assert rotation[2].metric == "sailing"
    assert wl.next_skill(rotation, None).skill == "Woodcutting"
    assert wl.next_skill(rotation, "woodcutting").skill == "Agility"
    assert wl.next_skill(rotation, "Agility").skill == "Sailing"
    assert wl.next_skill(rotation, "Sailing").skill == "Woodcutting"  # wraps around
    assert wl.next_skill(rotation, "Mining").skill == "Woodcutting"  # removed from the rotation: start over
    assert rotation[1].metric == "agility"


MEMBERS = [{"discord_id": "1", "rsn": "zezima", "aliases": "old zez", "status": "active"},
           {"discord_id": "2", "rsn": "iron ingrid", "aliases": "", "status": "trial"},
           {"discord_id": "3", "rsn": "gone guy", "aliases": "", "status": "left"}]


def test_sotw_winners():
    gains = [("Old Zez", 1_200_000), ("iron_ingrid", 999_999), ("Gone Guy", 2_000_000), ("Stranger", 1_500_000)]
    winners, unknown, inactive = wl.sotw_winners(gains, MEMBERS, 1_000_000)
    assert [(r["rsn"], xp) for r, xp in winners] == [("zezima", 1_200_000)]
    assert unknown == [("Stranger", 1_500_000)] and inactive == [("Gone Guy", 2_000_000)]


WEEKS = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "Nex", "password": "Zaros would be proud"},
                        {"week_start": "11-11-2026", "bosses": "Vorkath; Zulrah", "password": "Antivenom"},
                        {"week_start": "", "bosses": "Nobody", "password": "x"}])
DROPS = wl.parse_drops([{"boss": "Nex", "item": "Zaryte vambraces", "points": "100"},
                        {"boss": "Nex", "item": "Nihil horn", "points": 70},
                        {"boss": "Vorkath", "item": "Draconic visage", "points": 100},
                        {"boss": "Zulrah", "item": "Tanzanite fang", "points": "50"},
                        {"boss": "Zulrah", "item": "Magma mutagen", "points": ""}])


def test_weeks_and_drops_from_the_sheet():
    assert set(WEEKS) == {NOV4, date(2026, 11, 11)} and WEEKS[date(2026, 11, 11)].bosses == ["Vorkath", "Zulrah"]
    assert [d.item for d in wl.drops_of(WEEKS[date(2026, 11, 11)], DROPS)] == ["Draconic visage", "Tanzanite fang"]


def test_drop_matching_allows_small_mistakes():
    nex = wl.drops_of(WEEKS[NOV4], DROPS)
    assert wl.match_drop("zaryte vambraces", nex) == (DROPS[0], True)
    assert wl.match_drop("Zaryte vambrace", nex) == (DROPS[0], False)  # close spelling: Staff see "probably"
    assert wl.match_drop("Twisted bow", nex) is None


def test_choose_week_including_late_drops():
    week, drop, exact, late = wl.choose_week("Nihil horn", utc(2026, 11, 6, 20, 0), WEEKS, DROPS)
    assert (week.week, drop.points, exact, late) == (NOV4, 70, True, False)
    # drops must be in before the week ends; after Wednesday 11:30 a Nex drop doesn't count
    # for the Nex week any more but for the running Vorkath week, where Staff choose the drop
    week, drop, _, late = wl.choose_week("Nihil horn", utc(2026, 11, 11, 11, 29), WEEKS, DROPS)
    assert (week.week, drop.points, late) == (NOV4, 70, False)
    week, drop, _, late = wl.choose_week("Nihil horn", utc(2026, 11, 11, 11, 31), WEEKS, DROPS)
    assert (week.week, drop, late) == (date(2026, 11, 11), None, False)
    week, _, _, late = wl.choose_week("Draconic visage", utc(2026, 11, 12, 9, 0), WEEKS, DROPS)
    assert (week.week, late) == (date(2026, 11, 11), False)
    with pytest.raises(LookupError, match="no Boss of the Week"):
        wl.choose_week("Nihil horn", utc(2026, 11, 1, 9, 0), WEEKS, DROPS)


THRESHOLDS = wl.parse_thresholds([{"botw_points": 300, "pvm": 40, "community": 40},
                                  {"botw_points": "150", "pvm": "20", "community": "20"},
                                  {"botw_points": 170, "pvm": 30, "community": 30}])


def test_thresholds_only_the_highest_counts():
    assert wl.reward_for(149, THRESHOLDS) is None
    assert wl.reward_for(150, THRESHOLDS) == wl.Threshold(150, 20, 20)
    assert wl.reward_for(299, THRESHOLDS) == wl.Threshold(170, 30, 30)
    assert wl.reward_for(1000, THRESHOLDS) == wl.Threshold(300, 40, 40)
    assert wl.team_points(70) == 35 and wl.team_points(25) == 13


def test_tally_per_week():
    entries = [{"week_start": "2026-11-04", "discord_id": "1", "botw_points": "100"},
               {"week_start": "2026-11-04", "discord_id": "1", "botw_points": 50},
               {"week_start": "2026-11-04", "discord_id": "2", "botw_points": "50"},
               {"week_start": "2026-11-11", "discord_id": "1", "botw_points": "100"}]
    assert wl.tally(entries, NOV4) == {"1": 150, "2": 50}


def steps(now, done=(), botw=()):
    return wl.due_steps(now, set(done), set(botw))


def test_schedule_of_a_week():
    mon = utc(2026, 11, 2, 11, 30)
    assert steps(mon) == [("remind_botw_1", NOV4)]  # BoTW not set up a day before the announcement
    assert steps(mon, botw={NOV4}) == []
    tue_morning = utc(2026, 11, 3, 9, 30)
    assert steps(tue_morning, done={(NOV4, "remind_botw_1")}) == [("remind_botw_2", NOV4)]
    tue = utc(2026, 11, 3, 11, 30)  # one day before: the announcement and the Discord event
    assert steps(tue, done={(NOV4, "remind_botw_1"), (NOV4, "remind_botw_2")}) == [("announce", NOV4)]
    assert steps(tue, done={(NOV4, "announce")}, botw={NOV4}) == []
    wed_update = utc(2026, 11, 4, 11, 31)
    assert steps(wed_update, done={(NOV4, "announce")}, botw={NOV4}) == [("start", NOV4)]
    # the bot was offline: the start still happens (with the announcement), but not days later
    assert steps(utc(2026, 11, 4, 17, 0), botw={NOV4}) == [("start", NOV4)]
    assert steps(utc(2026, 11, 4, 17, 31), botw={NOV4}) == []
    started = {(NOV4, "announce"), (NOV4, "start")}
    assert steps(utc(2026, 11, 11, 11, 10), started, {NOV4})[-1] == ("sotw_update", NOV4)
    done = started | {(NOV4, "sotw_update")}
    # BoTW is paid out as soon as the week ends (no late drops); SoTW at 12:30
    assert ("botw_finish", NOV4) in steps(utc(2026, 11, 11, 11, 31), done, {NOV4})
    after = steps(utc(2026, 11, 11, 12, 30), done, {NOV4})
    assert ("sotw_finish", NOV4) in after and ("botw_finish", NOV4) in after
    assert ("botw_finish", NOV4) not in steps(utc(2026, 11, 12, 11, 30), done | {(NOV4, "botw_finish")}, {NOV4})


def test_skills_ahead_follow_the_rotation():
    rotation = [wl.RotationSkill(1, "Woodcutting", 1), wl.RotationSkill(2, "Agility", 1),
                wl.RotationSkill(3, "Fishing", 1)]
    weeks = [NOV4 + i * wl.WEEK for i in range(5)]
    skills = wl.skills_ahead(rotation, None, weeks, {NOV4: "Agility"})  # 4 Nov was announced with Agility
    assert [skills[w].skill for w in weeks] == ["Agility", "Fishing", "Woodcutting", "Agility", "Fishing"]


def test_numbers_from_the_sheet():
    assert wl._number("1.000.000") == 1_000_000 and wl._number("250,000") == 250_000
    assert wl._number("1,5") == 1.5 and wl._number("") is None and wl._number(40) == 40


def test_drop_lines_form():
    drops, problems = wl.parse_drop_lines("Zaryte vambraces: 100\n- Nihil horn = 70\nAncient hilt 50 points\n\n"
                                          "Torva full helm (damaged) - 70\nno points here\nnihil horn: 5")
    assert drops == [("Zaryte vambraces", 100), ("Nihil horn", 70), ("Ancient hilt", 50),
                     ("Torva full helm (damaged)", 70)]
    assert problems == ["no points here", "nihil horn: 5 (listed twice)"]


def test_drop_aliases_count_as_the_drop():
    drops = wl.parse_drops([{"boss": "General Graardor", "item": "Any bandos piece", "points": 190,
                             "aliases": "Bandos chestplate; Bandos tassets;Bandos boots"},
                            {"boss": "General Graardor", "item": "Godsword shard", "points": 145,
                             "aliases": "Godsword shard 1; Godsword shard 2; Godsword shard 3"},
                            {"boss": "General Graardor", "item": "Bandos hilt", "points": 335, "aliases": ""}])
    assert drops[0].aliases == ("Bandos chestplate", "Bandos tassets", "Bandos boots") and drops[2].aliases == ()
    assert wl.match_drop("bandos tassets", drops) == (drops[0], True)
    assert wl.match_drop("Godsword shard 2", drops) == (drops[1], True)
    assert wl.match_drop("Bandos tasset", drops) == (drops[0], False)  # close spelling of an alias
    assert wl.guess_drop("tassets from graardor", drops)[0] == drops[0]
    assert wl.match_drop("Bandos hilt", drops) == (drops[2], True)


def test_shared_drops_go_to_the_named_boss_or_the_first():
    drops = [wl.Drop("General Graardor", "Godsword shard", 145), wl.Drop("Commander Zilyana", "Godsword shard", 145),
             wl.Drop("K'ril Tsutsaroth", "Godsword shard", 145)]
    assert wl.match_drop("Godsword shard", drops) == (None, True)  # no boss named: no suggestion, Staff choose
    assert wl.guess_drop("godsword shard", drops) == (None, True)
    assert wl.match_drop("Godsword shards", drops) == (None, True)  # close spelling, no boss: no suggestion
    assert wl.guess_drop("gs shard", drops)[0] is None
    assert wl.match_drop("Godsword shard (Zilyana)", drops)[0].boss == "Commander Zilyana"
    assert wl.guess_drop("godsword shard from k'ril", drops)[0].boss == "K'ril Tsutsaroth"


def test_weekly_score_line():
    ts = [wl.Threshold(300, 30, 30), wl.Threshold(150, 20, 20)]
    assert wl.score_line("zez", 100, ts) == "zez: **100** BoTW points this week · next threshold 150 (50 to go)"
    assert wl.score_line("zez", 190, ts) == ("zez: **190** BoTW points this week · reaches 150 (20 PvM + 20 Community)"
                                              " · next threshold 300 (110 to go)")
    assert wl.score_line("zez", 300, ts).endswith("highest threshold reached 🎉")


def test_week_helpers_for_the_staff_commands():
    tue = utc(2026, 11, 10, 18, 0)  # Tuesday: the week of 4 Nov runs, 11 Nov is next
    assert wl.upcoming_week(tue) == date(2026, 11, 11)
    labels = wl.week_choices(tue, 3)
    assert labels[0] == ("Wed 4 Nov 2026 (running now)", NOV4) and labels[1][0] == "Wed 11 Nov 2026 (next week)"
    weeks = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "Nex", "password": ""}])
    assert wl.password_week(tue, weeks) == NOV4  # the running week started without a password
    weeks = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "Nex", "password": "pw"}])
    assert wl.password_week(tue, weeks) == date(2026, 11, 11)


def test_boss_names_from_staff():
    known = ["General Graardor", "Commander Zilyana", "Kree'arra", "K'ril Tsutsaroth", "Nex", "Vorkath"]
    bosses, problems = wl.resolve_bosses("graardor; zilyana, kreearra\nkril\nnex\nNex", known)
    assert bosses == ["General Graardor", "Commander Zilyana", "Kree'arra", "K'ril Tsutsaroth", "Nex"] and not problems
    bosses, problems = wl.resolve_bosses("Zulrah", known)
    assert bosses == [] and problems[0].startswith("Zulrah: not in BoTW Drops")


def test_no_botw_and_set_up_later():
    weeks = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "No Boss of the Week"},
                            {"week_start": "2026-11-11", "bosses": ""},           # not decided yet
                            {"week_start": "2026-11-18", "bosses": "Chambers of Xeric"}])
    assert set(weeks) == {NOV4, date(2026, 11, 18)} and weeks[NOV4].bosses == []
    with pytest.raises(LookupError):  # "No Boss of the Week": a drop can't count for it
        wl.choose_week("Twisted bow", utc(2026, 11, 6, 12), weeks, [])
    tue = utc(2026, 11, 17, 19, 0)
    announced = {date(2026, 11, 18): "skill=Prayer;botw=later"}
    assert wl.botw_set_later(tue, set(), announced, weeks) == [date(2026, 11, 18)]
    assert wl.botw_set_later(tue, {(date(2026, 11, 18), "botw_late")}, announced, weeks) == []  # posted once
    assert wl.botw_set_later(tue, set(), {date(2026, 11, 18): "skill=Prayer;botw=yes"}, weeks) == []
    assert wl.botw_set_later(utc(2026, 11, 25, 13, 0), set(), announced, weeks) == []  # the week is over


def test_results_wait_for_both_payouts():
    """The combined results only once SoTW and BoTW are both handed out."""
    later = utc(2026, 11, 11, 13, 0)
    base = {(NOV4, "start")}
    assert ("results", NOV4) not in steps(later, base | {(NOV4, "sotw_finish")}, {NOV4})  # BoTW reviews still open
    assert ("results", NOV4) in steps(later, base | {(NOV4, "sotw_finish"), (NOV4, "botw_finish")}, {NOV4})
    assert ("results", NOV4) in steps(later, base | {(NOV4, "sotw_finish")}, set())  # no BoTW that week
    assert ("results", NOV4) not in steps(later, base | {(NOV4, "sotw_finish"), (NOV4, "botw_finish"),
                                                         (NOV4, "results")}, {NOV4})


def test_wise_old_man_metrics_of_the_bosses():
    assert wl.botw_metrics(["The Fractured Archive"]) == wl.botw_metrics(["fractured archive"]) == [
        "the_fractured_archive"]
    assert wl.botw_metrics(["K'ril Tsutsaroth", "Kree'arra"]) == ["kril_tsutsaroth", "kreearra"]
    assert wl.botw_metrics(["Barrows", "Moons of Peril"]) == ["barrows_chests", "lunar_chests"]
    assert wl.botw_metrics(["Theatre of Blood"]) == ["theatre_of_blood", "theatre_of_blood_hard_mode"]
