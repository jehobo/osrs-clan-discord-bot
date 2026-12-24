"""Kick, ban, unban, status, left the clan (WOM) and the inactivity sweep (offboarding.py), with fakes (no network)."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from clanbot import offboarding as ob
from clanbot.wom import GroupActivity

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
MEMBERS = [{"discord_id": "1", "rsn": "zezima", "aliases": "old zez", "status": "active", "status_date": "2026-10-01",
            "rank": "Captain"},
           {"discord_id": "2", "rsn": "iron ingrid", "aliases": "", "status": "kicked", "status_date": "2026-10-01"},
           {"discord_id": "3", "rsn": "back again", "aliases": "", "status": "active", "status_date": "2026-11-01"},
           {"discord_id": "4", "rsn": "resting rob", "aliases": "", "status": "on break", "status_date": "2026-09-01",
            "alts": "rob alt"}]


def left(name, when="2026-11-02T08:00:00.000Z"):
    return GroupActivity("left", name, when)


def test_who_left_the_clan_on_wom():
    events = [left("Old Zez"), left("iron ingrid"), left("back again", "2026-10-20T08:00:00.000Z"),
              left("rob alt"), GroupActivity("joined", "zezima", "2026-11-02T09:00:00.000Z")]
    found = ob.left_members(events, [], MEMBERS, NOW)
    # zezima (by an old name); not: already kicked, a leave before the latest status change, an alt leaving
    assert [(row["rsn"], name) for row, name in found] == [("zezima", "Old Zez")]
    assert ob.left_members(events, ["Zezima"], MEMBERS, NOW) == []  # back in the group
    assert ob.left_members([left("zezima", "2026-10-28T08:00:00.000Z")], [], MEMBERS, NOW) == []  # too old
    on_break = ob.left_members([left("resting rob")], [], MEMBERS, NOW)
    assert [row["rsn"] for row, _ in on_break] == ["resting rob"]  # on break is still in the clan


def account(i, days_in_server=400, bot=False, roles=()):
    return SimpleNamespace(id=i, bot=bot, roles=[SimpleNamespace(id=r) for r in roles],
                           joined_at=NOW - timedelta(days=days_in_server))


def test_inactive_discord_accounts():
    accounts = [account(1), account(10), account(11), account(12, days_in_server=30), account(13, bot=True),
                account(14, roles=[99]), account(4)]
    linked = {"1", "4"}  # clan members in the sheet (on break included)
    inactive = ob.inactive_accounts(accounts, linked, authors={11: NOW}, staff_role_id=99, now=NOW)
    # not: linked, posted, joined less than 6 months ago, bots, Staff
    assert [m.id for m in inactive] == [10]


def test_clan_members_without_xp_for_twelve_months_alts_included():
    group = [SimpleNamespace(display_name="Zezima", last_changed="2025-07-01T10:00:00.000Z"),       # 16 months ago
             SimpleNamespace(display_name="back again", last_changed="2026-07-30T10:00:00.000Z"),   # 3 months: fine
             SimpleNamespace(display_name="resting rob", last_changed=""),                          # on break
             SimpleNamespace(display_name="iron ingrid", last_changed="")]                          # kicked
    assert [r["rsn"] for r in ob.no_xp_members(MEMBERS, group, NOW)] == ["zezima"]
    staff = [dict(MEMBERS[0], rank="Staff")]
    assert ob.no_xp_members(staff, group, NOW) == []  # Staff are never listed
    # XP on an alt counts (some members play more on their alt)
    with_alt = [dict(MEMBERS[0], alts="zez iron")]
    alt_in_group = group + [SimpleNamespace(display_name="zez iron", last_changed="2026-10-01T10:00:00.000Z")]
    assert ob.no_xp_members(with_alt, alt_in_group, NOW) == []
    assert ob.no_xp_members(with_alt, group, NOW, {"zez iron": "2026-10-01T10:00:00.000Z"}) == []  # outside group
    assert ob.no_xp_members(with_alt, group, NOW, {"zez iron": "2025-01-01T10:00:00.000Z"}) == with_alt
    assert ob.months_since(ob.xp_changed(with_alt[0], alt_in_group), NOW) == "1 month"


def test_how_long_inactive_in_months():
    assert ob.months_since(NOW - timedelta(days=95), NOW) == "3 months"
    assert ob.months_since(NOW - timedelta(days=40), NOW) == "1 month"
    assert ob.months_since(None, NOW) == "never"
    assert ob.months_since(NOW - timedelta(days=12), NOW) == "less than a month"
    group = [SimpleNamespace(display_name="Zezima", last_changed="2026-07-01T10:00:00.000Z")]
    assert ob.months_since(ob.xp_changed(MEMBERS[0], group), NOW) == "4 months"
    assert ob.xp_changed(MEMBERS[1], group) is None


def test_the_kick_list_is_read_from_the_nightly_post():
    import discord
    summary = discord.Embed(title="Nightly check", description="<@99> is not in the list")
    kick = discord.Embed(title=ob.SWEEP_KINDS["members"][0], description=(
        "No XP on Wise Old Man for 3 months and no post in the server for 6 months:\n"
        "• <@944> herb hanna (active): no XP for 3 months, no Discord post for 6+ months\n"
        "• <@945> rob (inactive): no XP for never, no Discord post for 6+ months"))
    info = discord.Embed(title="Clan members without XP, still active on Discord", description="• <@1> x (active): y")
    assert ob.listed_people([summary, kick, info], "members") == [
        (944, "herb hanna", "no XP for 3 months, no Discord post for 6+ months"),
        (945, "rob", "no XP for never, no Discord post for 6+ months")]
    assert ob.listed_people([summary, info], "members") == []


class FakeSheet:
    def __init__(self):
        self.saved, self.deleted = [], []

    async def save_member(self, discord_id, fields):
        self.saved.append((discord_id, fields))

    async def delete_points(self, discord_id):
        self.deleted.append(discord_id)
        return {"PvM": 120.0, "Community": 30.0}


class FakeMember:
    def __init__(self, staff=False):
        self.roles = [SimpleNamespace(id=99)] if staff else []
        self.kicked = None

    async def kick(self, reason=None):
        self.kicked = reason


def offboarding(member, group=("Resting Rob", "rob alt", "zezima")):
    o = ob.Offboarding.__new__(ob.Offboarding)
    o.sheet, o.notices, o.banned, o.removed, o._own = FakeSheet(), [], [], [], set()
    o.config = SimpleNamespace(staff_role_id=99, wom_group_id=7, wom_verification_code="123-456-789", guild_id=5)

    async def member_of(_id):
        return member

    async def notify(embed, ingame=None, ping=False):
        o.notices.append((embed, ingame, ping))

    async def remove_members(group, names, code):
        o.removed.append(names)

    async def ban(user, reason=None, delete_message_seconds=None):
        o.banned.append((user.id, reason))
    o.names = SimpleNamespace(_member=member_of)
    o._notify = notify
    async def wom_group(_id):
        return SimpleNamespace(members=[SimpleNamespace(display_name=n) for n in group])
    o.wom = SimpleNamespace(remove_members=remove_members, group=wom_group)
    o.guild = lambda: SimpleNamespace(ban=ban)
    return o


STAFF = SimpleNamespace(mention="<@50>", __str__=lambda self: "boss")


def test_kick_keeps_the_points_and_kicks_from_discord():
    member = FakeMember()
    o = offboarding(member)
    row = dict(MEMBERS[3], status="active")
    answer = asyncio.run(o.kick(row, STAFF, "inactive"))
    assert "**Triggered from**: Kicked through the Clan bot's kick command" in answer
    assert o.sheet.saved[0][1]["status"] == "kicked" and not o.sheet.deleted  # points kept
    assert member.kicked and "Kicked from the server" in answer
    assert o.removed == []  # the WOM group is synced with the in-game register: only read, never changed
    embed, ingame, _ = o.notices[0]
    assert ingame == "Remove (expel) **Resting Rob, rob alt** from the clan"  # alts still in the clan
    assert "already" in asyncio.run(o.kick(dict(row, status="kicked"), STAFF, "x"))
    assert "Staff" in asyncio.run(offboarding(FakeMember(staff=True)).kick(row, STAFF, "x"))


def test_no_in_game_task_when_wom_shows_they_already_left():
    o = offboarding(None, group=("someone else",))
    answer = asyncio.run(o.ban(MEMBERS[0], STAFF, "scamming"))
    embed, ingame, _ = o.notices[0]
    assert ingame is None and "nothing to do in game" in answer and "banned by <@50>" in embed.description
    assert o.removed == []


def test_kicking_inactive_members_gives_one_in_game_reminder():
    o = offboarding(FakeMember())
    rows = [dict(MEMBERS[0]), dict(MEMBERS[3], status="active"), dict(MEMBERS[3], discord_id="9", status="on break")]

    async def members():
        return rows
    o.sheet.members = members
    kicked, skipped = asyncio.run(o.kick_inactive_members([1, 4, 9], STAFF))
    assert len(kicked) == 2 and skipped == ["<@9> (status now on break)"]
    assert len(o.notices) == 1  # one combined reminder, not one per member
    embed, ingame, _ = o.notices[0]
    assert embed.title == "Inactive clan members kicked: 2"
    assert "Remove (expel) **zezima** from the clan" in ingame and "**Resting Rob, rob alt**" in ingame


def test_unticking_everyone_closes_without_kicking():
    import discord

    class Response:
        def __init__(self):
            self.edited = None

        async def edit_message(self, content=None, view="unchanged"):
            self.edited = (content, view)

    async def run():
        confirm = ob.SweepConfirm(offboarding(None), SimpleNamespace(id=1), [(1, "zezima", "no XP"), (4, "rob", "")],
                                  user_id=50, kind="members")
        assert confirm.choose.min_values == 0 and confirm.ids == [1, 4]
        confirm.choose._values = []  # what Discord sends when everything is unticked
        response = Response()
        await confirm._chosen(SimpleNamespace(response=response))
        return confirm, response
    confirm, response = asyncio.run(run())
    assert response.edited == ("Nobody selected: nobody was kicked.", None) and confirm.is_finished()
    assert isinstance(confirm.choose, discord.ui.Select)


def test_only_one_staff_member_can_kick_at_a_time():
    import discord

    class Response:
        def __init__(self):
            self.sent = []

        async def send_message(self, text, view=None, ephemeral=False):
            self.sent.append(text)

    kick_list = discord.Embed(title=ob.SWEEP_KINDS["members"][0], description=(
        "• <@944> herb hanna (active): no XP for 3 months, no Discord post for 6+ months"))
    post = SimpleNamespace(id=777, embeds=[kick_list], created_at=discord.utils.utcnow())

    def click(user_id):
        response = Response()
        user = SimpleNamespace(id=user_id, roles=[SimpleNamespace(id=99)], mention=f"<@{user_id}>")
        return SimpleNamespace(user=user, message=post, response=response), response

    async def run():
        view = ob.SweepView(offboarding(None))
        first, r1 = click(50)
        await view._ask(first, "members")
        second, r2 = click(51)
        await view._ask(second, "members")  # another Staff member while the first kick is in progress
        third, r3 = click(51)
        await view._ask(third, "accounts")  # the other list's button isn't blocked
        return r1, r2, r3
    try:
        r1, r2, r3 = asyncio.run(run())
        assert r1.sent[0].startswith("⚠️ **Tick who to kick**")
        assert r2.sent == ["<@50> has this kick in progress: wait until it's done or cancelled."]
        assert "in progress" not in r3.sent[0]
    finally:
        ob._KICKING.clear()


def test_ban_saves_the_reason_deletes_points_and_bans():
    o = offboarding(None)  # not in the server: banned anyway, so they can't join
    answer = asyncio.run(o.ban(MEMBERS[0], STAFF, "scamming"))
    assert o.sheet.saved[0][1]["status"] == "banned" and o.sheet.saved[0][1]["ban_reason"] == "scamming"
    assert o.sheet.deleted == ["1"] and "120 PvM, 30 Community" in answer
    assert o.banned[0][0] == 1 and "they weren't in it" in answer
    assert "Remove (expel) **zezima** from the clan" in o.notices[0][1]  # still in the WOM group: in-game task


def test_a_ban_in_discord_itself_asks_staff_for_the_reason():
    o = offboarding(None)
    o._own = set()
    sent = []

    class Channel:
        async def send(self, content=None, embed=None, view=None, allowed_mentions=None):
            sent.append(embed)

    async def members():
        return MEMBERS

    async def who(guild, user_id, action):
        return "77", ""  # no reason typed in Discord's ban window
    o.sheet.members = members
    o._who = who
    o.client = SimpleNamespace(get_channel=lambda _id: Channel())
    o.config.staff_notify_channel_id, o.config.guild_id = 8, 5
    guild = SimpleNamespace(id=5)
    asyncio.run(o.ban(MEMBERS[0], STAFF, "scamming"))  # the bot's own ban...
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=1), "ban"))
    assert sent == []  # ...isn't asked about
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=1), "ban"))  # a ban done in Discord
    assert "banned in Discord itself by <@77>" in sent[0].description and "u=1&a=ban&b=77" in sent[0].url
    fields = {f.name: f.value for f in sent[0].fields}  # the alts and the in-game task right away
    assert fields["Alts"] == "none" and fields["Staff in-game"] == "Remove (expel) **zezima** from the clan"
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=4), "ban"))  # resting rob, with an alt
    assert {f.name: f.value for f in sent[1].fields}["Alts"] == "rob alt"
    sent.pop()
    assert {f.name: f.value for f in sent[0].fields}["Triggered from"] == ob.FROM_DISCORD["ban"]
    assert "audit log" in {f.name: f.value for f in sent[0].fields}["More information"]
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=1), "unban"))  # not banned in the sheet: nothing
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=12345), "ban"))  # not a clan member: nothing
    assert len(sent) == 1
    # a reason typed in Discord's ban window: no request, the ban is finished right away
    async def who_with_reason(guild, user_id, action):
        return "77", "scamming in the clan chat"
    o._who = who_with_reason
    o.notices.clear()
    asyncio.run(o.on_ban_change(guild, SimpleNamespace(id=4), "ban"))
    assert len(sent) == 1 and o.sheet.saved[-1][1]["ban_reason"] == "scamming in the clan chat"
    embed, ingame, _ = o.notices[0]
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Triggered from"].startswith("Banned manually in Discord (from the member list")
    assert "reason typed in Discord's ban window" in fields["Triggered from"] and fields["Alts"] == "rob alt"
    assert ingame == "Remove (expel) **Resting Rob, rob alt** from the clan"  # alts still in the clan
    # with the reason, the rest of the ban is done, without banning in Discord again
    o2 = offboarding(None)
    answer = asyncio.run(o2.ban(MEMBERS[0], STAFF, "scamming", by_hand="<@77>"))
    assert o2.banned == [] and "Banned in Discord by <@77>" in answer and o2.sheet.deleted == ["1"]


def test_status_by_hand_only_changes_the_sheet():
    o = offboarding(None)
    answer = asyncio.run(o.set_status(MEMBERS[1], "active", STAFF))
    assert o.sheet.saved == [(2, {"status": "active", "status_date": o.sheet.saved[0][1]["status_date"]})]
    assert "kicked → **active**" in answer
    assert "unban" in asyncio.run(o.set_status(dict(MEMBERS[1], status="banned"), "archived", STAFF))


def test_staff_command_answers_are_embeds():
    from clanbot.commands import answer_embed
    embed = answer_embed("**Triggered from**: the unban command\n**Reason**: mistake", "Unbanned: x")
    assert [(f.name, f.value) for f in embed.fields] == [("Triggered from", "the unban command"), ("Reason", "mistake")]
    assert answer_embed("**x** is already banned in the sheet.", "Banned: x").title == "Not done"


def test_the_inactivity_check_is_weekly_on_monday():
    o = offboarding(None)
    tuesday = datetime(2026, 11, 3, 17, 0, tzinfo=timezone.utc)
    assert asyncio.run(o.weekly_inactivity(tuesday)) == "Only on Mondays."

    async def log():
        return [{"week_start": "2026-11-09", "step": ob.INACTIVITY_STEP}]
    o.sheet.weekly_log = log
    assert asyncio.run(o.weekly_inactivity(datetime(2026, 11, 9, 17, 0, tzinfo=timezone.utc))) == \
        "Already done this week."


def test_the_members_dropdowns_have_every_rank_and_status():
    from clanbot.nightly import Nightly
    set_to = []

    async def ranks():
        return [{"rank": "Recruit"}, {"rank": "Corporal"}, {"rank": ""}]

    async def dropdowns(lists):
        set_to.append(lists)

    async def other_dropdowns(tab, lists):
        set_to.append((tab, lists))
    n = Nightly.__new__(Nightly)
    n.sheet = SimpleNamespace(ranks=ranks, set_member_dropdowns=dropdowns, set_dropdowns=other_dropdowns)
    asyncio.run(n.update_dropdowns())
    assert set_to[0]["rank"] == ["Minion", "Recruit", "Corporal", "Staff"]
    assert "on break" in set_to[0]["status"] and "inactive" in set_to[0]["status"]
    # Point Submissions' category dropdown has every category the bot writes, sotw too
    tab, lists = set_to[1]
    assert tab == "Point Submissions" and {"sotw", "botw", "bonus", "loot-receiver"} <= set(lists["category"])


def test_one_inactivity_embed_with_sections_and_the_kick_list_read_from_it():
    import discord
    kick = [f"• <@{1000 + i}> member {i} (active): no XP for 4 months, no Discord post for 6+ months"
            for i in range(30)]
    info = [f"• <@{2000 + i}> poster {i} (active): no XP for 3 months, no Discord post for less than a month"
            for i in range(60)]
    text = ob.inactivity_text("summary line", [
        (ob.SWEEP_KINDS["members"][0], "kick list", kick, "Nobody."),
        ("Clan members without XP, still active on Discord", "information", info, "Nobody."),
        (ob.SWEEP_KINDS["accounts"][0], "information", [], "None.")])
    assert len(text) <= 4096 and text.endswith("**Inactive Discord accounts (not clan members)**\ninformation\nNone.")
    assert "… and 5 more" in text  # the kick list shows 25 (Discord's tick-list limit)
    people = ob.listed_people([discord.Embed(title="🗓️ Weekly inactivity check", description=text)], "members")
    assert len(people) == 25 and people[0] == (1000, "member 0", "no XP for 4 months, no Discord post for 6+ months")
