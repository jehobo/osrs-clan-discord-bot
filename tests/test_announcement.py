"""The weekly announcement (weekly.py): one combined event, Staff's message, the links, Discord's limits."""
from datetime import date

from clanbot import weekly_logic as wl
from clanbot.weekly import _fit, announcement, event_text, event_title

WEEK = date(2026, 11, 4)
SKILL = wl.RotationSkill(1, "Woodcutting", 1_000_000)
NEX = wl.BotwWeek(WEEK, ["Nex"], "pw")
DROPS = [wl.Drop("Nex", "Torva platebody", 100), wl.Drop("Nex", "Nihil horn", 70)]
THRESHOLDS = [wl.Threshold(150, 20, 20), wl.Threshold(300, 40, 40)]
LINKS = {"wom": "https://wiseoldman.net/competitions/1", "botw_wom": "https://wiseoldman.net/competitions/2",
         "agenda": "https://calendar.google.com/x",
         "event": "https://discord.com/events/1/2"}


def test_one_event_title_for_both():
    assert event_title(SKILL, NEX) == "BoTW / SoTW: Nex · Woodcutting"
    assert event_title(SKILL, None) == "SoTW: Woodcutting"
    assert event_title(None, wl.BotwWeek(WEEK, ["Vorkath", "Zulrah"], "")) == "BoTW: Vorkath, Zulrah"
    assert event_title(None, None) == ""


def test_event_text_has_message_and_links():
    text = event_text(SKILL, NEX, 40, "Double drops weekend!", LINKS)
    assert text.startswith("Double drops weekend!\n\n⚔️ Boss of the Week: Nex")
    assert "📈 Wise Old Man Competition Skill of the Week: https://wiseoldman.net/competitions/1" in text
    assert "⚔️ Wise Old Man Competition Boss of the Week: https://wiseoldman.net/competitions/2" in text
    assert "🗓️ Clan agenda: https://calendar.google.com/x" in text


def test_kc_rewards_have_their_own_field_and_are_not_a_drop_to_submit():
    rows = [{"boss": "Nex", "item": "25 KC", "points": 75}, {"boss": "Nex", "item": "Nihil horn", "points": 70}]
    drops = wl.parse_drops(rows)
    assert [d.item for d in wl.drops_of(NEX, drops)] == ["Nihil horn"]
    assert [(d.kc, d.points) for d in wl.kc_rewards(NEX, drops)] == [(25, 75)]
    assert wl.parse_drop_lines("25 KC: 75") == ([("25 KC", 75)], [])
    _, embed = announcement(WEEK, SKILL, NEX, drops, THRESHOLDS, 40, "", LINKS, 5)
    fields = {f.name: f.value for f in embed.fields}
    assert fields["🎯 Kill count"].startswith("• 25 KC · **75** BoTW points")
    assert "KC" not in fields["⚔️ Boss of the Week · Nex"]


def test_a_long_message_never_costs_the_links():
    text = event_text(SKILL, NEX, 40, "x" * 1000, LINKS)
    assert len(text) == 1000 and text.startswith("xxx") and text.endswith(LINKS["agenda"])


def test_announcement_title_and_message_as_text_the_rest_in_an_embed():
    text, embed = announcement(WEEK, SKILL, NEX, DROPS, THRESHOLDS, 40, "Good luck!", LINKS, 5)
    assert text == "# BoTW / SoTW: Nex · Woodcutting\nGood luck!"
    assert embed.description.startswith("🟢 **Starts** <t:")
    fields = {f.name: f.value for f in embed.fields}
    assert fields["📈 Skill of the Week · Woodcutting"].startswith("Gain **1,000,000 XP** → **40 Community points**")
    assert "• Torva platebody · **100**" in fields["⚔️ Boss of the Week · Nex"]
    assert "**150+** BoTW points → 20 PvM + 20 Community" in fields["🏆 Rewards (highest reached counts)"]
    assert "<#5>" in fields["📸 How to take part"]
    assert fields["🔗 Links"] == ("[📅 Discord event](https://discord.com/events/1/2)\n"
                                  "[🗓️ Clan agenda](https://calendar.google.com/x)\n"
                                  "[📈 Wise Old Man Competition Skill of the Week](https://wiseoldman.net/competitions/1)\n"
                                  "[⚔️ Wise Old Man Competition Boss of the Week](https://wiseoldman.net/competitions/2)")
    text, plain = announcement(WEEK, SKILL, None, [], [], 40, "", {}, 5)
    assert text == "# SoTW: Woodcutting" and "🔗 Links" not in {f.name for f in plain.fields}


def test_long_drop_lists_fit_discord():
    many = [wl.Drop("Nex", f"Some very long drop name number {i}", 10) for i in range(150)]
    _, embed = announcement(WEEK, SKILL, NEX, many, THRESHOLDS, 40, "", LINKS, 5)
    drops = {f.name: f.value for f in embed.fields}["⚔️ Boss of the Week · Nex"]
    assert len(drops) <= 1024 and drops.endswith("more")


def test_week_message_and_long_lists():
    rows = [{"week_start": "2026-11-04", "bosses": "", "message": "  Clan party at 20:00!  "}]
    assert wl.week_message(rows, WEEK) == "Clan party at 20:00!" and wl.parse_weeks(rows) == {}
    text = _fit("head", [f"item {i} · **10**" for i in range(200)])
    assert len(text) <= 1024 and text.endswith("more")


def test_announcement_when_the_boss_of_the_week_follows_later():
    from clanbot.weekly import announcement
    nov4 = date(2026, 11, 4)
    _, embed = announcement(nov4, None, None, [], [], 40, "", {}, 5, later=True)
    assert "decided at a later moment" in embed.fields[-1].value
    _, embed = announcement(nov4, None, wl.BotwWeek(nov4, [], ""), [], [], 40, "", {}, 5)
    assert embed.fields[-1].value == "No Boss of the Week this week."
