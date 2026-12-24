from datetime import date

from clanbot.application_logic import (AppState, applicant_from_topic, applicant_topic,
                                            below_requirements, channel_name, combat_level, extract_rsn,
                                            ingame_step, ingame_task, rename_aliases, trial_channel_name, trial_end)

REQUIREMENTS = [("Combat", 120), ("Total", 1800), ("Magic", 99), ("Strength", 99), ("Ranged", 99),
                ("Defence", 90), ("Prayer", 77), ("Herblore", 78)]


def maxed(**overrides):
    levels = {s: 99 for s in ["Attack", "Defence", "Strength", "Hitpoints", "Ranged", "Prayer", "Magic", "Herblore"]}
    levels["Overall"] = 2277
    levels.update(overrides)
    return levels


def test_extract_rsn_from_filled_template():
    text = "Name (As appears in-game): Iron Man_2\n\nCombat Level: 120"
    assert extract_rsn(text) == ("Iron Man_2", None)


def test_extract_rsn_tolerates_markdown_and_case():
    assert extract_rsn("**name (as appears in-game):** `Zezima`")[0] == "Zezima"


def test_extract_rsn_missing_or_empty_line():
    assert extract_rsn("Combat Level: 120")[0] is None
    assert extract_rsn("Name (As appears in-game):\nCombat Level: 120")[0] is None


def test_extract_rsn_rejects_invalid_names():
    rsn, problem = extract_rsn("Name (As appears in-game): ThisNameIsWayTooLong")
    assert rsn is None and "not a valid" in problem


def test_rename_aliases():
    assert rename_aliases("", "Old Name", "New Name") == "old name"
    assert rename_aliases("Older; old name", "Old Name", "New Name") == "older; old name"
    # changing back to an old name: it leaves the aliases, the name they had joins them
    assert rename_aliases("Older; Old Name", "Newer", "older") == "old name; newer"


def test_combat_level():
    assert combat_level(maxed()) == 126
    assert combat_level({"Hitpoints": 10}) == 3  # a new account


def test_below_requirements():
    assert below_requirements(maxed(), REQUIREMENTS) == []
    assert below_requirements(maxed(Magic=94, Herblore=70), REQUIREMENTS) == ["Magic", "Herblore"]
    assert "Total" in below_requirements(maxed(Overall=1700), REQUIREMENTS)


def test_channel_name():
    assert channel_name("submitted", "Iron Man 2") == "submitted-iron-man-2"
    assert channel_name("open", "user.name!") == "open-username"


def test_trial_channel_name():
    end = trial_end(date(2026, 10, 30))
    assert end == date(2026, 11, 13)
    assert trial_channel_name("Iron Man 2", end) == "trial-iron-man-2-ends-2026-11-13"


def test_topic_round_trip():
    state = AppState(applicant=123456789012345678, status="trial", opened=date(2026, 10, 1), rsn="Iron Man",
                     decided=date(2026, 10, 3), trial_reminded=14)
    assert AppState.from_topic(state.to_topic()) == state


def test_url_round_trip():
    state = AppState(applicant=123456789012345678, status="info-needed", opened=date(2026, 10, 1), rsn="Iron Man_2",
                     warned=date(2026, 10, 6))
    assert AppState.from_url(state.to_url()) == state
    assert AppState.from_url("https://example.com/?applicant=1") is None
    assert AppState.from_url(None) is None


def test_topic_ignores_other_channels():
    assert AppState.from_topic("General chat") is None
    assert AppState.from_topic(None) is None


def test_applicant_topic_round_trip():
    assert applicant_from_topic(applicant_topic(123456789012345678)) == 123456789012345678
    assert applicant_from_topic("General chat") is None


def test_extending_a_trial():
    from datetime import date
    from clanbot import application_logic as al
    state = al.AppState(applicant=1, status=al.TRIAL, opened=date(2026, 11, 1), decided=date(2026, 11, 1))
    assert al.current_trial_end(state) == date(2026, 11, 15)  # a first trial: 2 weeks
    # extended from the current end, or from today when that end has passed
    assert al.extended_end(date(2026, 11, 15), date(2026, 11, 10), 14) == date(2026, 11, 29)
    assert al.extended_end(date(2026, 11, 15), date(2026, 11, 20), 7) == date(2026, 11, 27)
    state.trial_end = date(2026, 11, 29)
    assert al.current_trial_end(al.AppState.from_url(state.to_url())) == date(2026, 11, 29)  # kept in the state
    assert al.parse_days("14") == 14 and al.parse_days(" 10 days") == 10 and al.parse_days("1 day") == 1
    assert al.parse_days("0") is None and al.parse_days("91") is None and al.parse_days("two") is None


def test_ingame_step_and_task_name_the_rank_and_the_guest_join():
    assert "guest" in ingame_step("Minion") and "**Minion**" in ingame_step("Minion")
    assert "**Bob**" in ingame_task("Bob", "Recruit") and "guest" in ingame_task("Bob", "Recruit")
