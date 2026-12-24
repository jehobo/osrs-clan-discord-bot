"""Max total level (milestones.py), the pinned forms and the /clan points
history answer, with fakes (no network)."""
import asyncio
from types import SimpleNamespace

from clanbot import milestones as ms
from clanbot import point_logic as pl
from clanbot.commands import history_embed
from clanbot.points import Points, forms_embed

MEMBERS = [{"discord_id": "1", "rsn": "zezima", "status": "active", "maxed": "no"},          # seen unmaxed before
           {"discord_id": "2", "rsn": "iron ingrid", "status": "active", "maxed": "2026-10-01"},
           {"discord_id": "3", "rsn": "gone gina", "status": "left", "maxed": "no"},          # not in the clan
           {"discord_id": "4", "rsn": "almost al", "status": "trial", "maxed": ""},
           {"discord_id": "5", "rsn": "new nora", "status": "trial", "maxed": ""},           # joined maxed
           {"discord_id": "6", "rsn": "old max", "status": "active", "maxed": "already maxed"}]


def player(name, ttm, exp=400_000_000):
    return SimpleNamespace(display_name=name, ttm=ttm, exp=exp)


GROUP = [player("Zezima", 0), player("iron ingrid", 0), player("gone gina", 0), player("almost al", 12.5),
         player("new nora", 0), player("old max", 0), player("never updated", 0, exp=0)]


def test_only_members_who_max_in_the_clan_get_a_date():
    assert ms.maxed_changes(MEMBERS, GROUP, "2026-11-04") == {
        "1": "2026-11-04",        # was seen unmaxed, maxed now: congratulated in the monthly message
        "4": "no",                # not maxed yet: remembered, so maxing later counts
        "5": "already maxed"}     # maxed the first time the bot saw them: never congratulated


def test_a_new_skill_makes_maxed_members_unmaxed_again():
    new_skill = [player("iron ingrid", 40.0), player("old max", 40.0), player("Zezima", 0)]
    changes = ms.maxed_changes(MEMBERS, new_skill, "2026-11-04")
    assert changes["2"] == "no" and changes["6"] == "no"  # they're congratulated again once they max the new skill


def test_the_monthly_list_of_who_maxed():
    rows = MEMBERS + [{"discord_id": "7", "rsn": "late lisa", "status": "active", "maxed": "2026-11-20"}]
    assert ms.maxed_in(rows, "2026-10") == ["• <@2> iron ingrid"]
    assert ms.maxed_in(rows, "2026-11") == ["• <@7> late lisa"]
    assert ms.maxed_in(rows, "2026-09") == []


def test_the_monthly_check_only_writes_the_sheet():
    written = []

    async def members():
        return MEMBERS

    async def set_values(column, values):
        written.append((column, values))

    async def group(_id):
        return SimpleNamespace(members=GROUP)
    m = ms.Milestones.__new__(ms.Milestones)
    m.sheet = SimpleNamespace(members=members, set_member_values=set_values)
    m.wom, m.config = SimpleNamespace(group=group), SimpleNamespace(wom_group_id=7)
    assert asyncio.run(m.check()) == 1
    assert written[0][0] == "maxed" and len(written[0][1]) == 3
    # on the 1st the nightly check passes the last day of the month before: the maxed date falls in that month
    written.clear()
    assert asyncio.run(m.check(as_of="2026-11-30")) == 1
    assert "2026-11-30" in written[0][1].values()


def test_every_submission_channel_gets_its_forms():
    points = Points.__new__(Points)
    points.config = SimpleNamespace(loot_channel_id=1, community_channel_id=2, learner_channel_id=3,
                                    botw_channel_id=4, rankup_channel_id=5, on=lambda feature: True)
    assert points.channel_forms() == {1: [pl.LOOT], 2: [pl.KIT_DUST, pl.CA], 3: [pl.LEARNER], 4: [pl.BOTW],
                                      5: ["rank"]}
    embed = forms_embed([pl.KIT_DUST, pl.CA])
    assert [f.name for f in embed.fields] == ["Kit/Dust form", "Combat Achievement form"]
    assert pl.TEMPLATES[pl.CA] in embed.fields[1].value
    assert "Rank requested:" in forms_embed(["rank"]).fields[0].value


def test_points_history_answer():
    entries = [{"date": "2026-11-01 10:00", "type": "PvM", "amount": "12", "category": "loot-receiver",
                "reason": "Nex · Torva platebody", "source": "https://discord.com/channels/1/2/3"},
               {"date": "2026-10-20 10:00", "type": "Community", "amount": "-5", "category": "staff-remove",
                "reason": "correction", "source": ""}]
    totals = {"pvm_merged": "100", "community_merged": "40", "pvm_total": "112", "community_total": "35"}
    embed = history_embed("zezima", entries, totals, 30)
    assert embed.description.splitlines() == [
        "`2026-11-01` **+12 PvM** · loot-receiver · Nex · Torva platebody [post](https://discord.com/channels/1/2/3)",
        "`2026-10-20` **-5 Community** · staff-remove · correction"]
    assert [(f.name, f.value) for f in embed.fields] == [("Older than 30 days (merged)", "100 PvM, 40 Community"),
                                                         ("Totals", "112 PvM, 35 Community")]
    assert history_embed("x", [], {}, 30).description == "No point entries in the last 30 days."
