"""The two payouts of weekly.py with a fake sheet, WOM and Discord (no network)."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from clanbot import naming, weekly_logic as wl
from clanbot.weekly import Weekly

WEEK = date(2026, 12, 30)
MEMBERS = [{"discord_id": "1", "rsn": "zezima", "aliases": "", "status": "active"},
           {"discord_id": "2", "rsn": "iron ingrid", "aliases": "", "status": "trial"}]


class FakeSheet:
    def __init__(self):
        self.points, self.log = [], []

    async def members(self):
        return MEMBERS

    async def point_rules(self):
        return {"sotw_points": 40}

    async def point_entries(self):
        return self.points

    async def add_point_entries(self, entries):
        self.points += entries
        return [f"P-{i:06d}" for i in range(1, len(entries) + 1)]

    async def add_weekly_log(self, week, step, info=""):
        self.log.append((week, step, info))

    async def weekly_log(self):
        return [{"week_start": w, "step": s, "info": i} for w, s, i in self.log]

    async def sotw_rotation(self):
        return [{"order": 1, "skill": "Woodcutting", "xp_threshold": 1000000, "icon_rank": "Lumberjack"}]

    async def botw_entries(self):
        return [{"week_start": "2026-12-30", "discord_id": "1", "botw_points": "200"},
                {"week_start": "2026-12-30", "discord_id": "2", "botw_points": "100"}]

    async def botw_drops(self):
        return []

    async def botw_thresholds(self):
        return [{"botw_points": 150, "pvm": 20, "community": 20}, {"botw_points": 170, "pvm": 30, "community": 30}]


class FakeChannel:
    def __init__(self):
        self.sent, self.embeds, self.edits, self.pings = [], [], [], []

    async def send(self, content=None, embed=None, allowed_mentions=None, silent=False):
        self.sent.append(embed.title if embed else content)
        self.embeds.append(embed)
        self.pings.append((allowed_mentions, silent))
        channel = self

        class Sent:
            async def edit(self, content=None, allowed_mentions=None):
                channel.edits.append((content, allowed_mentions))
        return Sent()


def make_weekly(open_reviews=()):
    channel, general = FakeChannel(), FakeChannel()
    client = SimpleNamespace(get_channel=lambda _id: general if _id == 7 else channel)
    config = SimpleNamespace(staff_notify_channel_id=5, staff_role_id=9, general_channel_id=7)
    wom = SimpleNamespace(competition_gains=lambda _id: _done([("Zezima", 1_100_000), ("Iron Ingrid", 900_000),
                                                               ("Stranger", 2_000_000)]))
    points = SimpleNamespace(open_botw_reviews=lambda week: _done(list(open_reviews)))
    weekly = Weekly.__new__(Weekly)
    weekly.client, weekly.config, weekly.sheet, weekly.wom, weekly.points = client, config, FakeSheet(), wom, points
    weekly.leaderboard = SimpleNamespace(update=lambda: _done("tab BoTW Leaderboard: 1 member(s)"))
    weekly._info = {(WEEK, "start"): "skill=Woodcutting;threshold=1000000;wom=77"}
    return weekly, channel


async def _done(value):
    return value


def test_sotw_payout():
    weekly, channel = make_weekly()
    result = asyncio.run(weekly._sotw_finish(WEEK, datetime.now(timezone.utc), {}, set()))
    assert result == "1 member(s) got 40 Community"
    assert [(e["discord_id"], e["type"], e["amount"], e["category"]) for e in weekly.sheet.points] == [
        ("1", "Community", 40, "sotw")]
    assert weekly.sheet.log[-2][1] == "sotw_finish" and "handed out" in channel.sent[-2]
    assert "Event: Skill of the Week" in channel.embeds[-2].description
    assert "Handed out: 40 Community points to 1 member(s)" in channel.embeds[-2].description
    # then the in-game icon: the top scorer gets the skill's icon, logged for next week
    assert weekly.sheet.log[-1] == (WEEK.isoformat(), "sotw_winner", "1:zezima")
    assert "**zezima** (<@1>) has won Skill of the Week (Woodcutting)" in channel.embeds[-1].description
    assert "**Lumberjack icon**" in channel.embeds[-1].description
    # nothing in general chat yet: the week's combined results follow (step "results")
    assert weekly.client.get_channel(7).sent == []
    # a retry after the points were written (but not the log row): not paid twice
    assert asyncio.run(weekly._sotw_finish(WEEK, datetime.now(timezone.utc), {}, set())) == "already paid"
    assert len(weekly.sheet.points) == 1


def test_no_icon_message_without_icons():
    """A clan without skill icons (column icon_rank empty) gets no In-game icon message after Skill of the Week."""
    weekly, channel = make_weekly()

    async def rotation():
        return [{"order": 1, "skill": "Woodcutting", "xp_threshold": 1000000, "icon_rank": ""}]
    weekly.sheet.sotw_rotation = rotation
    assert asyncio.run(weekly._sotw_finish(WEEK, datetime.now(timezone.utc), {}, set())) == "1 member(s) got 40 Community"
    assert weekly.sheet.log[-1][1] == "sotw_finish" and "In-game icon" not in (channel.embeds[-1].title or "")


def test_botw_payout_waits_for_reviews_then_pays():
    botw = {WEEK: wl.BotwWeek(WEEK, ["Vorkath"], "pw")}
    weekly, channel = make_weekly(open_reviews=[("https://discord.com/x", "Vorkath · Draconic visage")])
    assert asyncio.run(weekly._botw_finish(WEEK, None, botw, set())) == "waiting for 1 review(s)"
    assert weekly.sheet.points == [] and "waiting" in channel.sent[-1]
    assert "[Vorkath · Draconic visage](https://discord.com/x)" in channel.embeds[-1].description
    weekly, channel = make_weekly()
    assert asyncio.run(weekly._botw_finish(WEEK, None, botw, set())) == "1 member(s) rewarded"
    assert [(e["discord_id"], e["type"], e["amount"]) for e in weekly.sheet.points] == [("1", "PvM", 30),
                                                                                       ("1", "Community", 30)]
    # one list with the top 3 marked, no "handed out" total and no separate Top 3
    summary = channel.embeds[-1]  # no In-game icon message after it: BOTW_WINNER_RANK is empty
    assert "Handed out" not in summary.description and "🏆 Top 3 of the week" not in [f.name for f in summary.fields]
    assert "🥇 zezima (<@1>): **200** BoTW points → **30 PvM + 30 Community** · **wins this Boss of the Week**"            in summary.description and "threshold" not in summary.description
    assert {f.name: f.value for f in summary.fields}["Below the lowest threshold (no points)"] == "iron ingrid (100)"
    assert weekly.client.get_channel(7).sent == []  # the combined results follow (step "results")


def test_one_combined_results_text_for_staff():
    """SoTW and BoTW results in one text with a divider, once both are handed out,
    to copy from Staff notifications, never posted in general chat by the bot."""
    botw = {WEEK: wl.BotwWeek(WEEK, ["Vorkath"], "pw")}
    weekly, channel = make_weekly()
    weekly._info[(WEEK, "start")] = "skill=Woodcutting;threshold=1000000;wom=77"
    done = {(WEEK, "start"), (WEEK, "sotw_finish"), (WEEK, "botw_finish")}
    assert asyncio.run(weekly._results(WEEK, None, botw, done)) == "results ready for Staff (2 part(s))"
    assert weekly.client.get_channel(7).sent == []  # nothing in general chat
    head, block = channel.sent[-2:]
    assert head.startswith("📋 **Weekly results, week of 30 Dec: ready to post.**")
    assert block.startswith("```\n## 📈 Skill of the Week results · Woodcutting") and block.endswith("\n```")
    assert "🏆 **Winner: <@1> with 1,100,000 Woodcutting XP!**" in block
    assert f"\n\n{wl.RESULTS_DIVIDER}\n\n## ⚔️ Boss of the Week results · Vorkath" in block
    assert "🥇 <@1> · **200** → 30 PvM + 30 Community" in block
    allowed, _ = channel.pings[-1]  # nobody pinged in Staff notifications
    assert allowed.users is False and allowed.roles is False and allowed.everyone is False
    assert len(block) <= 2000 and weekly.sheet.log[-1] == (WEEK.isoformat(), "results", "2 part(s)")


def test_results_show_the_most_kills():
    weekly, channel = make_weekly()
    done = {(WEEK, "start"), (WEEK, "botw_finish")}
    comp = {"id": 88, "metrics": [{"metric": "vorkath"}], "startsAt": "2026-12-30T11:30:00.000Z",
            "endsAt": "2027-01-06T11:30:00.000Z"}
    weekly.config.wom_group_id = 1
    weekly.wom.group_competitions = lambda _id: _done([comp])
    weekly.wom.competition_gains = lambda _id: _done([("Zezima", 12), ("Iron Ingrid", 80), ("Stranger", 200)])
    asyncio.run(weekly._results(WEEK, None, {WEEK: wl.BotwWeek(WEEK, ["Vorkath"], "pw")}, done))
    assert "**Most kills**\n🥇 <@2> · **80 KC**\n🥈 <@1> · **12 KC**" in channel.sent[-1]
    assert "https://wiseoldman.net/competitions/88" in channel.sent[-1]


def test_kc_reward_is_added_once_and_counts_for_the_payout():
    """25 KC gives 75 BoTW points."""
    weekly, channel = make_weekly()
    entries = [{"week_start": "2026-12-30", "discord_id": "2", "botw_points": "100", "role": "receiver"}]
    asked = []

    async def add(new):
        entries.extend(new)

    async def gains(_id, metrics):
        asked.append(metrics)
        return [("Zezima", 24), ("Iron Ingrid", 25), ("Stranger", 90)]
    weekly.sheet.botw_entries, weekly.sheet.add_botw_entries = lambda: _done(entries), add
    weekly.sheet.botw_drops = lambda: _done([{"boss": "Vorkath", "item": "25 KC", "points": 75},
                                             {"boss": "Nex", "item": "10 KC", "points": 50}])
    weekly.wom.competition_gains, weekly.config.wom_group_id = gains, 1
    comps = []
    weekly.wom.group_competitions = lambda _id: _done(comps)
    botw = {WEEK: wl.BotwWeek(WEEK, ["Vorkath"], "pw")}
    ended, final = wl.end_of(WEEK), wl.end_of(WEEK) + wl.SOTW_PAYOUT_AFTER
    assert "waiting" in asyncio.run(weekly._botw_finish(WEEK, ended, botw, set())) and len(entries) == 1
    with pytest.raises(RuntimeError, match="remove the KC row"):
        asyncio.run(weekly._botw_finish(WEEK, final, botw, set()))
    comps.append({"id": 8, "metrics": [{"metric": "vorkath"}], "startsAt": wl.start_of(WEEK).isoformat(),
                  "endsAt": ended.isoformat()})
    asyncio.run(weekly._give_kc_points(botw[WEEK], wl.kc_rewards(botw[WEEK], wl.parse_drops(
        asyncio.run(weekly.sheet.botw_drops())))))  # an earlier try that failed after adding the rows
    assert asyncio.run(weekly._botw_finish(WEEK, final, botw, set())) == "1 member(s) rewarded"
    assert [(e["discord_id"], e["item"], e["botw_points"]) for e in entries[1:]] == [("2", "25 KC", 75)]
    assert asked[0] == ["vorkath"]
    assert {e["discord_id"]: e["amount"] for e in weekly.sheet.points} == {"2": 30}  # 100 + 75 = 175
    assert any("Stranger (90)" in f.value for e in channel.embeds if e for f in e.fields)


def test_open_reviews_text_stays_under_the_discord_limit():
    from clanbot.weekly import _open_reviews_text
    text = _open_reviews_text([(f"https://discord.com/channels/1/2/{i}", "Nex · Torva platebody") for i in range(200)])
    assert len(text) < 4000 and text.rstrip().endswith("more in the Staff approvals channel.")


class FakeWom:
    def __init__(self, code_ok, competitions=()):
        self.code_ok, self.created, self.competitions, self.starts = code_ok, [], list(competitions), []

    async def group_competitions(self, group_id):
        return self.competitions

    async def create_competition(self, title, metrics, start, end, group_id, code):
        if not self.code_ok:
            from clanbot.wom import WomError
            raise WomError("WOM returned HTTP 403: Incorrect group verification code.")
        self.created.append(group_id)
        self.starts.append(start)
        return 11


def test_competition_only_in_the_clan_group():
    from clanbot.wom import WomError
    skill = ("Skill of the Week: Woodcutting", ["woodcutting"])
    weekly = Weekly.__new__(Weekly)
    weekly.config = SimpleNamespace(wom_verification_code="xxxxx", wom_group_id=12345)
    weekly.wom = FakeWom(True)
    assert asyncio.run(weekly._competition(*skill, WEEK)) == 11 and weekly.wom.created == [12345]
    weekly.wom = FakeWom(False)  # wrong code: an error for Staff, no competition outside the group
    with pytest.raises(WomError):
        asyncio.run(weekly._competition(*skill, WEEK))
    assert weekly.wom.created == []


def test_competition_made_during_the_week_starts_now_and_is_found_again():
    week = wl.week_of(datetime.now(timezone.utc))
    weekly = Weekly.__new__(Weekly)
    weekly.config = SimpleNamespace(wom_verification_code="xxxxx", wom_group_id=1)
    weekly.wom = FakeWom(True)
    asyncio.run(weekly._competition("Boss of the Week: Nex", ["nex"], week))
    assert weekly.wom.starts[0] > datetime.now(timezone.utc)  # WOM refuses a start in the past
    late = {"id": 5, "metrics": [{"metric": "nex"}], "startsAt": (wl.start_of(week) + timedelta(days=3)).isoformat(),
            "endsAt": wl.end_of(week).isoformat()}
    weekly.wom = FakeWom(True, [late])
    assert asyncio.run(weekly._competition("x", ["nex"], week)) == 5 and weekly.wom.created == []
    assert asyncio.run(weekly._find_competition(["nex"], week - wl.WEEK)) is None
    assert asyncio.run(weekly._find_competition(["zulrah"], week)) is None
    # both Nex alone and Nex + Zulrah fit: the one with all bosses
    both = late | {"id": 6, "metrics": [{"metric": "nex"}, {"metric": "zulrah"}]}
    weekly.wom = FakeWom(True, [late, both])
    assert asyncio.run(weekly._find_competition(["nex", "zulrah"], week)) == 6
    # a month-long competition that ends with the week isn't this week's (its XP would be paid out)
    month = late | {"startsAt": (wl.start_of(week) - timedelta(days=21)).isoformat()}
    weekly.wom = FakeWom(True, [month])
    assert asyncio.run(weekly._find_competition(["nex"], week)) is None


def make_announcing(botw_rows, wom):
    """A Weekly that can announce, start and post late: one Discord event and the events channel are fakes too."""
    weekly, channel = make_weekly()
    event = SimpleNamespace(id=3, url="https://discord.com/events/1/3", name="", end_time=None, text="")

    async def create(**kw):
        event.text = kw["description"]
        return event

    async def edit(name=None, description=None):
        event.name, event.text = name, description
    event.edit = edit
    guild = SimpleNamespace(scheduled_events=[], create_scheduled_event=create, get_scheduled_event=lambda _id: event)
    weekly.client.get_guild = lambda _id: guild
    vars(weekly.config).update(guild_id=1, botw_channel_id=6, weekly_events_channel_id=8, wom_group_id=1,
                               wom_verification_code="x")
    weekly.wom, weekly.agenda, weekly._info, weekly._botw_rows = wom, SimpleNamespace(enabled=False), {}, botw_rows
    weekly.sheet.botw_drops = lambda: _done([])
    return weekly, channel, event


def test_announcement_and_start_link_both_competitions():
    rows = [{"week_start": WEEK.isoformat(), "bosses": "Nex", "password": "pw"}]
    weekly, channel, event = make_announcing(rows, FakeWom(True))
    botw = wl.parse_weeks(rows)
    assert asyncio.run(weekly._announce(WEEK, wl.announce_at(WEEK), botw, set())) == "announced"
    assert len(weekly.wom.created) == 2
    links = next(f.value for f in channel.embeds[0].fields if f.name == "🔗 Links")
    assert "Competition Skill of the Week](" in links and "Competition Boss of the Week](" in links
    assert "Competition Boss of the Week: https://" in event.text
    asyncio.run(weekly._start(WEEK, wl.start_of(WEEK), botw, {(WEEK, "announce")}))
    assert "[Wise Old Man competition](https://wiseoldman.net/competitions/11)" in channel.embeds[-1].fields[0].value


def test_start_uses_the_competition_of_changed_bosses():
    rows = [{"week_start": WEEK.isoformat(), "bosses": "Zulrah", "password": "pw"}]
    weekly, channel, _ = make_announcing(rows, FakeWom(True))
    weekly._info[(WEEK, "announce")] = "botw=yes;botw_wom=4"  # announced with another boss
    asyncio.run(weekly._start(WEEK, wl.start_of(WEEK), wl.parse_weeks(rows), {(WEEK, "announce")}))
    assert "competitions/11" in channel.embeds[-1].fields[0].value
    assert "botw_wom=11" in weekly._info[(WEEK, "announce")]


def test_start_keeps_the_announced_competition_when_wom_does_not_answer():
    from clanbot.wom import WomError
    rows = [{"week_start": WEEK.isoformat(), "bosses": "Nex", "password": "pw"}]

    async def no_answer(_id):
        raise WomError("WOM didn't answer within 20s")
    for announced, expected in (("botw=yes;botw_wom=4", "couldn't be checked"), ("botw=yes", "not created")):
        weekly, channel, _ = make_announcing(rows, FakeWom(True))
        weekly.wom.group_competitions = no_answer
        weekly._info[(WEEK, "announce")] = announced
        asyncio.run(weekly._start(WEEK, wl.start_of(WEEK), wl.parse_weeks(rows), {(WEEK, "announce")}))
        assert expected in channel.embeds[0].description and weekly.wom.created == []
        assert ("competitions/4" in channel.embeds[-1].fields[0].value) == ("botw_wom=4" in announced)
        assert weekly._info[(WEEK, "announce")] == announced


def test_late_boss_gets_a_competition_and_wom_trouble_never_stops_the_post():
    rows = [{"week_start": WEEK.isoformat(), "bosses": "Nex", "password": "pw"}]
    botw = wl.parse_weeks(rows)
    weekly, channel, event = make_announcing(rows, FakeWom(True))
    weekly._info[(WEEK, "announce")] = "skill=Woodcutting;threshold=1;botw=later;wom=7;event=3"
    asyncio.run(weekly._botw_late(WEEK, wl.announce_at(WEEK), botw))
    assert "botw_wom=11" in weekly._info[(WEEK, "announce")] and "wom=7" in weekly._info[(WEEK, "announce")]
    assert "competitions/11" in channel.embeds[0].fields[-1].value and "competitions/7" in event.text
    weekly, channel, _ = make_announcing(rows, FakeWom(False))  # wrong code: posted, and a note for Staff
    weekly._info[(WEEK, "announce")] = "botw=later"
    assert asyncio.run(weekly._botw_late(WEEK, wl.announce_at(WEEK), botw)) == "posted"
    assert channel.sent == ["Boss of the Week: things to fix", None]  # the note, the post (its embed has no title)


def test_wom_update_uses_the_boss_competition_in_a_week_without_a_skill():
    weekly, _ = make_weekly()
    weekly._info, updated = {(WEEK, "start"): "botw=yes"}, []

    async def update_all(wom_id, code):
        updated.append(wom_id)
        return "ok"
    weekly.wom.update_all, weekly.config.wom_group_id, weekly.config.wom_verification_code = update_all, 1, "x"
    weekly.wom.group_competitions = lambda _id: _done([{
        "id": 9, "metrics": [{"metric": "nex"}], "startsAt": wl.start_of(WEEK).isoformat(),
        "endsAt": wl.end_of(WEEK).isoformat()}])
    asyncio.run(weekly._sotw_update(WEEK, None, {WEEK: wl.BotwWeek(WEEK, ["Nex"], "")}, set()))
    assert updated == [9]


class FakeAgenda:
    enabled = True

    def __init__(self):
        self.added, self.updated = [], []

    async def add_event(self, title, text, start, end, location):
        self.added.append(title)
        return f"cal{len(self.added)}", f"https://calendar/{len(self.added)}"

    async def update_event(self, event_id, title, text, start, end, location):
        self.updated.append((event_id, title))
        return f"https://calendar/{event_id}"


def test_calendar_shows_the_coming_weeks_and_follows_changes():
    weekly, _ = make_weekly()
    weekly.agenda, weekly._info = FakeAgenda(), {(date(2026, 11, 4), "announce"): "skill=Woodcutting"}
    weekly.config.guild_id = 1
    rotation = [{"order": 1, "skill": "Woodcutting", "xp_threshold": 1000}, {"order": 2, "skill": "Agility",
                                                                              "xp_threshold": 500}]
    weekly.sheet.sotw_rotation = lambda: _done(rotation)
    weekly.sheet.add_weekly_log = lambda *a: _done(None)
    weekly._botw_rows = [{"week_start": "2026-11-11", "bosses": "Nex", "password": "pw", "message": ""}]
    now = datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc)  # in the week of 4 Nov
    asyncio.run(weekly._sync_calendar(now))
    assert weekly.agenda.added == ["SoTW: Woodcutting", "BoTW / SoTW: Nex · Agility", "SoTW: Woodcutting",
                                   "SoTW: Agility", "SoTW: Woodcutting", "SoTW: Agility"]  # this week + 5
    asyncio.run(weekly._sync_calendar(now))
    assert len(weekly.agenda.added) == 6 and weekly.agenda.updated == []  # nothing changed: nothing sent
    weekly._botw_rows[0]["message"] = "Bring friends!"
    asyncio.run(weekly._sync_calendar(now))
    assert weekly.agenda.updated == [("cal2", "BoTW / SoTW: Nex · Agility")]


def test_old_botw_entries_go_after_the_leaderboard_has_them():
    weekly, _ = make_weekly()
    calls = []
    weekly.sheet.botw_entries = lambda: _done([{"week_start": "2026-10-28"}, {"week_start": "2026-11-04"},
                                               {"week_start": "2026-11-25"}])

    async def update():
        calls.append("leaderboard")
        return "ok"

    async def delete(weeks):
        calls.append(("delete", sorted(weeks)))
        return 3
    weekly.leaderboard = SimpleNamespace(update=update)
    weekly.sheet.delete_botw_entries = delete
    paid = {(date(2026, 10, 28), "botw_finish"), (date(2026, 11, 4), "botw_finish")}
    # 3 Dec: 28 Oct ended 4 Nov, 4 weeks ago; 4 Nov ended 11 Nov (not 4 weeks yet); 25 Nov is recent
    asyncio.run(weekly._prune_botw_entries(datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc), paid))
    assert calls == ["leaderboard", ("delete", ["2026-10-28"])]
    calls.clear()  # a week that wasn't paid out yet stays
    asyncio.run(weekly._prune_botw_entries(datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc), set()))
    assert calls == []


def test_icon_swap_returns_the_previous_winner(monkeypatch):
    monkeypatch.setattr(naming, "BOTW_WINNER_RANK", "Champion")  # the clan gives the BoTW winner an icon
    weekly, channel = make_weekly()
    weekly.sheet.log.append(("2026-12-23", "botw_winner", "2:iron ingrid"))  # last week's BoTW winner
    botw = {WEEK: wl.BotwWeek(WEEK, ["Vorkath"], "pw")}
    asyncio.run(weekly._botw_finish(WEEK, None, botw, set()))
    text = channel.embeds[-1].description
    assert "**zezima** (<@1>) has won Boss of the Week (Vorkath)" in text
    assert "**iron ingrid** (<@2>) won the previous Boss of the Week: take the icon away" in text
    assert "**Champion icon**" in text


def test_icon_swap_lines():
    lines = wl.icon_swap_lines("Boss of the Week (Nex)", [("1", "zezima")], [("1", "zezima", "Captain")], "Champion icon")
    assert lines == ["**zezima** (<@1>) has won Boss of the Week (Nex): please change their rank in game to the "
                     "**Champion icon** (won the previous one too)."]
    lines = wl.icon_swap_lines("Skill of the Week (Thieving)", [], [("2", "bob", "Lieutenant")], "Thief icon")
    assert lines[0].startswith("Nobody won") and "normal rank **Lieutenant** back" in lines[1]
    assert wl.top_scorers([("a", 5), ("b", 7), ("c", 7)]) == ["b", "c"] and wl.top_scorers([]) == []
    assert wl.parse_winners(wl.winners_info([{"discord_id": "1", "rsn": "zezima"}])) == [("1", "zezima")]


def test_botw_results_text():
    t1, t2 = wl.Threshold(150, 20, 20), wl.Threshold(300, 40, 40)
    title, text = wl.botw_results("Nex", WEEK, [("1", "a", 320, t2), ("2", "b", 320, t2), ("3", "c", 90, None)],
                                  [t2, t1], "/clan points check")
    assert "Winners: <@1>, <@2> with 320 BoTW points each" in text
    assert "Thresholds" not in text and "`/clan points check`" in text  # no thresholds
    _, nobody = wl.botw_results("Nex", WEEK, [("3", "c", 90, None)], [t1], "/clan points check")
    assert nobody.startswith("Nobody reached a threshold")


def test_sotw_results_text():
    title, text = wl.sotw_results("Sailing", WEEK, [], 650000, 40, "https://x", "/clan points check")
    assert title.startswith("📈 Skill of the Week results · Sailing") and text.startswith("Nobody gained the 650,000 XP")
    _, text = wl.sotw_results("Sailing", WEEK, [("1", "a", 900000), ("2", "b", 700000)], 650000, 40, "https://x",
                              "/clan points check")
    assert "Winner: <@1> with 900,000 Sailing XP" in text and "🥈 <@2> · **700,000 XP**" in text


def test_split_message():
    text = "## Title\n" + "\n".join(f"line {i} " + "x" * 90 for i in range(40))
    parts = wl.split_message(text)
    assert len(parts) > 1 and all(len(p) <= 2000 for p in parts) and "\n".join(parts) == text


def test_a_payout_runs_the_automatic_rank_check():
    """A member who reaches Corporal through the weekly points gets it right away."""
    weekly, _ = make_weekly()
    checked = []

    async def after_points(ids):
        checked.append(ids)
    weekly.points.after_points = after_points

    async def run():
        await weekly._sotw_finish(WEEK, datetime.now(timezone.utc), {}, set())
        await asyncio.sleep(0)  # the check runs in the background
    asyncio.run(run())
    assert checked == [{"1"}]
