from types import SimpleNamespace

from clanbot import point_logic as pl
from clanbot.points import _changed_amounts, decode_state, encode_state


def test_review_state_round_trip():
    calc = pl.Calculation(pl.LOOT, pl.PVM, "Nex · Torva · sold 84.6m",
                          [pl.Award(pl.Person("11", "zezima", "me"), "receiver"),
                           pl.Award(pl.Person("22", "iron man", "mention"), "split")],
                          {"receiver": 85, "split": 21})
    message = SimpleNamespace(id=999, channel=SimpleNamespace(id=555))
    state = decode_state(encode_state(message, "11", calc))
    assert state["awards"] == [("11", "receiver"), ("22", "split")]
    assert state["amounts"] == {"receiver": 85, "split": 21}
    assert (state["c"], state["m"], state["s"], state["f"], state["t"]) == ("555", "999", "11", "loot", "PvM")
    assert state["r"] == "Nex · Torva · sold 84.6m"
    assert decode_state("https://example.com/x") is None


def test_changed_amounts_note():
    assert _changed_amounts({"receiver": 200, "split": 30}, {"receiver": 150, "split": 30}) == \
        "\nChanged by Staff: Drop receiver 200 → 150"
    assert _changed_amounts({"member": 25}, {"member": 25}) == ""


def test_granted_lines_per_person():
    from clanbot.points import granted_lines
    state = {"t": "PvM", "amounts": {"receiver": 85, "split": 21},
             "awards": [("1", "receiver"), ("2", "split"), ("3", "split")]}
    members = {"1": {"rsn": "bert"}, "2": {"rsn": "iron"}, "3": {"rsn": "nex"}}
    assert granted_lines(state, {"receiver": 85, "split": 21}, members) == [
        "Drop receiver: **85 PvM** – bert", "Per split member: **21 PvM** each – iron, nex"]


def test_a_review_of_a_deleted_post_is_closed_not_approved():
    """A member deleted a post and posted it again; the old review must not give points too."""
    import asyncio
    import discord
    from types import SimpleNamespace
    from clanbot import points as pts

    written, edits = [], []
    state = {"c": "1", "m": "2", "s": "3", "f": "botw", "t": "BoTW", "r": "K'ril Tsutsaroth · Zamorakian spear",
             "awards": [("3", "receiver")], "amounts": {"receiver": 170}, "w": "2026-11-11"}
    embed = discord.Embed(description="x")
    embed.url = pts.state_url(state)

    async def edit(embed=None, view="keep"):
        edits.append((embed, view))
    review = SimpleNamespace(embeds=[embed], edit=edit)
    p = pts.Points.__new__(pts.Points)
    p.sheet = SimpleNamespace(add_botw_entries=lambda e: written.append(e))

    async def gone(_state):
        return None
    p._source = gone
    answer = asyncio.run(p._decide(review, 99, True, None, ""))
    assert answer.startswith("The member deleted this post") and written == []
    assert edits[-1][1] is None and edits[-1][0].fields[-1].name == "❌ Post deleted by the member"


def test_botw_approval_score_only_in_the_thread():
    """The weekly BoTW total isn't shown in Staff approvals; the member still sees it."""
    import asyncio
    import discord
    from types import SimpleNamespace
    from clanbot import points as pts

    state = {"c": "1", "m": "2", "s": "3", "f": "botw", "t": "BoTW", "r": "Royal Titans · Clue scroll (hard)",
             "awards": [("3", "receiver")], "amounts": {"receiver": 30}, "w": "2026-11-25"}
    embed = discord.Embed(description="x")
    embed.url = pts.state_url(state)
    edits, thread_posts = [], []

    async def edit(embed=None, view="keep"):
        edits.append(embed)
    review = SimpleNamespace(embeds=[embed], edit=edit, guild=None)

    async def done(value=None):
        return value

    async def send(text, allowed_mentions=None):
        thread_posts.append(text)

    async def react(_emoji):
        return None
    source = SimpleNamespace(jump_url="https://discord.com/channels/9/1/2", add_reaction=react)
    p = pts.Points.__new__(pts.Points)
    p.sheet = SimpleNamespace(members_cached=lambda: done([{"discord_id": "3", "rsn": "hugh man"}]),
                              add_botw_entries=lambda e: done(["B-000001"]))

    async def found(_state):
        return source

    async def scores(week, people, members):
        return ["hugh man: **30** BoTW points this week"]

    async def thread_for(_post):
        return SimpleNamespace(send=send)
    p._source, p._week_scores, p.thread_for = found, scores, thread_for
    asyncio.run(p._decide(review, 99, True, None, ""))
    approved = edits[-1].fields[-1].value
    assert "Drop receiver: **30 BoTW** – hugh man" in approved and "📊" not in approved
    assert "📊 hugh man: **30** BoTW points this week" in thread_posts[-1]
