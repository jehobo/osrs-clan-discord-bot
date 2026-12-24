"""Start-up catch-up (catch_up.py): which posts count as handled and which are taken up again, with fake Discord
messages (no network)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from clanbot import catch_up as cu
from clanbot import points as pts
from clanbot import ranks as rk

BOT = 99
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def post(id, minutes=0, reactions=(), thread_owner=None, edited=None):
    return SimpleNamespace(id=id, created_at=T0 + timedelta(minutes=minutes), edited_at=edited,
                           reactions=[SimpleNamespace(me=me) for me in reactions],
                           thread=SimpleNamespace(owner_id=thread_owner) if thread_owner else None)


def review(url, author=BOT):
    return SimpleNamespace(author=SimpleNamespace(id=author), embeds=[SimpleNamespace(url=url)])


def test_reviewed_posts_reads_points_and_rank_reviews():
    points_url = pts.state_url({"c": 1, "m": 11, "s": "3", "f": "loot", "t": "PvM", "awards": [], "amounts": {},
                                "r": "x"})
    rank_url = rk.encode(m="3", r="Captain", c=2, p=22)
    reviews = [review(points_url), review(rank_url), review(points_url.replace("m=11", "m=33"), author=5),
               review("https://example.com/other"), SimpleNamespace(author=SimpleNamespace(id=BOT), embeds=[])]
    assert cu.reviewed_posts(reviews, BOT) == {11, 22}


def test_is_handled():
    assert cu.is_handled(post(1), BOT, {1})
    assert cu.is_handled(post(2, reactions=[True]), BOT, set())       # the bot's ✅ / ❌
    assert cu.is_handled(post(3, thread_owner=BOT), BOT, set())       # the bot's feedback thread
    assert not cu.is_handled(post(4, reactions=[False]), BOT, set())  # only a member's reaction
    assert not cu.is_handled(post(5, thread_owner=7), BOT, set())     # a thread a member started
    assert not cu.is_handled(post(6), BOT, set())


def test_last_alive_is_the_newest_sign_of_the_bot():
    since = T0 - cu.MAX_AGE
    handled = [post(1, 0), post(2, 30)]
    own = SimpleNamespace(author=SimpleNamespace(id=BOT), created_at=T0 + timedelta(minutes=10),
                          edited_at=T0 + timedelta(minutes=50))  # a review Staff decided later
    other = SimpleNamespace(author=SimpleNamespace(id=5), created_at=T0 + timedelta(hours=5), edited_at=None)
    assert cu.last_alive(handled, [own, other], BOT, since) == T0 + timedelta(minutes=50)
    assert cu.last_alive([], [], BOT, since) == since  # nothing at all: the whole window


def test_backlog_takes_unhandled_posts_after_the_cutoff():
    posts = [post(1, 0), post(2, 1), post(3, 2), post(4, 3), post(5, 4)]
    new, edited = cu.backlog(posts, {1, 3}, T0 + timedelta(minutes=2))
    assert [p.id for p in new] == [4, 5]  # 2 was seen while the bot ran (chat, or not a form)
    assert edited == []


def test_backlog_edits_after_the_cutoff():
    posts = [post(1, 0, edited=T0 + timedelta(minutes=10)), post(2, 5, edited=T0 + timedelta(minutes=3)),
             post(3, 6), post(4, 7, edited=T0 + timedelta(minutes=20))]
    new, edited = cu.backlog(posts, {1, 2, 3}, T0 + timedelta(minutes=6))
    assert [p.id for p in new] == [4]
    assert [p.id for p in edited] == [1]  # post 2 was edited while the bot still ran; 4 goes as a new post
