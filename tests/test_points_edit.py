"""A Boss of the Week post edited while its review waits in Staff approvals (points.update_open_review), with fake
Discord messages (no network). The review follows the edit."""
import asyncio
from types import SimpleNamespace

import discord

from clanbot import point_logic as pl
from clanbot import points as pts
from clanbot import weekly_logic as wl

WEEK = "2026-11-25"
DROPS = [wl.Drop("Royal Titans", "Clue scroll (hard)", 30), wl.Drop("Royal Titans", "Clue scroll (elite)", 65)]
HUGH = pl.Person("3", "hugh man", "me")
TTRAKS = pl.Person("4", "ttraks911", "mention")


class FakeReview:
    def __init__(self, embed, decided=False):
        self.id, self.embeds, self.author = 50, [embed], SimpleNamespace(id=99)
        self.components = [] if decided else ["buttons"]
        self.edits = []
        self.channel = SimpleNamespace(fetch_message=self._fetch)

    async def _fetch(self, _id):
        return self

    async def edit(self, embed=None, view=None):
        self.edits.append(embed)
        self.embeds = [embed]


def review_for(calc, decided=False):
    message = SimpleNamespace(id=2, channel=SimpleNamespace(id=1))
    embed = pts.review_embed(calc, "3", "https://discord.com/channels/9/1/2")
    embed.url = pts.encode_state(message, "3", calc)
    embed.set_image(url="https://cdn.example/shot.png")
    if decided:
        embed.add_field(name="✅ Approved", value="by **Staff**", inline=False)
    return FakeReview(embed, decided)


def botw_calc(item, people):
    drop = next((d for d in DROPS if d.item == item), None)
    points = drop.points if drop else 0
    awards = [pl.Award(HUGH, "receiver")] + [pl.Award(p, "team") for p in people]
    amounts = {"receiver": points, **({"team": wl.team_points(points)} if people else {})}
    summary = f"{drop.boss} · {drop.item}" if drop else f"Royal Titans · {pl.NO_DROP}"
    calc = pl.Calculation(pl.BOTW, pl.BOTW_POINTS, summary, awards, amounts, item=drop.item if drop else "",
                          week=WEEK, wrote=item)
    if drop is None:
        calc.notes.append("❓ No drop on this week's list matches: choose it in the list below, or deny.")
    return calc


def make_points(review, new_calc):
    async def history(limit=300):
        yield review
    p = pts.Points.__new__(pts.Points)
    p._deciding = asyncio.Lock()
    p.client = SimpleNamespace(user=SimpleNamespace(id=99),
                               get_channel=lambda _id: SimpleNamespace(history=history))
    p.config = SimpleNamespace(points_review_channel_id=5, test_submissions=False)

    async def calculate(*_args):
        return new_calc

    async def week_drops(_week):
        return DROPS

    async def no_notes(*_args):
        return []

    async def view(_state):
        return None
    p.calculate, p.week_drops, p._duplicate_notes, p.review_view = calculate, week_drops, no_notes, view
    return p


def edited_post():
    return SimpleNamespace(id=2, channel=SimpleNamespace(id=1), author=SimpleNamespace(id=3, bot=False),
                           content="Loot: Elite clue\nRecipient: me\nIn attendance: <@4>", attachments=[],
                           guild=None, jump_url="https://discord.com/channels/9/1/2")


def test_someone_added_under_in_attendance_updates_the_review():
    review = review_for(botw_calc("Clue scroll (elite)", []))
    p = make_points(review, botw_calc("Clue scroll (elite)", [TTRAKS]))
    assert asyncio.run(p.update_open_review(edited_post(), pl.BOTW)) == "review updated"
    state = pts.decode_state(review.embeds[0].url)
    assert state["awards"] == [("3", "receiver"), ("4", "team")] and state["amounts"] == {"receiver": 65, "team": 33}
    assert "**Team (half)** – 33 BoTW" in review.embeds[0].description
    assert review.embeds[0].image.url == "https://cdn.example/shot.png"  # the screenshot stays
    assert review.embeds[0].fields[-1].name == pts.EDIT_FIELD


def test_the_drop_staff_chose_stays_after_an_edit():
    calc = botw_calc("hard clue?", [])
    review = review_for(calc)
    state = pts.decode_state(review.embeds[0].url)
    state["r"], state["amounts"] = "Royal Titans · Clue scroll (hard)", {"receiver": 30}  # chosen in the list
    review.embeds[0].url = pts.state_url(state)
    p = make_points(review, botw_calc("hard clue?", [TTRAKS]))
    assert asyncio.run(p.update_open_review(edited_post(), pl.BOTW)) == "review updated"
    state = pts.decode_state(review.embeds[0].url)
    assert state["r"] == "Royal Titans · Clue scroll (hard)" and state["amounts"] == {"receiver": 30, "team": 15}
    assert not any(f.name == "Check" for f in review.embeds[0].fields)  # the "choose the drop" note is gone


def test_an_edit_that_changes_nothing_or_a_decided_review_is_left_alone():
    same = botw_calc("Clue scroll (elite)", [TTRAKS])
    review = review_for(same)
    assert asyncio.run(make_points(review, same).update_open_review(edited_post(), pl.BOTW)) == "nothing changed"
    decided = review_for(botw_calc("Clue scroll (elite)", []), decided=True)
    answer = asyncio.run(make_points(decided, same).update_open_review(edited_post(), pl.BOTW))
    assert answer == "no open review" and decided.edits == []


def test_an_edit_that_breaks_the_form_is_noted_on_the_review():
    review = review_for(botw_calc("Clue scroll (elite)", []))
    p = make_points(review, None)

    async def broken(*_args):
        raise pl.WrongTemplate("The field **In attendance** is missing.")
    p.calculate = broken
    assert asyncio.run(p.update_open_review(edited_post(), pl.BOTW)) == "edit has a problem"
    note = review.embeds[0].fields[-1]
    assert note.name == pts.EDIT_FIELD and "In attendance" in note.value
    assert pts.decode_state(review.embeds[0].url)["amounts"] == {"receiver": 65}  # points unchanged


def test_an_edit_after_approval_tells_the_member_once():
    """Edited after approval: a note in the thread to contact Staff; not again on the next edit."""
    review = review_for(botw_calc("Clue scroll (elite)", []), decided=True)
    p = make_points(review, botw_calc("Clue scroll (elite)", [TTRAKS]))
    sent = []

    async def thread_history(limit=10):
        for text in reversed(sent):
            yield SimpleNamespace(author=SimpleNamespace(id=99), content=text)

    async def send(text, allowed_mentions=None):
        sent.append(text)

    async def thread_for(_post):
        return SimpleNamespace(history=thread_history, send=send)
    p.thread_for = thread_for
    post = edited_post()
    post.edited_at = "2026-11-28 12:00"
    assert asyncio.run(p.after_review_edit(post, pl.BOTW)) == "member told"
    assert sent[-1].startswith("✏️ <@3> You edited your post after Staff approved it") and "contact Staff" in sent[-1]
    assert asyncio.run(p.after_review_edit(post, pl.BOTW)) == "already told" and len(sent) == 1
    assert review.edits == []  # the approved review isn't changed
    post.edited_at = None  # Discord adding a link preview isn't the member's edit
    assert asyncio.run(p.after_review_edit(post, pl.BOTW)) == "not an edit"
