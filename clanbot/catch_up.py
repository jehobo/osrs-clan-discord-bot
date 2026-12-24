"""Start-up catch-up: posts made in the submission channels while the bot was offline (Pi down, restart) are
handled once it's back, through the same path as a new post. Runs once per start, after the first on_ready.

A post counts as handled when it has a review in Staff approvals (points or rank request), a ✅/❌ reaction from
the bot, or a feedback thread the bot started. The cut-off is when the bot was last seen working (its newest review
or handled post, at most MAX_AGE back): unhandled posts made after it go through the new-post path, handled posts
edited after it through the edit path (a fixed "❗" post). Earlier posts were seen while the bot ran."""
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord

from . import points as pts
from . import ranks as rk

log = logging.getLogger("clanbot.catch_up")

MAX_AGE = timedelta(days=14)  # never look further back than this


def reviewed_posts(reviews: list[discord.Message], bot_id: int) -> set[int]:
    """Ids of the submission posts and rank requests that have a review among these Staff approvals messages."""
    ids = set()
    for m in reviews:
        if m.author.id != bot_id or not m.embeds:
            continue
        url = m.embeds[0].url
        if (state := pts.decode_state(url)) and str(state.get("m", "")).isdigit():
            ids.add(int(state["m"]))
        elif (state := rk.decode(url)) and str(state.get("p", "")).isdigit():
            ids.add(int(state["p"]))
    return ids


def is_handled(post: discord.Message, bot_id: int, reviewed: set[int]) -> bool:
    """Already seen by the bot: a review, a reaction of the bot (✅ / ❌ / the clan's accepted emoji) or its thread."""
    return (post.id in reviewed or any(r.me for r in post.reactions)
            or (post.thread is not None and post.thread.owner_id == bot_id))


def last_alive(handled_posts: list[discord.Message], reviews: list[discord.Message], bot_id: int,
               since: datetime) -> datetime:
    """When the bot was last seen working: its newest handled post in any submission channel or its newest
    (or last edited) message in Staff approvals; `since` when there is none."""
    times = [p.created_at for p in handled_posts]
    times += [m.edited_at or m.created_at for m in reviews if m.author.id == bot_id]
    return max([since, *times])


def backlog(posts: list[discord.Message], handled: set[int], cutoff: datetime
            ) -> tuple[list[discord.Message], list[discord.Message]]:
    """(new, edited) for one channel, oldest first: unhandled posts made after the cut-off, and handled posts
    edited after it."""
    new = [p for p in posts if p.created_at > cutoff and p.id not in handled]
    edited = [p for p in posts if p.id in handled and p.edited_at and p.edited_at > cutoff]
    return new, edited


async def catch_up(client, points: pts.Points, ranks) -> str:
    """Handle the backlog of every submission channel; returns a one-line summary for the log."""
    config = points.config
    started = datetime.now(timezone.utc)
    since = started - MAX_AGE
    review_channel = client.get_channel(config.points_review_channel_id or 0)
    if review_channel is None:
        return "Catch-up skipped: Staff approvals channel not found"
    reviews = [m async for m in review_channel.history(limit=None, after=since)]
    reviewed = reviewed_posts(reviews, client.user.id)
    # channel -> the part that handles its posts (points checks its own feature switches in form_of)
    parts = {c: points for c in (config.loot_channel_id, config.community_channel_id, config.learner_channel_id,
                                 config.botw_channel_id) if c and points.form_of(c)}
    if ranks is not None and config.rankup_channel_id and config.on("ranks"):
        parts[config.rankup_channel_id] = ranks
    channels = {}  # channel -> (part, member posts oldest first, handled ids)
    for channel_id, part in parts.items():
        channel = client.get_channel(channel_id)
        if channel is None:
            continue
        posts = [m async for m in channel.history(limit=None, after=since, before=started, oldest_first=True)
                 if not m.author.bot]
        channels[channel] = part, posts, {p.id for p in posts if is_handled(p, client.user.id, reviewed)}
    cutoff = last_alive([p for _, posts, handled in channels.values() for p in posts if p.id in handled],
                        reviews, client.user.id, since)
    counts = []
    for channel, (part, posts, handled) in channels.items():
        new, edited = backlog(posts, handled, cutoff)
        for post in new:
            try:
                await part.on_message(post, wait_for_screenshot=False)
            except Exception:
                log.exception("Catch-up: post %s not handled", post.jump_url)
        for post in edited:
            try:
                await part.on_raw_message_edit(SimpleNamespace(channel_id=channel.id, message_id=post.id))
            except Exception:
                log.exception("Catch-up: edit of %s not handled", post.jump_url)
        if new or edited:
            counts.append(f"#{channel.name}: {len(new)} posts checked, {len(edited)} edits")
    return f"Catch-up since {cutoff:%Y-%m-%d %H:%M} UTC: " + ("; ".join(counts) or "nothing missed")
