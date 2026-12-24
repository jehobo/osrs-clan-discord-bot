"""Alt accounts: kept in the Members tab, column alts; recognised in forms and WOM checks."""
from clanbot import point_logic as pl
from clanbot.name_changes import alt_changes_to_apply, wom_changes_to_apply
from clanbot.names import alt_owner, alts_of, name_owner
from clanbot.wom import NameChange

MEMBERS = [{"discord_id": "1", "rsn": "zezima", "aliases": "old zez", "alts": "zez alt; zez iron",
            "status": "active"},
           {"discord_id": "2", "rsn": "iron ingrid", "aliases": "", "alts": "", "status": "active"}]


def test_alts_are_read_and_owned():
    assert alts_of(MEMBERS[0]) == ["zez alt", "zez iron"] and alts_of(MEMBERS[1]) == []
    assert alt_owner(MEMBERS, "Zez_Iron")["rsn"] == "zezima" and alt_owner(MEMBERS, "zezima") is None
    assert name_owner(MEMBERS, "old zez")["rsn"] == "zezima" and name_owner(MEMBERS, "zez alt")["rsn"] == "zezima"
    assert name_owner(MEMBERS, "someone else") is None


def test_alt_rename_only_updates_the_alts():
    changes = [NameChange(10, "zez iron", "zez hcim", "approved", "2026-11-01"),
               NameChange(11, "old zez", "zezima two", "approved", "2026-11-01")]
    # the main account's rename logic doesn't see alts, and alt renames are separate
    assert wom_changes_to_apply(changes, MEMBERS) == []
    assert [(r["rsn"], old, new) for r, old, new in alt_changes_to_apply(changes, MEMBERS)] == [
        ("zezima", "zez iron", "zez hcim")]


def test_a_chain_of_renames_is_followed_to_the_end():
    from clanbot.name_changes import final_name
    chain = [NameChange(10, "zez iron", "zez hcim", "approved", "2026-11-01"),
             NameChange(10, "zez hcim", "zez gim", "approved", "2026-11-03")]
    assert [(old, new) for _, old, new in alt_changes_to_apply(chain, MEMBERS)] == [("zez iron", "zez gim")]
    main = [NameChange(20, "Zezima", "Zez A", "approved", "2026-11-01"),
            NameChange(20, "Zez A", "Zez B", "approved", "2026-11-02")]
    assert [(r["rsn"], new) for r, new in wom_changes_to_apply(main, MEMBERS)] == [("zezima", "Zez B")]
    # back and forth ends where it started; a pending change doesn't count
    assert final_name("alpha", [NameChange(1, "alpha", "beta", "approved", "2026-10-01"),
                                NameChange(1, "beta", "alpha", "approved", "2026-10-05")]) == "alpha"
    assert final_name("alpha", [NameChange(1, "alpha", "beta", "pending", "2026-10-01")]) == "alpha"
    # someone else used the name before this account got it: that old change doesn't apply
    assert final_name("abc", [NameChange(1, "abc", "def", "approved", "2026-01-01"),
                              NameChange(2, "xyz", "abc", "approved", "2026-06-01")]) == "abc"


def test_alts_outside_the_wom_group_follow_their_own_name_history(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from clanbot.name_changes import NameChanges
    from clanbot.wom import GroupMember
    members = [dict(MEMBERS[0], alts="zez alt; zez iron; never tracked")]
    names = NameChanges.__new__(NameChanges)
    names.config = SimpleNamespace(wom_group_id=1)
    names.sheet = SimpleNamespace(members=AsyncMock(return_value=members), save_member=AsyncMock())
    history = {"zez iron": [NameChange(5, "zez iron", "zez hcim", "approved", "2026-11-05")], "zez alt": [],
               "never tracked": None}
    names.wom = SimpleNamespace(group=AsyncMock(return_value=SimpleNamespace(members=[GroupMember("Zezima", "x")])),
                                player_name_changes=AsyncMock(side_effect=lambda n: history[n]))
    text = asyncio.run(names.check_alts_outside_group(pause=0))
    names.sheet.save_member.assert_awaited_once_with(1, {"alts": "zez alt; zez hcim; never tracked"})
    assert "zezima: alt zez iron → zez hcim" in text and "3 alt(s) outside the WOM group checked;" in text and "1 unknown" in text


def test_a_drop_for_an_alt_counts_for_its_owner():
    assert pl.find_member("Zez Alt", MEMBERS)["discord_id"] == "1"
