"""The monthly private rank message (ranks.py) with a fake sheet and fake Discord members (no network)."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import discord

from clanbot.ranks import Ranks
from tests.test_rank_logic import ROWS

MEMBERS = [{"discord_id": "1", "rsn": "zezima", "rank": "Sergeant", "status": "active"},      # reaches Captain
           {"discord_id": "2", "rsn": "iron ingrid", "rank": "Recruit", "status": "active"},  # only Sergeant points
           {"discord_id": "3", "rsn": "trial tim", "rank": "Minion", "status": "trial"},      # trial: never
           {"discord_id": "4", "rsn": "boss lady", "rank": "Staff", "status": "active"},      # Staff: never
           {"discord_id": "5", "rsn": "shy sam", "rank": "Sergeant", "status": "active"},     # DMs closed
           {"discord_id": "6", "rsn": "waiting will", "rank": "Sergeant", "status": "active"}]  # open request
TOTALS = {str(i): {"discord_id": str(i), "pvm_total": "800", "community_total": "600"} for i in range(1, 7)}
TOTALS["2"] = {"discord_id": "2", "pvm_total": "250", "community_total": "160"}


class FakeMember:
    def __init__(self, refuse=False):
        self.sent, self.refuse = [], refuse

    async def send(self, text):
        if self.refuse:
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages")
        self.sent.append(text)


async def _done(value):
    return value


def test_monthly_message_goes_to_active_members_with_every_rank_in_between():
    people = {i: FakeMember(refuse=(i == 5)) for i in range(1, 7)}
    log = []
    sheet = SimpleNamespace(weekly_log=lambda: _done([]), ranks=lambda: _done(ROWS), members=lambda: _done(MEMBERS),
                            totals=lambda: _done(list(TOTALS.values())),
                            add_weekly_log=lambda *a: _done(log.append(a)))
    ranks = Ranks.__new__(Ranks)
    ranks.sheet, ranks.config = sheet, SimpleNamespace(rankup_channel_id=9, guild_id=1)
    ranks.client = SimpleNamespace(get_guild=lambda _id: SimpleNamespace(get_member=lambda i: people.get(i)))
    ranks.open_requests = lambda: _done({"6"})
    result = asyncio.run(ranks.monthly_reminders(datetime(2026, 12, 1, 3, 30, tzinfo=timezone.utc)))
    assert result == "1 rank reminder(s) sent privately, 1 not delivered (privacy settings)."
    text = people[1].sent[0]
    assert "**Lieutenant**:" in text and "General" not in text  # every rank in between
    assert "**<:rank_captain:5> Captain**:" in text  # with the rank icon where the Ranks tab has one
    assert all(not people[i].sent for i in (2, 3, 4, 5, 6))
    assert log == [("2026-12-01", "rank_reminders", "1 sent, 1 refused")]
    # not on another day, and only once a month
    later = asyncio.run(ranks.monthly_reminders(datetime(2026, 12, 2, tzinfo=timezone.utc)))
    assert later == "Only on the 1st of the month."
    sheet.weekly_log = lambda: _done([{"week_start": "2026-12-01", "step": "rank_reminders"}])
    again = asyncio.run(ranks.monthly_reminders(datetime(2026, 12, 1, tzinfo=timezone.utc)))
    assert again == "Already sent this month."


def test_monthly_congratulations_in_general_chat():
    posted, log = [], []

    class Channel:
        async def send(self, text, allowed_mentions=None):
            posted.append(text)
    history = [{"date": "2026-11-12 20:00", "discord_id": "1", "rsn": "zezima", "from_rank": "Sergeant",
                "to_rank": "Lieutenant"}]
    maxed = [{"discord_id": "2", "rsn": "iron ingrid", "status": "active", "maxed": "2026-11-15"},
             {"discord_id": "3", "rsn": "new nora", "status": "active", "maxed": "already maxed"}]
    sheet = SimpleNamespace(weekly_log=lambda: _done([]), ranks=lambda: _done(ROWS), members=lambda: _done(maxed),
                            rank_history=lambda: _done(history), add_weekly_log=lambda *a: _done(log.append(a)))
    ranks = Ranks.__new__(Ranks)
    ranks.sheet, ranks.config = sheet, SimpleNamespace(general_channel_id=7)
    ranks.client = SimpleNamespace(get_channel=lambda _id: Channel())
    result = asyncio.run(ranks.monthly_congratulations(datetime(2026, 12, 1, 3, 30, tzinfo=timezone.utc)))
    assert result == "Congratulations posted in general chat: 1 rank-up(s), 1 maxed."
    assert posted == ["🎖️ **Rank-ups in November**\nCongratulations to everyone who ranked up last month! 🎉\n"
                      "• <@1> zezima: Sergeant → **Lieutenant**\n\n"
                      "👑 **Maxed in November**\nCongratulations, you just maxed on OSRS! Now you can finally play the "
                      "game. 🎉\n• <@2> iron ingrid"]  # new nora joined maxed: not listed
    assert log == [("2026-12-01", "rankups_posted", "1 rank-up(s), 1 maxed")]
    january = asyncio.run(ranks.monthly_congratulations(datetime(2027, 1, 1, tzinfo=timezone.utc)))
    assert january == "No rank-ups and nobody maxed last month."  # December: nothing, so no message at all
    # a month with only maxed members: only that section
    posted.clear()
    maxed[1]["maxed"] = "2027-01-03"
    asyncio.run(ranks.monthly_congratulations(datetime(2027, 2, 1, tzinfo=timezone.utc)))
    assert posted == ["👑 **Maxed in January**\nCongratulations, you just maxed on OSRS! Now you can finally play the "
                      "game. 🎉\n• <@3> new nora"]


def test_rank_overview_shows_the_rank_icons():
    sheet = SimpleNamespace(ranks=lambda: _done(ROWS),
                            totals_for=lambda _id: _done({"pvm_total": "800", "community_total": "600"}))
    ranks = Ranks.__new__(Ranks)
    ranks.sheet, ranks.config = sheet, SimpleNamespace(rankup_channel_id=9)
    ranks.profile = lambda rsn: _done((2100, {}, ""))
    embed = asyncio.run(ranks.overview({"discord_id": "1", "rsn": "zezima", "rank": "Lieutenant"}))
    captain = {f.name: f.value for f in embed.fields}["Captain"]
    assert captain.startswith("<:rank_captain:5> ✅")  # the icon in front of the requirements
    assert "Current rank: **Lieutenant**" in embed.description  # no icon in the Ranks tab rows for Lieutenant


def test_a_long_month_of_rank_ups_goes_over_more_messages():
    """23 rank-ups with icons were cut off at 2000 characters, mid-line; now every line is in."""
    posted = []

    class Channel:
        async def send(self, text, allowed_mentions=None):
            posted.append(text)
    history = [{"date": "2026-11-12 20:00", "discord_id": str(100000000000000000 + i), "rsn": f"member number {i}",
                "from_rank": "Sergeant", "to_rank": "Lieutenant"} for i in range(40)]
    sheet = SimpleNamespace(weekly_log=lambda: _done([]), ranks=lambda: _done(ROWS), members=lambda: _done([]),
                            rank_history=lambda: _done(history), add_weekly_log=lambda *a: _done(None))
    ranks = Ranks.__new__(Ranks)
    ranks.sheet, ranks.config = sheet, SimpleNamespace(general_channel_id=7)
    ranks.client = SimpleNamespace(get_channel=lambda _id: Channel())
    asyncio.run(ranks.monthly_congratulations(datetime(2026, 12, 1, 3, 30, tzinfo=timezone.utc)))
    assert len(posted) > 1 and all(len(p) <= 2000 for p in posted)
    lines = "\n".join(posted).split("\n")
    assert all(f"member number {i}: Sergeant → **Lieutenant**" in "\n".join(lines) for i in range(40))
