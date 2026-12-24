"""Runs Applications.submit with a fake Discord and sheet and checks what Staff see in the review."""
import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from clanbot import application_logic as logic
from clanbot.application_logic import AppState
from clanbot.applications import Applications

APPLICANT = 111111111111111111
APPLICATION = "Name (As appears in-game): New Name\nCombat Level: 126"


def run_submit(members: list[dict[str, str]], display_name: str = "New Name"):
    """Returns (review fields by name, save_member calls, nickname edits)."""
    apps = Applications.__new__(Applications)  # no Discord client needed
    apps.config = SimpleNamespace(sheet_writes=True)
    apps._submit_moves = {}
    apps.hiscores = SimpleNamespace(levels=AsyncMock(return_value={"Overall": 2277}))
    apps.sheet = SimpleNamespace(requirements=AsyncMock(return_value=[]), members=AsyncMock(return_value=members),
                                 save_member=AsyncMock())
    apps.state_for = AsyncMock(return_value=AppState(applicant=APPLICANT, status=logic.OPEN, opened=date(2026, 10, 31)))
    apps.set_state = AsyncMock()
    apps._remove_submit_buttons = AsyncMock()
    apps.to_staff = AsyncMock(return_value=SimpleNamespace(jump_url="https://review"))
    apps.notify_staff = AsyncMock()

    async def history(limit):
        yield SimpleNamespace(author=SimpleNamespace(id=APPLICANT), content=APPLICATION, jump_url="https://x")

    interaction = MagicMock()
    interaction.user = MagicMock(spec=discord.Member)
    interaction.user.id = APPLICANT
    interaction.user.display_name = display_name
    interaction.user.edit = AsyncMock()
    interaction.channel.history = history
    interaction.channel.send = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.delete_original_response = AsyncMock()

    asyncio.run(apps.submit(interaction))
    review = apps.to_staff.call_args.kwargs["embed"]
    run_submit.notice = apps.notify_staff.call_args.args[0]
    return ({f.name: f.value for f in review.fields}, apps.sheet.save_member.call_args_list,
            [c.kwargs["nick"] for c in interaction.user.edit.call_args_list])


def row(discord_id, rsn, status, aliases=""):
    return {"discord_id": str(discord_id), "rsn": rsn, "status": status, "aliases": aliases}


def test_new_applicant_has_no_warnings():
    fields, saves, _ = run_submit([row(222, "Someone", "active")])
    assert set(fields) == {"In-game name", "Hiscores"} and not saves


def test_inactive_member_gets_a_warning():
    fields, _, _ = run_submit([row(APPLICANT, "New Name", "inactive")])
    assert fields["Earlier status"] == "⚠️ previously marked inactive"


def test_name_change_updates_sheet_and_keeps_old_name_as_alias():
    fields, saves, _ = run_submit([row(APPLICANT, "Old Name", "kicked", aliases="Older")])
    assert "**Old Name**, now **New Name**" in fields["Name changed"]
    assert "previously kicked" in fields["Earlier status"]
    assert saves[0].args == (APPLICANT, {"rsn": "New Name", "aliases": "older; old name"})


def test_same_name_with_other_spacing_is_no_name_change():
    fields, saves, _ = run_submit([row(APPLICANT, "new_name", "left")])
    assert "Name changed" not in fields and not saves


def test_name_registered_to_someone_else():
    fields, _, _ = run_submit([row(222, "New Name", "active")])
    assert "<@222>" in fields["Name in use"] and "active" in fields["Name in use"]


def test_nickname_follows_the_in_game_name():
    _, _, nicks = run_submit([], display_name="discord_user")
    assert nicks == ["New Name"]
    _, _, nicks = run_submit([], display_name="new name")  # names ignore case
    assert nicks == []


def test_changing_back_to_an_old_name_swaps_the_alias():
    fields, saves, _ = run_submit([row(APPLICANT, "between", "left", aliases="new name; first")])
    assert saves[0].args == (APPLICANT, {"rsn": "New Name", "aliases": "first; between"})


def test_staff_notification_names_the_applicant_and_links_the_review():
    run_submit([])
    assert "New Name" in run_submit.notice and "https://review" in run_submit.notice
