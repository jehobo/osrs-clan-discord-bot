import pytest

from clanbot.point_logic import (DEFAULT_CAPS, DEFAULT_RULES, EarlyStop, WrongTemplate, calc_ca, calc_kit_dust,
                                      calc_learner, calc_loot, community_form, gp_to_points, learner_cap, parse_form, parse_gp,
                                      parse_kc, parse_tier, LOOT_FIELDS)

R = DEFAULT_RULES
MEMBERS = [
    {"discord_id": "1", "rsn": "zezima", "aliases": "old zez", "discord_name": "zez", "status": "active"},
    {"discord_id": "2", "rsn": "iron man", "aliases": "", "discord_name": "", "status": "active"},
    {"discord_id": "3", "rsn": "bob", "aliases": "", "discord_name": "", "status": "trial"},
    {"discord_id": "4", "rsn": "gone guy", "aliases": "", "discord_name": "", "status": "left"},
    {"discord_id": "5", "rsn": "carl", "aliases": "", "discord_name": "", "status": "active"},
]


def test_parse_gp():
    assert parse_gp("84.6m") == 84_600_000
    assert parse_gp("84,6m") == 84_600_000
    assert parse_gp("84,600,000") == 84_600_000
    assert parse_gp("84600k") == 84_600_000
    assert parse_gp("1.2b") == 1_200_000_000
    assert parse_gp("85 M gp") == 85_000_000
    assert parse_gp("a lot") is None


def test_rounding():
    assert gp_to_points(2_490_000, R) == 2
    assert gp_to_points(2_500_000, R) == 3
    assert gp_to_points(400_000, R) == 0
    assert gp_to_points(84_600_000, R) == 85


def test_parse_form_with_markdown_and_parentheses():
    text = ("**Boss attended:** ToB\nLoot(s) received: Scythe\nIn game name of who received drop: me\n"
            "Name of members that received split (excluding receiver): <@2>\nbob\nItem sold for: 1.1b\n"
            "Split per team member: 366m\nScreenshot:")
    v = parse_form(text, LOOT_FIELDS)
    assert v["boss"] == "ToB" and v["split"] == "<@2>\nbob" and v["sold"] == "1.1b" and v["screenshot"] == ""


def loot(receiver="me", split="<@2> <@3>", sold="84.6m", split_gp="21.2m"):
    return (f"Boss attended: Nex\nLoot(s) received: Torva platebody\nIn game name of who received drop: {receiver}\n"
            f"Name of members that received split (excluding receiver): {split}\nItem sold for: {sold}\n"
            f"Split per team member: {split_gp}\nScreenshot:")


def test_loot_example_from_the_rules():
    calc = calc_loot(loot(split="<@2>, <@3>, carl"), MEMBERS, "1", R)
    assert calc.amounts == {"receiver": 85, "split": 21}
    assert [(a.person.rsn, a.role) for a in calc.awards] == [
        ("zezima", "receiver"), ("iron man", "split"), ("bob", "split"), ("carl", "split")]


def test_loot_caps_and_receiver_not_counted_twice():
    calc = calc_loot(loot(receiver="Old Zez", split="<@1> <@2>", sold="1.1b", split_gp="366m"), MEMBERS, "2", R)
    assert calc.amounts == {"receiver": 200, "split": 30}
    assert [a.person.rsn for a in calc.awards] == ["zezima", "iron man"]
    assert any("capped" in n for n in calc.notes)


def test_loot_early_stops():
    with pytest.raises(EarlyStop, match="can't find"):
        calc_loot(loot(receiver="nobody here"), MEMBERS, "1", R)
    with pytest.raises(EarlyStop, match="2 or more"):
        calc_loot(loot(split="<@1>"), MEMBERS, "1", R)
    with pytest.raises(EarlyStop, match="can't read"):
        calc_loot(loot(sold="lots"), MEMBERS, "1", R)
    with pytest.raises(EarlyStop, match="is empty"):
        calc_loot(loot(split=""), MEMBERS, "1", R)


def test_loot_lists_non_members_and_inactive():
    calc = calc_loot(loot(split="<@2> <@999> gone guy, random dude"), MEMBERS, "1", R)
    assert [a.person.rsn for a in calc.awards] == ["zezima", "iron man"]
    assert any("<@999>" in n and "random dude" in n for n in calc.notes)
    assert any("gone guy (left)" in n for n in calc.notes)


KIT = ("========Kit/Dust Submission Form========\nBoss Attended: ToB\nKit/Dust Acquired: Sanguine dust\n"
       "Who Received Loot: {receiver}\nName of Members Present: {present}\nScreenshot Proof:")


def test_kit_dust_everyone_once_including_submitter():
    calc = calc_kit_dust(KIT.format(receiver="iron man", present="<@2> <@3>"), MEMBERS, "5", R)
    assert sorted(a.person.rsn for a in calc.awards) == ["bob", "carl", "iron man"]
    assert calc.amounts == {"member": 25}


CA_FORM = ("========Combat Achievement Form==========\nCombat Achievement Acquired: {ca}\n"
           "Achievement Tier (Elite, Master, GM): {tier}\nName of Members Present: {present}\nScreenshot Proof:")


def test_ca_tiers():
    assert parse_tier("Grand Master") == "gm" and parse_tier("ELITE") == "elite" and parse_tier("hard") is None
    calc = calc_ca(CA_FORM.format(ca="Perfect Nex", tier="Grandmaster", present="<@2>"), MEMBERS, "1", R)
    assert calc.amounts == {"member": 6} and sorted(a.person.rsn for a in calc.awards) == ["iron man", "zezima"]
    with pytest.raises(EarlyStop, match="doesn't give points"):
        calc_ca(CA_FORM.format(ca="Something", tier="Hard", present=""), MEMBERS, "1", R)


def test_community_form_detection():
    assert community_form(CA_FORM) == "ca"
    assert community_form(KIT) == "kit-dust"
    with pytest.raises(WrongTemplate) as e:
        community_form("hello I got a kit")
    assert e.value.forms == ["kit-dust", "ca"]
    # recognised by the field alone, without the old "=====Form=====" title
    assert community_form("Achievement Acquired: Perfect Nex\nAchievement Tier: GM") == "ca"
    assert community_form("Boss Attended: CoX\nKit/Dust Acquired: Metamorphic dust") == "kit-dust"


def test_small_template_mistakes_are_allowed():
    sloppy = ("  **boss   Attended** :Nex\nLoot (s) received - Torva platebody\nIn game name of who recieved drop: me\n"
              "Name of members that received split: <@2> <@3>\nItem sold for=84.6m\nSplit per team  member : 21.2m\n"
              "Screenshot:")
    v = parse_form(sloppy, LOOT_FIELDS)
    assert v["boss"] == "Nex" and v["receiver"] == "me" and v["sold"] == "84.6m" and v["split_gp"] == "21.2m"
    assert calc_loot(sloppy, MEMBERS, "1", R).amounts == {"receiver": 85, "split": 21}
    assert community_form("Boss Attended: CoX\nKit/Dust Aquired: Metamorphic dust") == "kit-dust"
    assert community_form("Combat Achievment Acquired: Perfect Nex\nAchievement Tier: GM") == "ca"
    # a value with a colon is not mistaken for a label
    assert parse_form("Boss attended: Nex\nNote: great trip", LOOT_FIELDS)["boss"] == "Nex\nNote: great trip"


def test_missing_field_means_template_not_followed():
    text = loot().replace("Item sold for: 84.6m\n", "")
    with pytest.raises(WrongTemplate, match="Item sold for"):
        calc_loot(text, MEMBERS, "1", R)


def test_templates_are_read_by_their_own_forms():
    from clanbot.point_logic import CA_FIELDS, KIT_FIELDS, LEARNER_FIELDS, LOOT_FIELDS, TEMPLATES
    for kind, fields in (("loot", LOOT_FIELDS), ("kit-dust", KIT_FIELDS), ("ca", CA_FIELDS),
                         ("learner", LEARNER_FIELDS)):
        found = parse_form(TEMPLATES[kind], fields)
        assert set(found) == set(fields) - {"botw"}, kind
        assert "=" not in TEMPLATES[kind]


LEARNER = ("Boss/raids?: {raid}\nWho is teaching?: {teachers}\nName of learner(s)?: {learners}\n"
           "Starting & ending Killcount?: {kc}\nScreenshot(confirmation from learner):\n"
           "Amount of total learners done this botw: 3")


def test_learner_example_from_the_rules():
    calc = calc_learner(LEARNER.format(raid="ToB", teachers="<@2>", learners="bob", kc="45 - 55"), MEMBERS, "1", R,
                        DEFAULT_CAPS)
    assert calc.amounts == {"teacher": 25}  # only 45 -> 50 counts
    assert sorted(a.person.rsn for a in calc.awards) == ["iron man", "zezima"]  # submitter added as teacher


def test_learner_submitter_is_the_learner():
    calc = calc_learner(LEARNER.format(raid="Chambers", teachers="<@2>", learners="me", kc="0 to 3"), MEMBERS, "3", R,
                        DEFAULT_CAPS)
    assert [a.person.rsn for a in calc.awards] == ["iron man"] and calc.amounts == {"teacher": 15}


def test_learner_fractured_archive_up_to_25_kc():
    assert learner_cap("The Fractured Archive", DEFAULT_CAPS) == ("tfa", 25)
    for kc, points in (("0-10", 50), ("20-30", 25)):
        calc = calc_learner(LEARNER.format(raid="TFA", teachers="<@2>", learners="bob", kc=kc), MEMBERS, "1", R,
                            DEFAULT_CAPS)
        assert calc.amounts == {"teacher": points} and calc.summary.startswith("TFA")


def test_learner_early_stops_and_raids():
    assert learner_cap("CM cox", DEFAULT_CAPS) == ("cm cox", 10)
    assert learner_cap("hard mode tob", DEFAULT_CAPS) == ("hm tob", 10)
    assert parse_kc("start 12 end 20") == (12, 20)
    with pytest.raises(EarlyStop, match="learner points stop"):
        calc_learner(LEARNER.format(raid="ToA", teachers="<@2>", learners="bob", kc="25-30"), MEMBERS, "1", R,
                     DEFAULT_CAPS)
    with pytest.raises(EarlyStop, match="isn't a raid"):
        calc_learner(LEARNER.format(raid="Nex", teachers="<@2>", learners="bob", kc="0-3"), MEMBERS, "1", R,
                     DEFAULT_CAPS)


def test_only_posts_with_form_fields_are_submissions():
    from clanbot.point_logic import has_form_fields
    assert has_form_fields(loot(), "loot")
    assert has_form_fields(KIT.format(receiver="me", present=""), "community")
    assert has_form_fields(CA_FORM.format(ca="x", tier="GM", present=""), "community")
    assert not has_form_fields("here is my screenshot", "loot")
    assert not has_form_fields("Screenshot:", "learner")


def test_learner_kc_note_from_hiscores():
    from clanbot.point_logic import kc_note
    toa = {"Tombs of Amascut": 12, "Tombs of Amascut: Expert Mode": 4}
    assert kc_note("bob", toa, "toa", 15).startswith("✅") and "16 ToA kc" in kc_note("bob", toa, "toa", 15)
    assert kc_note("bob", {"Theatre of Blood": -1}, "tob", 3).startswith("⚠️ Hiscores: bob has 0 ToB kc")
    assert "not found" in kc_note("bob", None, "cox", 3)
    assert kc_note("bob", {"The Fractured Archive": 10}, "tfa", 10).startswith("✅")


def test_price_note_and_item_matching():
    from clanbot.point_logic import price_note
    from clanbot.prices import match_item
    names = ["torva platebody", "scythe of vitur (uncharged)", "scythe of vitur", "twisted bow"]
    assert match_item("Torva Platebody", names) == "torva platebody"
    assert match_item("scythe of vitur", names) == "scythe of vitur"
    assert match_item("twisted bwo", names) == "twisted bow"
    assert match_item("pet nexling", names) is None
    assert price_note(84_600_000, "torva platebody", 142_000_000).startswith("⚠️")
    assert price_note(140_000_000, "torva platebody", 142_000_000).startswith("✅")


# ---------- combat achievements checked against the Wiki's list ----------
from clanbot.combat_achievements import CombatAchievement, key, match_ca  # noqa: E402
from clanbot.point_logic import AutoDeny, ca_notes  # noqa: E402

CA_LIST = {key(c.name): c for c in [
    CombatAchievement("Perfect Nex", "Grandmaster", "Perfection", "Nex"),
    CombatAchievement("Nex Master", "Master", "Kill Count", "Nex"),
    CombatAchievement("Corrupted Gauntlet Speed-Chaser", "Master", "Speed", "Corrupted Hunllef"),
]}


def test_ca_match_ignores_capitals_and_punctuation():
    assert match_ca("corrupted gauntlet speed chaser", CA_LIST) == (CA_LIST[key("Corrupted Gauntlet Speed-Chaser")], True)
    assert match_ca("Perfect Nexx", CA_LIST)[1] is False
    assert match_ca("Something else entirely", CA_LIST) is None


def test_kill_count_ca_is_denied_only_on_an_exact_name():
    with pytest.raises(AutoDeny):
        ca_notes("Nex Master", "master", match_ca("Nex Master", CA_LIST))
    assert "kill-count" in ca_notes("Nex Mastr", "master", match_ca("Nex Mastr", CA_LIST))[0]


def test_ca_notes_tier_and_unknown_name():
    assert ca_notes("Perfect Nex", "gm", match_ca("Perfect Nex", CA_LIST)) == [
        "✅ Wiki: Perfect Nex is a Grandmaster perfection CA."]
    assert "Wiki lists it as **Grandmaster**" in ca_notes("Perfect Nex", "elite", match_ca("Perfect Nex", CA_LIST))[1]
    assert "isn't in the Wiki" in ca_notes("Made up", "elite", None)[0]


def test_thread_name_follows_the_channel():
    from clanbot import point_logic as pl
    assert pl.thread_name("Loot", "Iron Ingrid", "2026-11-08") == "Loot · Iron Ingrid · 2026-11-08"
    assert pl.thread_name("Rank request", "  x ", "2026-11-08") == "Rank request · x · 2026-11-08"
    assert len(pl.thread_name("Loot", "a" * 200, "2026-11-08")) == 100


def test_accepted_emoji_setting(monkeypatch):
    from clanbot import naming
    assert str(naming.accepted_reaction()) == "✅"  # the default
    monkeypatch.setattr(naming, "ACCEPTED_EMOJI", "<:accepted:123456789012345678>")
    emoji = naming.accepted_reaction()
    assert emoji.name == "accepted" and emoji.id == 123456789012345678
