from datetime import date, datetime, timezone

import pytest

from clanbot import point_logic as pl
from clanbot import weekly_logic as wl

MEMBERS = [{"discord_id": "1", "rsn": "zezima", "aliases": "", "discord_name": "zez", "status": "active"},
           {"discord_id": "2", "rsn": "iron ingrid", "aliases": "", "discord_name": "", "status": "trial"},
           {"discord_id": "3", "rsn": "bob", "aliases": "", "discord_name": "", "status": "active"},
           {"discord_id": "4", "rsn": "gone guy", "aliases": "", "discord_name": "", "status": "left"}]
WEEKS = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "Nex", "password": "Zaros would be proud"}])
DROPS = wl.parse_drops([{"boss": "Nex", "item": "Zaryte vambraces", "points": 100},
                        {"boss": "Nex", "item": "Nihil horn", "points": 75}])
DURING = datetime(2026, 11, 6, 20, 0, tzinfo=timezone.utc)


def form(loot="Zaryte vambraces", recipient="me", attendance="iron ingrid, <@3>, gone guy, stranger"):
    return f"Loot: {loot}\nRecipient: {recipient}\nIn attendance: {attendance}\nScreenshot:"


def test_recipient_full_team_half():
    calc = pl.calc_botw(form(loot="Nihil horn"), MEMBERS, "1", DURING, WEEKS, DROPS)
    assert calc.amounts == {"receiver": 75, "team": 38}  # half of 75, rounded up
    assert calc.awards[0].person.rsn == "zezima" and calc.awards[0].role == "receiver"
    assert sorted((a.person.rsn, a.role) for a in calc.awards[1:]) == [("bob", "team"), ("iron ingrid", "team")]
    assert calc.point_type == "BoTW" and calc.week == "2026-11-04" and calc.summary == "Nex · Nihil horn"
    notes = "\n".join(calc.notes)
    # only what needs a look: names without points; not the week's password or which week it is
    assert "stranger" in notes and "gone guy" in notes
    assert "Zaros would be proud" not in notes and "Boss of the Week of" not in notes


def test_solo_drop_and_recipient_not_counted_twice():
    calc = pl.calc_botw(form(attendance="", recipient="zezima"), MEMBERS, "2", DURING, WEEKS, DROPS)
    assert calc.amounts == {"receiver": 100} and len(calc.awards) == 1
    calc = pl.calc_botw(form(attendance="me, bob"), MEMBERS, "1", DURING, WEEKS, DROPS)
    assert [a.person.rsn for a in calc.awards] == ["zezima", "bob"]


def test_template_and_drop_problems():
    with pytest.raises(pl.WrongTemplate, match="In attendance"):
        pl.calc_botw("Loot: Nihil horn\nRecipient: me", MEMBERS, "1", DURING, WEEKS, DROPS)
    with pytest.raises(pl.WrongTemplate, match="Recipient"):
        pl.calc_botw("Loot: Nihil horn\nIn attendance: bob", MEMBERS, "1", DURING, WEEKS, DROPS)
    # an item the bot can't place isn't denied any more: Staff choose the drop on the review
    calc = pl.calc_botw(form(loot="Twisted bow"), MEMBERS, "1", DURING, WEEKS, DROPS)
    # the review's first line says what the member wrote
    assert calc.summary == f'Nex · {pl.NO_DROP} (written: "Twisted bow")' and calc.item == ""
    assert set(calc.amounts.values()) == {0}
    assert any("choose it in the list below" in n for n in calc.notes)
    with pytest.raises(pl.EarlyStop, match="no Boss of the Week"):
        pl.calc_botw(form(), MEMBERS, "1", datetime(2026, 11, 2, tzinfo=timezone.utc), WEEKS, DROPS)


def test_sloppy_botw_form_and_close_item_name():
    text = "loot - zaryte vambrace\nRecipiant: me\nin  attendance:bob\n"
    calc = pl.calc_botw(text, MEMBERS, "1", DURING, WEEKS, DROPS)
    assert calc.summary == "Nex · Zaryte vambraces" and calc.notes == []  # the guess is shown, no name correction


def test_member_wording_is_guessed():
    for text, item in (("vambs", "Zaryte vambraces"), ("nex horn", "Nihil horn"), ("nihil", "Nihil horn")):
        drop, exact = wl.guess_drop(text, wl.drops_of(WEEKS[date(2026, 11, 4)], DROPS))
        assert (drop.item, exact) == (item, False), text
    assert wl.guess_drop("pet", wl.drops_of(WEEKS[date(2026, 11, 4)], DROPS)) == (None, False)


def test_drop_lists_on_the_review():
    import asyncio
    from types import SimpleNamespace
    from clanbot.points import ReviewView, drop_groups, drop_value_of

    drops = [wl.Drop("Vorkath", f"item {i}", i) for i in range(30)] + [wl.Drop("Zulrah", "Tanzanite fang", 50)]
    assert [len(g) for g in drop_groups(drops)] == [25, 5, 1]  # 25 per list, one boss per list
    assert drop_value_of("Zulrah · Tanzanite fang") == "Zulrah|Tanzanite fang"
    assert drop_value_of(f"Zulrah · {pl.NO_DROP}") == ""
    assert drop_value_of(f'Zulrah · {pl.NO_DROP} (written: "fang")') == ""

    async def view():
        return ReviewView(SimpleNamespace(), botw=True, drops=drops, selected="Zulrah|Tanzanite fang")
    v = asyncio.run(view())
    menus = [c for c in v.children if c.custom_id.startswith("pts:drop:")]
    assert [m.custom_id for m in menus] == ["pts:drop:0", "pts:drop:1", "pts:drop:2"]
    assert [o.label for o in menus[2].options if o.default] == ["Tanzanite fang – 50 points"]


def test_botw_template_and_channel_detection():
    assert set(pl.parse_form(pl.TEMPLATES["botw"], pl.BOTW_FIELDS)) == set(pl.BOTW_FIELDS)
    assert pl.has_form_fields(form(), "botw") and not pl.has_form_fields("gz on the drop!", "botw")


def test_botw_review_has_no_other_points_button_and_says_event():
    import asyncio
    from types import SimpleNamespace
    from clanbot.points import ReviewView, review_label

    async def views():
        return ReviewView(SimpleNamespace(), botw=True), ReviewView(SimpleNamespace())
    botw_view, loot_view = asyncio.run(views())
    assert [b.custom_id for b in botw_view.children] == ["pts:approve", "pts:deny"]
    assert [b.custom_id for b in loot_view.children] == ["pts:approve", "pts:manual", "pts:deny"]
    assert "event" in review_label("botw", "BoTW") and "not an event" in review_label("loot", "PvM")


def test_review_is_short():
    """Staff see what it is, who submitted it and who gets how many points; no total, no event explanation, no
    "as written" line, and passed checks (✅) aren't listed."""
    from clanbot.points import decode_state, review_description, review_notes, state_url
    calc = pl.calc_botw(form(loot="zaryte vambs"), MEMBERS, "1", DURING, WEEKS, DROPS)
    assert calc.wrote == "zaryte vambs"
    # Discord nicknames, no mentions, in Staff approvals
    text = review_description(calc.summary, "1", "https://x", {"receiver": 100, "team": 50},
                              [("1", "receiver"), ("2", "team"), ("3", "team")], "BoTW",
                              {"1": "Zezima", "2": "Ingrid", "3": "Bob"})
    assert text.splitlines() == ["**Nex · Zaryte vambraces**", "Submitted by **Zezima** · [go to the post](https://x)",
                                 "**Drop receiver** – 100 BoTW: Zezima", "**Team (half)** – 50 BoTW each: Ingrid, Bob"]
    assert review_notes(["✅ GE price fine.", "⚠️ Possible duplicate."]) == ["⚠️ Possible duplicate."]
    state = {"c": 1, "m": 2, "s": "1", "f": "botw", "t": "BoTW", "awards": [("1", "receiver")],
             "amounts": {"receiver": 100}, "r": calc.summary, "w": calc.week, "o": calc.wrote}
    assert decode_state(state_url(state))["o"] == "zaryte vambs"  # kept when Staff change the drop


def test_each_drop_list_shows_its_boss():
    import asyncio
    from clanbot.points import ReviewView

    async def make():
        drops = [wl.Drop("General Graardor", "Bandos hilt", 335), wl.Drop("Kree'arra", "Armadyl hilt", 335)]
        return ReviewView(None, botw=True, drops=drops, selected="General Graardor|Bandos hilt")
    view = asyncio.run(make())
    menus = [c for c in view.children if getattr(c, "custom_id", "").startswith("pts:drop:")]
    assert [m.placeholder for m in menus] == ["General Graardor", "Kree'arra"]


def test_staff_botw_commands_exist():
    from clanbot.commands import StaffBotwGroup
    group = StaffBotwGroup(None, None, None, None)
    names = {c.name for c in group.commands}
    assert {"week", "password", "drops", "leaderboard", "leaderboard-reset"} <= names
    week = next(c for c in group.commands if c.name == "week")
    assert week._params["week"].autocomplete is not None and not week._params["week"].required


def test_week_popup_lists_the_bosses():
    import asyncio
    from clanbot.commands import NONE_VALUE, WeekModal
    known = [f"Boss {chr(65 + i // 2)}{i}" for i in range(40)]

    async def make(row):
        return WeekModal(None, date(2026, 11, 18), row, known)
    modal = asyncio.run(make({"bosses": "Boss A0; Boss A1"}))
    assert len(modal.lists) == 2 and len(modal.lists[0].options) == 25  # "No BoTW" + 24 bosses, then the rest
    assert [o.value for o in modal.lists[0].options if o.default] == ["Boss A0", "Boss A1"]
    modal.lists[0]._values, modal.lists[1]._values = ["Boss A1"], ["Boss T39"]
    assert modal.chosen_bosses() == (["Boss A1", "Boss T39"], "")
    modal.lists[0]._values, modal.lists[1]._values = [NONE_VALUE], []
    assert modal.chosen_bosses() == ([], "")
    modal.lists[0]._values = [NONE_VALUE, "Boss A1"]
    assert modal.chosen_bosses()[0] is None


def test_a_drop_of_several_bosses_shows_what_the_member_wrote():
    """A clue both bosses drop, with no boss named: the review's first line says what was
    written, like for a drop the bot can't place."""
    weeks = wl.parse_weeks([{"week_start": "2026-11-04", "bosses": "Royal Titans; Sarachnis", "password": "pw"}])
    drops = wl.parse_drops([
        {"boss": "Royal Titans", "item": "Clue scroll (hard)", "points": 30, "aliases": "Hard clue"},
        {"boss": "Sarachnis", "item": "Clue scroll (hard)", "points": 20, "aliases": "Hard clue"}])
    calc = pl.calc_botw(form(loot="Hard clue", attendance=""), MEMBERS, "1", DURING, weeks, drops)
    assert calc.summary == f'Royal Titans, Sarachnis · {pl.NO_DROP} (written: "Hard clue")'
