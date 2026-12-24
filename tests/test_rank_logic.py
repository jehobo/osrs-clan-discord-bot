"""Rank rules (rank_logic.py): the Ranks tab, incremental requirements, automatic ranks, the checks."""
from clanbot import rank_logic as rl

MEGA = "1 of Scythe of vitur, Twisted bow, Tumeken's shadow"
ROWS = [
    {"order": 1, "rank": "Recruit", "pvm_min": 0, "community_min": 0},
    {"order": 2, "rank": "Corporal", "pvm_min": 100, "community_min": 50, "automatic": "yes"},
    {"order": 3, "rank": "Sergeant", "pvm_min": 200, "community_min": 150, "automatic": "yes"},
    {"order": 4, "rank": "Lieutenant", "pvm_min": 350, "community_min": 300, "ca_tier": "Hard"},
    {"order": 5, "rank": "Captain", "pvm_min": 750, "community_min": 500, "total_level_min": "2,000",
     "automatic": "yes", "icon": "<:rank_captain:5>"},
    {"order": 6, "rank": "General", "pvm_min": 1500, "community_min": 700,
     "kc": "Theatre of Blood: 50; Chambers of Xeric: Challenge Mode: 50",
     "items": f"{MEGA}; 1 of Dizana's quiver, Infernal cape"},
    {"order": 7, "rank": "Colonel", "pvm_min": 3000, "community_min": 1000, "ca_tier": "elite"},
    {"order": 8, "rank": "Commander", "pvm_min": 4500, "community_min": 1750, "ca_tier": "Master",
     "items": "2 of Scythe of vitur, Twisted bow, Tumeken's shadow; Infernal cape; Dizana's quiver"},
    {"order": 9, "rank": "Admiral", "pvm_min": 6000, "community_min": 2500,
     "items": "1 of Blood torva, Radiant oathplate", "discord_role_id": "123", "icon": "<:rank_admiral:9>"},
]
RANKS = rl.parse_ranks(ROWS)
BY = {r.name: r for r in RANKS}


def test_the_ranks_tab_is_read():
    general = BY["General"]
    assert general.kc == {"Theatre of Blood": 50, "Chambers of Xeric: Challenge Mode": 50}
    assert general.items == [rl.ItemGroup(1, ("Scythe of vitur", "Twisted bow", "Tumeken's shadow")),
                             rl.ItemGroup(1, ("Dizana's quiver", "Infernal cape"))]
    assert BY["Captain"].total_level == 2000 and BY["Colonel"].ca_tier == "elite" and BY["Admiral"].role_id == 123
    assert [r.name for r in RANKS if r.automatic] == ["Corporal", "Sergeant", "Captain"]
    assert rl.find_rank(RANKS, "lieutenat").name == "Lieutenant" and rl.find_rank(RANKS, "king") is None


def test_requirements_add_up():
    req = rl.requirements_for(RANKS, BY["Admiral"])
    assert (req.pvm, req.community, req.total_level, req.ca_tier) == (6000, 2500, 2000, "master")
    assert req.kc == {"Theatre of Blood": 50, "Chambers of Xeric: Challenge Mode": 50}
    assert [g.text() for g in req.items] == [
        "1 of: Scythe of vitur, Twisted bow, Tumeken's shadow", "1 of: Dizana's quiver, Infernal cape",
        "2 of: Scythe of vitur, Twisted bow, Tumeken's shadow", "Infernal cape", "Dizana's quiver",
        "1 of: Blood torva, Radiant oathplate"]


def auto(member, pvm, community, total=None, activities=None):
    rank, lookup = rl.automatic_rankup(RANKS, member, pvm, community, total, activities)
    return (rank.name if rank else None), lookup


def test_automatic_ranks():
    member = {"status": "active", "rank": "Recruit"}
    assert auto(member, 250, 160) == ("Sergeant", False)  # skips Corporal
    assert auto(member, 5000, 5000) == ("Sergeant", False)  # Lieutenant needs a request (Hard CA)
    assert auto(member, 90, 160) == (None, False)
    assert auto({"status": "active", "rank": ""}, 120, 60) == ("Corporal", False)  # empty = Recruit
    assert auto({"status": "trial", "rank": "Recruit"}, 250, 160) == (None, False)
    assert auto({"status": "active", "rank": "Staff"}, 9999, 9999) == (None, False)
    assert auto({"status": "active", "rank": "Sergeant"}, 9999, 9999) == (None, False)


def test_captain_is_automatic_from_lieutenant_with_the_total_level():
    lieutenant = {"status": "active", "rank": "Lieutenant"}
    assert auto(lieutenant, 800, 600) == (None, True)  # points reach Captain: the hiscores are needed
    assert auto(lieutenant, 800, 600, 2100, {}) == ("Captain", False)
    assert auto(lieutenant, 800, 600, 1900, {}) == (None, False)  # total level too low
    assert auto(lieutenant, 700, 600, 2100, {}) == (None, False)  # points too low: no lookup either
    assert rl.hiscores_only(BY["Captain"]) and not rl.hiscores_only(BY["General"])  # General has mega rares


def test_monthly_rankups_list():
    history = [{"date": "2026-11-03 10:00", "discord_id": "1", "rsn": "zezima", "from_rank": "Sergeant",
                "to_rank": "Lieutenant"},
               {"date": "2026-11-20 10:00", "discord_id": "1", "rsn": "zezima", "from_rank": "Lieutenant",
                "to_rank": "Captain"},
               {"date": "2026-11-05 10:00", "discord_id": "2", "rsn": "boss lady", "from_rank": "General",
                "to_rank": "Staff"},
               {"date": "2026-11-06 10:00", "discord_id": "3", "rsn": "oops", "from_rank": "General",
                "to_rank": "Sergeant"},
               {"date": "2026-10-30 10:00", "discord_id": "4", "rsn": "last month", "from_rank": "Recruit",
                "to_rank": "Corporal"}]
    # with the rank icon where the Ranks tab has one
    assert rl.monthly_rankups(history, RANKS, "2026-11") == ["• <@1> zezima: Sergeant → **<:rank_captain:5> Captain**"]
    assert rl.with_icon(RANKS, "admiral") == "<:rank_admiral:9> admiral" and rl.with_icon(RANKS, "Staff") == "Staff"


def test_checks_with_the_hiscores():
    req = rl.requirements_for(RANKS, BY["General"])
    activities = {"Theatre of Blood": 285, "Chambers of Xeric: Challenge Mode": 98, "TzKal-Zuk": 1, "Sol Heredit": 0}
    checks = rl.check(req, 1600, 800, 2376, activities)
    assert [(c.status, c.text.split(" (")[0]) for c in checks] == [
        ("ok", "1,500 PvM points"), ("ok", "700 Community points"), ("ok", "2,000 total level"),
        ("screenshot", "Hard Combat Achievements"), ("ok", "50 Theatre of Blood kc"),
        ("ok", "50 Chambers of Xeric: Challenge Mode kc"),
        ("screenshot", "1 of: Scythe of vitur, Twisted bow, Tumeken's shadow"),
        ("ok", "1 of: Dizana's quiver, Infernal cape")]
    # no Zuk and no Sol kill: the cape-or-quiver group can't be met
    poor = rl.check(req, 1600, 800, 2376, {"Theatre of Blood": 285, "Chambers of Xeric: Challenge Mode": 98})
    assert poor[-1].status == "missing"
    # hiscores down: what they would prove is left to Staff
    unknown = rl.check(req, 1600, 800, None, None)
    assert [c.status for c in unknown][2:] == ["screenshot"] * 6


def test_staff_and_unknown_ranks_are_not_checked():
    assert rl.current_rank(RANKS, {"rank": "staff"}) is None and rl.current_rank(RANKS, {"rank": "Minion"}) is None
    assert rl.current_rank(RANKS, {"rank": "general"}).name == "General"
    assert [r.name for r in rl.reached_by_points(RANKS, 800, 520)][-1] == "Captain"
    assert rl.own_requirements(BY["Captain"]) == ["750 PvM + 500 Community points", "2,000 total level"]


def test_rank_differences_between_sheet_discord_and_wom():
    members = [{"discord_id": "1", "rsn": "zezima", "rank": "Captain", "status": "active"},
               {"discord_id": "2", "rsn": "iron ingrid", "rank": "Sergeant", "status": "active"},
               {"discord_id": "3", "rsn": "boss lady", "rank": "Staff", "status": "active"},
               {"discord_id": "4", "rsn": "new guy", "rank": "", "status": "active"},
               {"discord_id": "5", "rsn": "trial tim", "rank": "Minion", "status": "trial"}]
    discord = {"1": "Captain", "2": "Corporal", "4": None}
    wom = {"zezima": "captain", "iron ingrid": "sergeant", "boss lady": "administrator", "new guy": "recruit",
           "trial tim": "minion"}
    assert rl.rank_differences(members, RANKS, discord, wom, {}) == [
        "iron ingrid (<@2>): sheet Sergeant, Discord Corporal, WOM sergeant",
        "new guy (<@4>): sheet Recruit, Discord no rank role, WOM recruit"]
    # no Discord rank roles set up: only the sheet and WOM are compared
    assert rl.rank_differences(members, RANKS, {}, wom, {}) == []


def test_hand_ranks_and_wom_role_mapping(monkeypatch):
    from clanbot import naming
    monkeypatch.setattr(rl, "HAND_RANKS", ["Leader", "Staff"])
    monkeypatch.setattr(naming, "HIGH_HAND_RANKS", ["Leader", "Staff"])
    assert rl.hand_rank("leader") == "Leader" and rl.hand_rank("STAFF") == "Staff" and rl.hand_rank("General") is None
    assert rl.current_rank(RANKS, {"rank": "Leader"}) is None
    members = [{"discord_id": "1", "rsn": "boss lady", "rank": "Staff", "status": "active"},
               {"discord_id": "2", "rsn": "big boss", "rank": "Leader", "status": "active"},
               {"discord_id": "3", "rsn": "mod mo", "rank": "Leader", "status": "active"},
               {"discord_id": "4", "rsn": "zezima", "rank": "Captain", "status": "active"},
               {"discord_id": "5", "rsn": "sneaky", "rank": "Captain", "status": "active"}]
    wom = {"boss lady": "administrator", "big boss": "deputy_owner", "mod mo": "captain", "zezima": "captain",
           "sneaky": "administrator"}
    roles = {"administrator": "Staff", "owner": "Leader", "deputy owner": "Leader"}
    # hand ranks have no Discord rank role (None here), so only the sheet and WOM count for them
    discord = {"1": None, "2": None, "3": None, "4": "Captain", "5": "Captain"}
    assert rl.rank_differences(members, RANKS, discord, wom, roles) == [
        "mod mo (<@3>): sheet Leader, WOM captain",
        "sneaky (<@5>): sheet Captain, Discord Captain, WOM administrator (Staff)"]
    assert naming._wom_rank_roles("Staff:administrator; Leader:owner,deputy_owner,Moderator") == {
        "administrator": "Staff", "owner": "Leader", "deputy owner": "Leader", "moderator": "Leader"}
    # without a mapping, hand ranks are left out of the comparison
    assert rl.rank_differences(members[:3], RANKS, discord, wom, {}) == []


def test_a_hand_rank_below_the_ranks_tab(monkeypatch):
    """A hand rank after Staff (here Inactive): marks members, never ranked up, compared with the WOM role of that
    name."""
    from clanbot import naming
    monkeypatch.setattr(rl, "HAND_RANKS", ["Leader", "Staff", "Inactive"])
    monkeypatch.setattr(naming, "HIGH_HAND_RANKS", ["Leader", "Staff"])
    assert rl.current_rank(RANKS, {"rank": "inactive"}) is None  # no automatic rank-ups
    members = [{"discord_id": "1", "rsn": "quiet one", "rank": "Inactive", "status": "active"},
               {"discord_id": "2", "rsn": "back again", "rank": "Inactive", "status": "active"},
               {"discord_id": "3", "rsn": "marked", "rank": "Recruit", "status": "active"}]
    wom = {"quiet one": "inactive", "back again": "recruit", "marked": "inactive"}
    assert rl.rank_differences(members, RANKS, {"1": None, "2": None, "3": "Recruit"}, wom, {}) == [
        "back again (<@2>): sheet Inactive, WOM recruit",
        "marked (<@3>): sheet Recruit, Discord Recruit, WOM inactive"]


def test_hand_ranks_split_around_staff():
    from clanbot import naming
    assert naming.STAFF_RANK in naming.HIGH_HAND_RANKS and naming.HIGH_HAND_RANKS[-1] == naming.STAFF_RANK
    assert naming.HIGH_HAND_RANKS + naming.LOW_HAND_RANKS == naming.HAND_RANKS


def test_low_hand_rank_ranks_up_from_below_the_lowest_rank(monkeypatch):
    monkeypatch.setattr(rl.naming, "LOW_HAND_RANKS", ["Inactive"])  # e.g. HAND_RANKS=Leader,Staff,Inactive
    ranks = [rl.Rank(1, "Recruit"), rl.Rank(2, "Corporal", pvm=50, community=50, automatic=True),
             rl.Rank(3, "Lieutenant", pvm=300, community=300)]
    low = {"rank": "Inactive", "status": "active"}
    assert rl.below_the_ranks(low) and not rl.below_the_ranks({"rank": "Corporal"})
    assert [r.name for r in rl.ranks_above(ranks, low)] == ["Recruit", "Corporal", "Lieutenant"]
    assert [r.name for r in rl.ranks_above(ranks, {"rank": "Corporal"})] == ["Lieutenant"]
    assert rl.ranks_above(ranks, {"rank": "Staff"}) is None  # not part of the rank-up system
    # Corporal is automatic for others, but an Inactive member requests it
    assert rl.given_automatically(ranks[1], {"rank": "Recruit"}) and not rl.given_automatically(ranks[1], low)
    assert rl.automatic_rankup(ranks, low, 1000, 1000) == (None, False)  # no automatic ranks for Inactive


def test_requirements_fields_for_the_pinned_message():
    ranks = [rl.Rank(2, "Corporal", pvm=50, community=50, automatic=True, icon="<:c:1>"), rl.Rank(1, "Recruit"),
             rl.Rank(3, "Captain", pvm=500, community=400, total_level=2000)]
    fields = rl.requirements_fields(ranks)
    assert [name for name, _ in fields] == ["Corporal", "Captain"]  # lowest first, Recruit left out
    assert fields[0][1].startswith("<:c:1> • 50 PvM + 50 Community points") and "automatically" in fields[0][1]
    assert "• 2,000 total level" in fields[1][1]


def test_special_wom_icons_are_not_compared():
    ranks = [rl.Rank(1, "Recruit", role_id=10), rl.Rank(2, "Captain", role_id=20)]
    members = [{"discord_id": "1", "rsn": "bingo bob", "rank": "Captain", "status": "active"},
               {"discord_id": "2", "rsn": "wrong will", "rank": "Captain", "status": "active"}]
    discord = {"1": "Captain", "2": "Recruit"}
    wom = {"bingo bob": "champion", "wrong will": "captain"}
    lines = rl.rank_differences(members, ranks, discord, wom, {}, ignored_roles={"Champion"})
    assert len(lines) == 1 and lines[0].startswith("wrong will")  # bob's champion icon is skipped
    assert any(l.startswith("bingo bob") for l in rl.rank_differences(members, ranks, discord, wom, {}))


def test_done_in_game_is_separate_from_approved():
    import discord
    from clanbot import ranks
    embed = discord.Embed(title="x").add_field(name="✅ Approved", value="by someone")
    assert ranks.decided(embed) and not ranks.done_in_game(embed)  # approved: Done in-game still to press
    embed.add_field(name=ranks.DONE_FIELD, value="by someone")
    assert ranks.done_in_game(embed)
