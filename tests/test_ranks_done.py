"""Done in-game on an approved rank request (ranks.py), with a fake review message (no network)."""
import asyncio
from types import SimpleNamespace

import discord

from clanbot.ranks import DONE_FIELD, INGAME_FIELD, DoneView, Ranks, encode, waiting_in_game


class FakeReview:
    def __init__(self, embed, components=()):
        self.id, self.embeds, self.components, self.edits = 50, [embed], list(components), []
        self.guild, self.author = None, SimpleNamespace(id=99)

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        if "embed" in kwargs:
            self.embeds = [kwargs["embed"]]
        if "view" in kwargs:
            self.components = [] if kwargs["view"] is None else ["buttons"]


def approved_review():
    embed = discord.Embed(url=encode(m="7", r="Recruit"))
    embed.add_field(name="✅ Approved", value="by **Staff**", inline=False)
    embed.add_field(name=INGAME_FIELD, value="Give **ttraks911** the **Recruit** rank in game, then press "
                                             "**Done in-game**", inline=False)
    return FakeReview(embed, ["buttons"])


def make_ranks():
    client = SimpleNamespace(get_channel=lambda _id: None, user=SimpleNamespace(id=99))
    config = SimpleNamespace(points_review_channel_id=None, rankup_channel_id=None)
    sheet = SimpleNamespace(ranks=lambda: asyncio.sleep(0, []))
    return Ranks(client, config, sheet, None, None)


def test_second_approve_click_keeps_done_button():
    """A second Approve click took "Done in-game" away before the rank was set in game."""
    async def run():
        ranks, review = make_ranks(), approved_review()
        answer = await ranks._approve(review, 1)
        return answer, review
    answer, review = asyncio.run(run())
    assert answer == "Already handled by another Staff member."
    assert isinstance(review.edits[-1]["view"], DoneView)


def test_done_replaces_the_instruction_with_who_did_it():
    """After Done in-game the review says who set the rank, not "press Done in-game"."""
    async def run():
        ranks, review = make_ranks(), approved_review()
        answer = await ranks._done(review, 1)
        return answer, review
    answer, review = asyncio.run(run())
    names = [f.name for f in review.embeds[0].fields]
    assert answer == "Done" and review.components == []
    assert INGAME_FIELD not in names and names[-1] == DONE_FIELD
    assert review.embeds[0].fields[-1].value.startswith("**Recruit** rank set in game by **1 (not in the server)**")
    assert not waiting_in_game(review.embeds[0])


def test_old_approved_request_gets_no_done_button():
    """Requests approved before the in-game step moved onto the review (2026-11-09) had a separate reminder."""
    embed = discord.Embed(url=encode(m="7", r="Recruit"))
    embed.add_field(name="✅ Approved", value="by **Staff**", inline=False)
    assert not waiting_in_game(embed)
    assert waiting_in_game(approved_review().embeds[0])
