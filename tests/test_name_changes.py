"""Name changes from Wise Old Man and from the commands, with a fake sheet, Discord and hiscores."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from clanbot.hiscores import PlayerNotFound
from clanbot.name_changes import NameChanges, wom_changes_to_apply
from clanbot.wom import NameChange


def row(discord_id, rsn, aliases="", status="active"):
    return {"discord_id": str(discord_id), "rsn": rsn, "aliases": aliases, "status": status}


def change(player, old, new, when, status="approved"):
    return NameChange(player_id=player, old_name=old, new_name=new, status=status, created_at=when)


def test_only_the_latest_approved_change_per_player_counts():
    members = [row(1, "alpha"), row(2, "bravo"), row(3, "charlie")]
    changes = [
        change(10, "Alpha", "Beta", "2026-10-01"), change(10, "Beta", "Alpha", "2026-10-05"),  # back and forth
        change(20, "Bravo", "Brave", "2026-10-02"),
        change(30, "Charlie", "Chuck", "2026-10-03", status="pending"),
    ]
    assert [(r["rsn"], new) for r, new in wom_changes_to_apply(changes, members)] == [("bravo", "Brave")]


def test_already_applied_change_is_skipped():
    assert wom_changes_to_apply([change(20, "Bravo", "Brave", "2026-10-02")], [row(2, "brave", "bravo")]) == []


def make(members, hiscores_error=None):
    names = NameChanges.__new__(NameChanges)  # no Discord client needed
    names.config = SimpleNamespace(staff_notify_channel_id=5, wom_group_id=1, guild_id=1)
    names.sheet = SimpleNamespace(members=AsyncMock(return_value=members))
    names.hiscores = SimpleNamespace(levels=AsyncMock(side_effect=hiscores_error, return_value={}))
    names.apps = SimpleNamespace(save_member=AsyncMock(), sync_nickname=AsyncMock())
    names.wom = SimpleNamespace(name_changes=AsyncMock(return_value=[]))
    names._member = AsyncMock(return_value=MagicMock())
    names.notify = AsyncMock()
    names._warned = set()
    return names


def report(names, member_row, new_name):
    reporter = SimpleNamespace(mention="<@9>")
    return asyncio.run(names.report(member_row, new_name, reporter))


def test_reported_change_updates_sheet_nickname_and_tells_staff():
    me = row(1, "old name", "first")
    names = make([me])
    answer = report(names, me, "New Name")
    assert "is now **New Name**" in answer
    assert names.apps.save_member.call_args.args == (1, {"rsn": "New Name", "aliases": "first; old name"})
    assert names.apps.sync_nickname.call_args.args[1] == "New Name"
    assert "Reported by <@9>" in str(names.notify.call_args.args[0].to_dict())


def test_change_back_to_an_old_alias_swaps_the_aliases():
    me = row(1, "between", "first; new name")
    names = make([me])
    report(names, me, "New Name")
    assert names.apps.save_member.call_args.args == (1, {"rsn": "New Name", "aliases": "first; between"})


def test_reported_change_is_refused_when_invalid_taken_same_or_unknown():
    me, other = row(1, "me"), row(2, "taken")
    assert "not a valid" in report(make([me, other]), me, "Way Too Long Name")
    assert "already the name" in report(make([me, other]), me, "ME")
    assert "another clan member" in report(make([me, other]), me, "Taken")
    assert "not found" in report(make([me, other], hiscores_error=PlayerNotFound("x")), me, "Nobody")


def test_wom_change_back_to_an_old_alias_swaps_the_aliases():
    names = make([row(1, "between", "first; new name")])
    names.wom.name_changes.return_value = [change(10, "Between", "New Name", "2026-10-30")]
    asyncio.run(names._check_wom())
    assert names.apps.save_member.call_args.args == (1, {"rsn": "New Name", "aliases": "first; between"})


def test_wom_change_to_a_name_in_use_is_not_applied_and_staff_are_told_once():
    names = make([row(1, "alpha"), row(2, "beta")])
    names.wom.name_changes.return_value = [change(10, "Alpha", "Beta", "2026-10-30")]
    asyncio.run(names._check_wom())
    asyncio.run(names._check_wom())
    names.apps.save_member.assert_not_called()
    assert names.notify.call_count == 1
