"""Security checks from the code review (2026-11-02): the Staff role on every /clan-staff command, the name
lookup that kick/ban use, and pings in messages that repeat a member's text."""
import asyncio
from types import SimpleNamespace

import discord

from clanbot import naming
from clanbot.commands import StaffCheckedTree
from clanbot.points import only
from clanbot.sheets import Sheet


class Response:
    def __init__(self):
        self.sent = []

    async def send_message(self, text, ephemeral=False):
        self.sent.append(text)


def interaction(command_root: str, roles=(), kind=discord.InteractionType.application_command):
    root = SimpleNamespace(name=command_root)
    return SimpleNamespace(command=SimpleNamespace(root_parent=root, name="ban"), type=kind, response=Response(),
                           user=SimpleNamespace(roles=[SimpleNamespace(id=r) for r in roles]))


def check(i):
    return asyncio.run(StaffCheckedTree.interaction_check(SimpleNamespace(staff_role_id=9), i))


def test_every_staff_subcommand_needs_the_staff_role():
    member = interaction(naming.STAFF_COMMAND, roles=[1])
    assert check(member) is False and member.response.sent == ["Only Staff can use this command."]
    assert check(interaction(naming.STAFF_COMMAND, roles=[9])) is True
    assert check(interaction(naming.COMMAND)) is True  # member commands: everyone
    suggestions = interaction(naming.STAFF_COMMAND, kind=discord.InteractionType.autocomplete)
    assert check(suggestions) is False and suggestions.response.sent == []  # no name list for non-Staff


def test_name_lookup_prefers_the_current_name_over_an_old_one():
    rows = [{"discord_id": "1", "rsn": "old guy", "aliases": "zezima", "status": "left"},
            {"discord_id": "2", "rsn": "zezima", "aliases": "", "status": "active"},
            {"discord_id": "3", "rsn": "main", "alts": "alt one", "status": "active"}]
    sheet = Sheet.__new__(Sheet)

    async def members():
        return rows
    sheet.members = members
    assert asyncio.run(sheet.find_member("Zezima"))["discord_id"] == "2"
    assert asyncio.run(sheet.find_member("old guy"))["discord_id"] == "1"
    assert asyncio.run(sheet.find_member("alt_one"))["discord_id"] == "3"


def test_repeated_member_text_can_only_ping_the_member():
    mentions = only("123").to_dict()
    assert mentions["parse"] == [] and mentions["users"] == [123] and "roles" not in mentions
