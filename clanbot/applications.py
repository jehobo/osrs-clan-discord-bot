"""Application flow: private channel per applicant, hiscores check, staff
decisions.

Discord allows only ~2 channel name/topic edits per 10 minutes, so the state lives in the
status embed of the bot's first message (as its invisible link; message edits are not limited
like that), the topic only holds the applicant ID (set once at creation), and renames run in
the background.

Messages (section 10, item 15): everything for Staff (review with the decision buttons, earlier
statuses, in-game tasks, Staff reminders) goes to a private "Staff notes" thread in the channel,
which the applicant can't see. The applicant gets one message per event in the channel itself.
A Staff decision turns the review message into the result, with the in-game task and its
Done in-game button.

The steps: applicant clicks "Open application" -> private channel with the template -> applicant posts it and
clicks "Submit for review" -> hiscores check, review for Staff -> Staff click Accept / Accept on trial / Deny /
Request more info. A background sweep sends reminders and deletes old or abandoned channels."""
import asyncio
import functools
import logging
from datetime import date, datetime, time, timezone
from typing import Awaitable, Callable

import discord
from discord.ext import tasks

from . import application_logic as logic
from .application_logic import AppState
from .config import Config, has_staff_role
from .hiscores import Hiscores, HiscoresUnavailable, PlayerNotFound
from .names import same_name
from .sheets import Sheet
from . import naming

log = logging.getLogger("clanbot.applications")

# who a message may notify: Staff role and people, or only people (never @everyone)
ROLE_PINGS = discord.AllowedMentions(roles=True, users=True, everyone=False)
USER_PINGS = discord.AllowedMentions(roles=False, users=True, everyone=False)

# embed fields kept when a Staff message is turned into the next step
CARRIED_FIELDS = ("In-game name", "Hiscores", "Earlier status", "Name changed", "Name in use")
INGAME_FIELD = "Staff in-game"  # the embed field with what Staff still have to do in-game
STAFF_THREAD = "Staff notes"
SUBMIT_PROMPT = "When your application is complete, click **Submit for review**."
SUBMIT_MOVE_DELAY = 5  # seconds; applicants often post the template and screenshots right after each other


def today() -> date:
    """Today's date in UTC (all application dates use UTC)."""
    return datetime.now(timezone.utc).date()


def when(day: date, style: str = "R") -> str:
    """Discord timestamp, shown in each reader's own time zone ("in 5 days", or "D": the date)."""
    return discord.utils.format_dt(datetime.combine(day, time(), timezone.utc), style)


def now_stamp() -> str:
    """'now' as a Discord timestamp (shown as e.g. "5 minutes ago")."""
    return discord.utils.format_dt(datetime.now(timezone.utc), "R")


def has_button(message: discord.Message, custom_id: str) -> bool:
    """Does the message have this button (e.g. "app:submit")?"""
    return any(getattr(c, "custom_id", None) == custom_id
               for row in message.components for c in getattr(row, "children", []))


def jump_view(channel: discord.TextChannel) -> discord.ui.View:
    """Bots can't switch the user's screen; a link button to the channel is the closest thing."""
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Go to your application", url=channel.jump_url))
    return view


def app_channel(channel) -> discord.TextChannel:
    """Staff buttons live in the Staff notes thread; the application itself is its parent channel."""
    return channel.parent if isinstance(channel, discord.Thread) else channel


_DECIDING: set[int] = set()  # application channels where a decision is being made right now


def one_at_a_time(method):
    """A decision on an application (two Staff clicking at once): while one runs, a second click on the same
    application is told to wait; afterwards it sees the new status and is refused."""
    @functools.wraps(method)
    async def run(self, interaction: discord.Interaction, *args, **kwargs):
        key = getattr(app_channel(interaction.channel), "id", 0)
        if key in _DECIDING:
            if not interaction.response.is_done():
                await interaction.response.send_message("Another decision on this application is being made right "
                                                        "now; try again in a moment.", ephemeral=True)
            return
        _DECIDING.add(key)
        try:
            return await method(self, interaction, *args, **kwargs)
        finally:
            _DECIDING.discard(key)
    return run


class Applications:
    """Everything about applications: the buttons' actions, the messages, and the background sweep."""

    def __init__(self, client: discord.Client, config: Config, sheet: Sheet, hiscores: Hiscores):
        self.client = client
        self.config = config
        self.sheet = sheet
        self.hiscores = hiscores
        self.sweep = tasks.loop(minutes=config.sweep_minutes)(self._sweep)
        self.sweep.before_loop(self.client.wait_until_ready)
        self._pending_names: dict[int, str] = {}  # channel id -> name it should get next (see rename)
        self._renaming: set[int] = set()  # channels whose rename is running right now
        self._submit_moves: dict[int, asyncio.Task] = {}  # channel id -> waiting "move the Submit button" task

    def register_views(self):
        """Buttons keep working after a restart because their custom_ids are fixed."""
        for view in (OpenView(self), SubmitView(self), ReviewView(self), TrialView(self), InGameView(self)):
            self.client.add_view(view)

    # ---------- helpers ----------

    def guild(self) -> discord.Guild:
        """The clan's Discord server."""
        return self.client.get_guild(self.config.guild_id)

    def category(self) -> discord.CategoryChannel:
        """The channel category where application channels are created."""
        category = self.guild().get_channel(self.config.application_category_id)
        if not isinstance(category, discord.CategoryChannel):
            raise RuntimeError("APPLICATION_CATEGORY_ID is not a category in this server")
        return category

    def staff_role(self) -> discord.Role:
        return self.guild().get_role(self.config.staff_role_id)

    def is_staff(self, user: discord.abc.User) -> bool:
        return has_staff_role(user, self.config.staff_role_id)

    def channels_of(self, applicant: int | None = None) -> list[discord.TextChannel]:
        """Application channels (all, or of one applicant), recognised by their topic."""
        result = []
        for channel in self.category().text_channels:
            owner = logic.applicant_from_topic(channel.topic)
            if owner is not None and (applicant is None or owner == applicant):
                result.append(channel)
        return result

    async def channels(self, applicant: int | None = None) -> list[tuple[discord.TextChannel, AppState]]:
        """Application channels with their state (reads each channel's first message)."""
        result = []
        for channel in self.channels_of(applicant):
            state = await self.load(channel)
            if state is not None:
                result.append((channel, state))
        return result

    async def state_message(self, channel: discord.TextChannel) -> discord.Message | None:
        """The bot's first message in the channel (welcome + status embed), which holds the state."""
        async for message in channel.history(limit=1, oldest_first=True):
            if message.author.id == self.client.user.id and message.embeds:
                return message
        return None

    async def load(self, channel: discord.TextChannel) -> AppState | None:
        """The application's state (status, applicant, dates...), or None if it isn't an application channel."""
        message = await self.state_message(channel)
        if message is None:
            return None
        embed = message.embeds[0]
        # channels opened before the hidden link kept the state as footer text
        return AppState.from_url(embed.url) or AppState.from_topic(embed.footer.text)

    async def set_state(self, channel: discord.TextChannel, state: AppState, name_status: str | None = None):
        """Save the state in the status embed (the applicant sees the new status there); with name_status the
        channel is also renamed, e.g. to accepted-zezima."""
        message = await self.state_message(channel)
        await message.edit(embed=state_embed(state))
        if name_status:
            self.rename(channel, logic.channel_name(name_status, state.rsn or channel.name))

    def rename(self, channel: discord.TextChannel, name: str):
        """Rename in the background; when renames pile up only the latest name is applied."""
        self._pending_names[channel.id] = name
        if channel.id not in self._renaming:
            self._renaming.add(channel.id)
            asyncio.create_task(self._rename_worker(channel))

    async def _rename_worker(self, channel: discord.TextChannel):
        """Runs in the background: applies the waiting name(s) one after another (Discord may make it wait)."""
        try:
            while channel.id in self._pending_names:
                name = self._pending_names.pop(channel.id)
                await channel.edit(name=name)  # discord.py waits by itself when rate limited
        except discord.NotFound:
            pass  # channel was deleted meanwhile
        except Exception:
            log.exception("Renaming %s failed", channel)
        finally:
            self._renaming.discard(channel.id)
            self._pending_names.pop(channel.id, None)

    async def require_staff(self, interaction: discord.Interaction) -> bool:
        """Staff-only buttons: True for Staff; anyone else gets a message only they can see."""
        if self.is_staff(interaction.user):
            return True
        await interaction.response.send_message("Only Staff can use this button.", ephemeral=True)
        return False

    async def state_for(self, interaction: discord.Interaction, allowed: set[str]) -> AppState | None:
        """The state of the application where a button was clicked, if its status allows that button; otherwise
        the clicker is told why not and None is returned.
        Call after deferring: loading the state is an API call, and Discord wants an answer within 3 s."""
        channel = app_channel(interaction.channel)
        is_app = logic.applicant_from_topic(getattr(channel, "topic", None)) is not None
        state = await self.load(channel) if is_app else None
        if state is None:
            await interaction.followup.send("This is not an application channel.", ephemeral=True)
            return None
        if state.status not in allowed:
            await interaction.followup.send(f"Not possible: this application is **{state.status}**.", ephemeral=True)
            return None
        return state

    async def applicant(self, state: AppState) -> discord.Member | None:
        """The applicant in the Discord server, or None if they left."""
        guild = self.guild()
        member = guild.get_member(state.applicant)
        if member is None:
            try:
                member = await guild.fetch_member(state.applicant)
            except discord.NotFound:
                return None
        return member

    async def save_member(self, discord_id: int, fields: dict[str, str]):
        """Write to the member's row in the Members tab (also used by name changes); skipped when the
        SHEET_WRITES test switch is off."""
        if not self.config.sheet_writes:
            log.info("SHEET_WRITES is off: not saving %s to the Members tab: %s", discord_id, fields)
            return
        await self.sheet.save_member(discord_id, fields)

    async def staff_thread(self, channel: discord.TextChannel) -> discord.Thread:
        """The private "Staff notes" thread of an application channel. The applicant can't see it;
        pinging the Staff role in it adds the Staff members."""
        for thread in channel.threads:
            if thread.name == STAFF_THREAD:
                return thread
        # threads archive after 7 days without messages (trials last longer)
        async for thread in channel.archived_threads(private=True, joined=True):
            if thread.name == STAFF_THREAD:
                return thread
        return await channel.create_thread(name=STAFF_THREAD, type=discord.ChannelType.private_thread,
                                           invitable=False, auto_archive_duration=10080)

    async def to_staff(self, channel: discord.TextChannel, text: str = "", **kwargs) -> discord.Message:
        """Post in the Staff notes thread, pinging the Staff role."""
        thread = await self.staff_thread(channel)
        return await thread.send(f"{self.staff_role().mention} {text}".strip(), allowed_mentions=ROLE_PINGS, **kwargs)

    async def to_applicant(self, channel: discord.TextChannel, state: AppState, embed: discord.Embed,
                           view: discord.ui.View | None = None):
        """Post in the application channel, pinging the applicant."""
        await channel.send(f"<@{state.applicant}>", embed=embed, view=view or discord.utils.MISSING,
                           allowed_mentions=USER_PINGS)

    async def notify_staff(self, text: str):
        """A short notice in the staff notifications channel (no pings), so new applications are easy to spot."""
        channel = self.client.get_channel(self.config.staff_notify_channel_id or 0)
        if channel is None:
            log.warning("STAFF_NOTIFY_CHANNEL_ID not set or not found; notice not posted: %s", text)
            return
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())

    # ---------- the Submit for review button follows the applicant's latest message ----------

    async def on_message(self, message: discord.Message):
        """Every new message: when the applicant posts in their own channel, the Submit button is moved below it
        (so it's always at the bottom)."""
        channel = message.channel
        if message.author.bot or not isinstance(channel, discord.TextChannel):
            return
        if logic.applicant_from_topic(channel.topic) != message.author.id:
            return
        # wait until the applicant stops posting, then move the button once
        previous = self._submit_moves.pop(channel.id, None)
        if previous:
            previous.cancel()
        self._submit_moves[channel.id] = asyncio.create_task(self._move_submit(channel))

    async def _move_submit(self, channel: discord.TextChannel):
        """Wait a few seconds, then remove the old Submit button and post a new one at the bottom.
        Cancelled (and started again) when the applicant posts again within those seconds."""
        try:
            await asyncio.sleep(SUBMIT_MOVE_DELAY)
            state = await self.load(channel)
            # only while the button is active: before the first submit, or after Staff asked for more info
            if state is None or state.status not in logic.WAITING_ON_APPLICANT:
                return
            await self._remove_submit_buttons(channel)
            await channel.send(SUBMIT_PROMPT, view=SubmitView(self))
        except asyncio.CancelledError:
            pass
        except discord.NotFound:
            pass  # channel was deleted meanwhile
        except Exception:
            log.exception("Moving the submit button in %s failed", channel)
        finally:
            if self._submit_moves.get(channel.id) is asyncio.current_task():
                del self._submit_moves[channel.id]

    async def _remove_submit_buttons(self, channel: discord.TextChannel):
        """Delete earlier submit prompts; other messages (welcome, info request) only lose the button."""
        async for message in channel.history(limit=200):
            if message.author.id != self.client.user.id or not has_button(message, "app:submit"):
                continue
            if message.content == SUBMIT_PROMPT and not message.embeds:
                await message.delete()
            else:
                await message.edit(view=None)

    # ---------- applicant: open ----------

    async def open(self, interaction: discord.Interaction):
        """Someone clicked "Open application": create their private channel with the template and the Submit
        button, unless they already have an open application or are already a member."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        user = interaction.user
        for channel, state in await self.channels(user.id):
            if state.status in logic.IN_PROGRESS:
                await interaction.followup.send(f"You already have an open application: {channel.mention}",
                                                view=jump_view(channel), ephemeral=True)
                return
        row = await self.sheet.member_by_discord_id(user.id)
        # with sheet writes off (testing), accepted testers stay out of the sheet, so the row can be outdated
        if row and row.get("status") == "banned":  # banned: they may not re-apply
            await interaction.followup.send(f"You can't apply to {naming.CLAN_NAME}.", ephemeral=True)
            return
        if self.config.sheet_writes and row and row.get("status") in ("active", "trial"):
            await interaction.followup.send(f"You are already a member of {naming.CLAN_NAME}.", ephemeral=True)
            return

        # who can see the channel: the applicant, Staff and the bot; nobody else
        guild = self.guild()
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True,
                                              embed_links=True, read_message_history=True),
            self.staff_role(): discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                           attach_files=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True,
                                                  read_message_history=True, embed_links=True,
                                                  create_private_threads=True, send_messages_in_threads=True),
        }
        state = AppState(applicant=user.id, status=logic.OPEN, opened=today())
        channel = await self.category().create_text_channel(
            logic.channel_name("open-application", user.name), topic=logic.applicant_topic(user.id),
            overwrites=overwrites,
            reason=f"Application of {user}")
        # this first message holds the state (status embed); keep it as the oldest message
        await channel.send(
            f"Welcome {user.mention}! To apply:\n"
            "1. Copy the template below, fill it in and **send it as a message in this channel**.\n"
            "2. Upload the screenshots (gear, skills, prayer book) with your in-game name visible.\n"
            "3. Click **Submit for review**.\n"
            f"```\n{logic.TEMPLATE}\n```",
            embed=state_embed(state), view=SubmitView(self))
        await interaction.followup.send(f"Your application channel: {channel.mention}", view=jump_view(channel),
                                        ephemeral=True)

    # ---------- applicant: submit ----------

    @one_at_a_time
    async def submit(self, interaction: discord.Interaction):
        """The applicant clicked "Submit for review": find their filled-in template, check the name on the
        hiscores and against the level requirements, update the sheet if they changed name, and post the review
        with the decision buttons for Staff in the Staff notes thread."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        state = await self.state_for(interaction, logic.WAITING_ON_APPLICANT | {logic.SUBMITTED})
        if state is None:
            return
        if interaction.user.id != state.applicant:
            await interaction.followup.send("Only the applicant can submit this application.", ephemeral=True)
            return
        if state.status == logic.SUBMITTED:
            await interaction.followup.send("Already submitted – Staff will review it.", ephemeral=True)
            return
        channel = interaction.channel

        # the applicant's latest message with the name line is the application
        application = None
        async for message in channel.history(limit=100):
            if message.author.id == state.applicant and logic.has_rsn_line(message.content):
                application = message
                break
        if application is None:
            await interaction.followup.send(
                "I can't find your application. Send the filled-in template as a message in this channel first.",
                ephemeral=True)
            return
        rsn, problem = logic.extract_rsn(application.content)
        if rsn is None:
            await interaction.followup.send(f"{problem} Please edit your application and submit again.", ephemeral=True)
            return

        try:
            levels = await self.hiscores.levels(rsn)
        except PlayerNotFound:
            await interaction.followup.send(
                f"`{rsn}` was not found on the OSRS hiscores. Check the spelling of your in-game name, "
                "edit your application and submit again.", ephemeral=True)
            return
        except HiscoresUnavailable as e:
            log.warning("Hiscores unavailable: %s", e)
            await interaction.followup.send("The OSRS hiscores are not reachable right now. Please try again later.",
                                            ephemeral=True)
            return

        below = logic.below_requirements(levels, await self.sheet.requirements())
        hiscores = ("✅ Meets the level requirements" if not below
                    else f"⚠️ Below the requirements for: {', '.join(below)}")

        state.status = logic.SUBMITTED
        state.rsn = rsn
        state.reminded = None
        # no rename here: the name only changes on a Staff decision
        await self.set_state(channel, state)
        pending = self._submit_moves.pop(channel.id, None)
        if pending:
            pending.cancel()
        await self._remove_submit_buttons(channel)
        await channel.send(embed=status_embed(logic.SUBMITTED, "Application submitted",
                                              "Staff have been notified and will review your application. "
                                              "You'll hear back in this channel: accepted, accepted on trial, "
                                              "or a request for more information."))

        # the review for Staff, with warnings from the sheet (earlier status, name change, name of someone else)
        review = status_embed(logic.SUBMITTED, "New application",
                              f"<@{state.applicant}> applied · [go to the application]({application.jump_url})")
        review.add_field(name="In-game name", value=rsn)
        review.add_field(name="Hiscores", value=hiscores)
        members = await self.sheet.members()
        row = next((r for r in members if r.get("discord_id") == str(state.applicant)), None)
        if row and row.get("status") in logic.PREVIOUS_STATUS_WARNINGS:
            review.add_field(name="Earlier status", value=f"⚠️ {logic.PREVIOUS_STATUS_WARNINGS[row['status']]}",
                             inline=False)
        old_rsn = row.get("rsn", "") if row else ""
        if old_rsn and not same_name(old_rsn, rsn):
            # the hiscores just confirmed the new name, so the sheet follows it; the old one becomes an alias
            await self.save_member(state.applicant, {"rsn": rsn,
                                                     "aliases": logic.rename_aliases(row.get("aliases", ""),
                                                                                     old_rsn, rsn)})
            review.add_field(name="Name changed", inline=False,
                             value=f"ℹ️ In the sheet as **{old_rsn}**, now **{rsn}**. "
                                   "The sheet is updated (old name kept as alias).")
        other = next((r for r in members if r.get("discord_id") != str(state.applicant)
                      and same_name(r.get("rsn", ""), rsn)), None)
        if other:
            review.add_field(name="Name in use", inline=False,
                             value=f"⚠️ **{rsn}** is registered to <@{other.get('discord_id')}> "
                                   f"(status {other.get('status') or 'unknown'}).")
        review_message = await self.to_staff(channel, embed=review, view=ReviewView(self))
        await self.sync_nickname(interaction.user if isinstance(interaction.user, discord.Member) else None, rsn)
        await interaction.delete_original_response()  # the channel message already confirms it
        # last, so a failed notice can't stop the steps above
        await self.notify_staff(f"📝 New application from **{rsn}** (<@{state.applicant}>) · {hiscores} · "
                                f"[open the review]({review_message.jump_url})")

    # ---------- staff decisions ----------

    @one_at_a_time
    async def accept(self, interaction: discord.Interaction):
        """Staff clicked Accept: Recruit role and nickname, Members row (active, Recruit), welcome message, and
        the in-game task (invite, give rank) for Staff. The channel is deleted after 5 days."""
        if not await self.require_staff(interaction):
            return
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.SUBMITTED})
        if state is None:
            return
        member = await self._add_recruit(interaction, state)
        if member is None:
            return
        await self.save_member(state.applicant, self._member_fields(member, state, "active", naming.ACCEPTED_RANK))
        await self._close(interaction, state, logic.ACCEPTED, logic.DELETE_AFTER_ACCEPT,
                          "Accepted", f"Welcome to {naming.CLAN_NAME}!\n\n{logic.ingame_step(naming.ACCEPTED_RANK)}",
                          ingame=logic.ingame_task(state.rsn, naming.ACCEPTED_RANK))

    @one_at_a_time
    async def accept_on_trial(self, interaction: discord.Interaction, missing: str):
        """Staff filled in the "Accept on trial" pop-up (what is missing): Recruit role, Members row (trial,
        Minion), the trial end date for the applicant, and the trial decision buttons for Staff. The channel
        stays until the trial is decided; Staff are pinged after 14 and 30 days."""
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.SUBMITTED})
        if state is None:
            return
        member = await self._add_recruit(interaction, state)
        if member is None:
            return
        fields = self._member_fields(member, state, "trial", naming.TRIAL_RANK)
        fields["trial_missing"] = missing
        await self.save_member(state.applicant, fields)
        state.status = logic.TRIAL
        state.decided = today()
        state.trial_reminded = 0
        channel = app_channel(interaction.channel)
        end = logic.trial_end(state.decided)
        await self.set_state(channel, state)
        self.rename(channel, logic.trial_channel_name(state.rsn, end))
        embed = status_embed(logic.TRIAL, "Accepted on trial",
                             f"Your trial ends on {when(end, 'D')} ({when(end)}). Get **{missing}** before then; "
                             f"proof will be requested.\n\n{logic.ingame_step(naming.TRIAL_RANK)}")
        embed.add_field(name="Handled by", value=interaction.user.mention)
        await self.to_applicant(channel, state, embed)
        await self._staff_result(interaction, logic.TRIAL, "Accepted on trial",
                                 extra={"Missing for the trial": missing,
                                        "Trial ends": f"{when(end, 'D')} ({when(end)}) – Staff are pinged then",
                                        INGAME_FIELD: logic.ingame_task(state.rsn, naming.TRIAL_RANK),
                                        "Trial decision": "Decide with the buttons below after the trial."},
                                 view=TrialView(self))
        if self.config.trial_ping_now:  # testing: send the trial-end ping right away
            await self._trial_ping(channel, f"⏰ the trial of **{state.rsn}** has ended – check it and decide "
                                            "with the buttons of the trial message. *(test: sent right away)*")

    @one_at_a_time
    async def trial_extend(self, interaction: discord.Interaction, days_text: str, reason: str):
        """Staff filled in the "Extend trial" pop-up: the trial gets a new end date (from the
        current end, or from today when it has passed), the channel name follows, the applicant is told, and Staff
        are pinged again on the new end date."""
        days = logic.parse_days(days_text)
        if days is None:
            await interaction.response.send_message(
                f"`{days_text}` isn't a number of days from 1 to {logic.MAX_EXTENSION_DAYS}.", ephemeral=True)
            return
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.TRIAL})
        if state is None:
            return
        old_end = logic.current_trial_end(state)
        state.trial_end = logic.extended_end(old_end, today(), days)
        state.trial_reminded = 0
        channel = app_channel(interaction.channel)
        await self.set_state(channel, state)
        self.rename(channel, logic.trial_channel_name(state.rsn, state.trial_end))
        why = f"\n**Reason:** {reason}" if reason.strip() else ""
        embed = status_embed(logic.TRIAL, "Trial extended",
                             f"Your trial now ends on {when(state.trial_end, 'D')} ({when(state.trial_end)}).{why}")
        embed.add_field(name="Handled by", value=interaction.user.mention)
        await self.to_applicant(channel, state, embed)
        # the trial message shows the new end; a note in the Staff notes thread says who extended it
        message = interaction.message
        if message is not None and message.embeds:
            trial = message.embeds[0]
            for i, field in enumerate(trial.fields):
                if field.name == "Trial ends":
                    trial.set_field_at(i, name="Trial ends", inline=field.inline,
                                       value=f"{when(state.trial_end, 'D')} ({when(state.trial_end)}) – extended "
                                             f"by {days} day(s) by {interaction.user.mention}")
            await message.edit(embed=trial)
        await self.to_staff(channel, f"⏳ Trial of **{state.rsn}** extended by **{days} day(s)** by "
                                     f"{interaction.user.mention}: it now ends on {when(state.trial_end, 'D')} "
                                     f"(was {when(old_end, 'D')}).{why}")

    @one_at_a_time
    async def deny(self, interaction: discord.Interaction, reason: str):
        """Staff filled in the Deny pop-up: the applicant gets the reason; the channel is deleted after 7 days."""
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.SUBMITTED})
        if state is None:
            return
        # denials are never written to the sheet
        await self._close(interaction, state, logic.DENIED, logic.DELETE_AFTER_DENY,
                          "Application denied", f"**Reason:** {reason}")

    @one_at_a_time
    async def request_info(self, interaction: discord.Interaction, needed: str):
        """Staff filled in the "Request more info" pop-up: the applicant is told what's needed and can submit
        again."""
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.SUBMITTED})
        if state is None:
            return
        state.status = logic.INFO_NEEDED
        state.warned = None
        channel = app_channel(interaction.channel)
        await self.set_state(channel, state, logic.INFO_NEEDED)
        embed = status_embed(
            logic.INFO_NEEDED, "More information needed",
            f"{needed}\n\nUpdate your application (edit it or post a new one) and click **Submit for review** again.")
        embed.add_field(name="Requested by", value=interaction.user.mention)
        # the submit button is active again; it moves below the applicant's next messages
        await self.to_applicant(channel, state, embed, view=SubmitView(self))
        await self._staff_result(interaction, logic.INFO_NEEDED, "More information requested", needed,
                                 by="Requested by")

    @one_at_a_time
    async def trial_accept(self, interaction: discord.Interaction):
        """Staff clicked "Trial passed": Members row becomes active / Recruit, welcome message, and the in-game
        task (Minion -> Recruit rank). The channel is deleted after 5 days."""
        if not await self.require_staff(interaction):
            return
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.TRIAL})
        if state is None:
            return
        await self.save_member(state.applicant, {
            "status": "active", "rank": naming.ACCEPTED_RANK, "status_date": today().isoformat(), "trial_missing": ""})
        await self._close(interaction, state, logic.ACCEPTED, logic.DELETE_AFTER_ACCEPT,
                          "Trial passed – accepted",
                          f"Welcome to {naming.CLAN_NAME}!\n\n**Last step, in game:** ask a Staff member who is "
                          f"online to change your rank from **{naming.TRIAL_RANK}** to **{naming.ACCEPTED_RANK}**.",
                          ingame=f"Change **{state.rsn}**'s rank from **{naming.TRIAL_RANK}** to "
                                 f"**{naming.ACCEPTED_RANK}**")

    @one_at_a_time
    async def trial_deny(self, interaction: discord.Interaction, reason: str):
        """Staff filled in the "Deny after trial" pop-up: Recruit role removed (Guest role given if set), Members
        row trial-denied, the reason for the applicant, and the in-game task (remove from the clan)."""
        await interaction.response.defer()
        state = await self.state_for(interaction, {logic.TRIAL})
        if state is None:
            return
        member = await self.applicant(state)
        if member is not None:
            recruit = self.guild().get_role(self.config.recruit_role_id)
            await member.remove_roles(recruit, reason="Trial denied")
            if self.config.guest_role_id:
                await member.add_roles(self.guild().get_role(self.config.guest_role_id), reason="Trial denied")
        await self.save_member(state.applicant, {
            "status": "trial-denied", "status_date": today().isoformat()})
        await self._close(interaction, state, logic.DENIED, logic.DELETE_AFTER_DENY,
                          "Trial denied", f"**Reason:** {reason}",
                          ingame=f"Remove (expel) **{state.rsn}** from the clan")

    async def ingame_done(self, interaction: discord.Interaction):
        """Staff clicked "Done in-game": the in-game task is struck through with who did it and when."""
        if not await self.require_staff(interaction):
            return
        message = interaction.message
        if not message.embeds:  # in-game reminder posted before the message layout changed
            await interaction.response.edit_message(
                content=f"{message.content}\n✅ Done in-game by {interaction.user.mention}", view=None)
            return
        embed = message.embeds[0]
        for i, field in enumerate(embed.fields):
            if field.name == INGAME_FIELD:
                embed.set_field_at(i, name=INGAME_FIELD, inline=field.inline,
                                   value=f"~~{field.value}~~\n✅ Done by {interaction.user.mention} {now_stamp()}")
        # a trial result keeps its trial decision buttons
        trial = has_button(message, "app:trial-accept")
        await interaction.response.edit_message(embed=embed, view=TrialView(self, ingame=False) if trial else None)
        await self._tell_rank_given(app_channel(interaction.channel), interaction.user)

    async def _tell_rank_given(self, channel: discord.TextChannel, staff: discord.abc.User):
        """After "Done in-game": the applicant sees that their in-game rank was given (not after a removal)."""
        if logic.applicant_from_topic(getattr(channel, "topic", None)) is None:
            return  # a kick/ban notice in Staff notifications, not an application
        state = await self.load(channel)
        ranks = {logic.ACCEPTED: naming.ACCEPTED_RANK, logic.TRIAL: naming.TRIAL_RANK}
        rank = ranks.get(state.status) if state else None
        if rank:
            await self.to_applicant(channel, state, status_embed(
                state.status, "Rank given in game",
                f"✅ You now have the **{rank}** rank in game (by {staff.mention})."))

    # ---------- decision helpers ----------

    async def _add_recruit(self, interaction: discord.Interaction, state: AppState) -> discord.Member | None:
        """Give the applicant the Recruit role and their in-game name as nickname; None if they left the server."""
        member = await self.applicant(state)
        if member is None:
            await interaction.followup.send("The applicant is no longer in the Discord server.", ephemeral=True)
            return None
        await member.add_roles(self.guild().get_role(self.config.recruit_role_id), reason="Application accepted")
        await self.sync_nickname(member, state.rsn)
        return member

    async def sync_nickname(self, member: discord.Member | None, rsn: str) -> bool:
        """Server nickname = current in-game name. Call on every submission or RSN change. True if changed."""
        if member is None or not rsn or same_name(member.display_name, rsn):  # names ignore case
            return False
        try:
            await member.edit(nick=rsn, reason="Nickname = in-game name")
            return True
        except discord.Forbidden:
            log.info("Could not set nickname of %s (owner or higher role)", member)
            return False

    def _member_fields(self, member: discord.Member, state: AppState, status: str, rank: str) -> dict[str, str]:
        """The Members-tab columns written for a newly accepted (or trial) member."""
        return {"rsn": state.rsn, "discord_name": member.name, "rank": rank, "status": status,
                "join_date": today().isoformat(), "status_date": today().isoformat(), "trial_missing": ""}

    async def _staff_result(self, interaction: discord.Interaction, status: str, title: str, text: str = "",
                            by: str = "Decided by", extra: dict[str, str] | None = None,
                            view: discord.ui.View | None = None):
        """Turn the Staff message whose button was clicked into the result (in the Staff notes thread)."""
        old = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
        state_desc = old.description if old and old.description else ""
        embed = status_embed(status, title, "\n\n".join(t for t in (state_desc.split("\n\n")[0], text) if t))
        for field in old.fields if old else []:
            if field.name in CARRIED_FIELDS:
                embed.add_field(name=field.name, value=field.value, inline=field.inline)
        embed.add_field(name=by, value=f"{interaction.user.mention} {now_stamp()}", inline=False)
        for name, value in (extra or {}).items():
            embed.add_field(name=name, value=value, inline=False)
        await interaction.message.edit(content=None, embed=embed, view=view)

    async def _close(self, interaction: discord.Interaction, state: AppState, status: str, keep,
                     title: str, text: str, ingame: str | None = None):
        """End an application (accepted or denied): new status, channel deleted after `keep`, the result for
        the applicant, and the review turned into the result for Staff (with the in-game task, if any)."""
        state.status = status
        state.decided = today()
        state.delete_after = today() + keep
        channel = app_channel(interaction.channel)
        await self.set_state(channel, state, status)
        embed = status_embed(status, title, f"{text}\n\n*This channel is deleted {when(state.delete_after)}.*")
        embed.add_field(name="Handled by", value=interaction.user.mention)
        await self.to_applicant(channel, state, embed)
        # Staff see the reason of a denial; the welcome line is only for the applicant
        await self._staff_result(interaction, status, title, text if status == logic.DENIED else "",
                                 extra={INGAME_FIELD: ingame} if ingame else None,
                                 view=InGameView(self) if ingame else None)

    # ---------- background checks ----------

    async def on_member_remove(self, member: discord.Member):
        """Someone left the server: delete their application channel if it wasn't decided yet (trials stay)."""
        if member.guild.id != self.config.guild_id:
            return
        for channel, state in await self.channels(member.id):
            if state.status in logic.WAITING_ON_APPLICANT | {logic.SUBMITTED}:
                await channel.delete(reason="Applicant left the server")

    async def _sweep(self):
        """The background check of all application channels, every APPLICATION_SWEEP_MINUTES (default 4 hours).
        A channel that fails is logged and the others are still checked."""
        try:
            channels = await self.channels()
        except Exception:
            log.exception("Application sweep failed")
            return
        for channel, state in channels:
            try:
                await self._check_channel(channel, state)
            except Exception:
                log.exception("Application sweep failed for #%s", getattr(channel, "name", "?"))

    async def _check_channel(self, channel: discord.TextChannel, state: AppState):
        """One channel in the sweep: delete it when its time is up, warn an inactive applicant (deleted after 7
        days without activity), remind Staff of a review waiting 2+ days, and ping Staff when a trial ends
        (14 days) or is still undecided (30 days). Each reminder is sent once (remembered in the state)."""
        now = today()
        if state.delete_after and now >= state.delete_after:
            await channel.delete(reason="Application retention period over")
            return
        last = await self._last_human_activity(channel) or state.opened
        if state.status in logic.WAITING_ON_APPLICANT:
            if now - last >= logic.APPLICANT_IDLE_DELETE:
                await channel.delete(reason="Application inactive for 7 days")
            elif now - last >= logic.APPLICANT_IDLE_WARN and (state.warned is None or state.warned < last):
                state.warned = now
                await self.set_state(channel, state)
                await channel.send(f"⏰ <@{state.applicant}> no activity for {(now - last).days} days – this "
                                   "application "
                                   f"is deleted {when(last + logic.APPLICANT_IDLE_DELETE)} without activity.",
                                   allowed_mentions=USER_PINGS)
        elif state.status == logic.SUBMITTED:
            since = max(last, state.reminded or last)
            if now - since >= logic.STAFF_IDLE_REMIND:
                state.reminded = now
                await self.set_state(channel, state)
                reminder = await self.to_staff(channel, f"⏰ this application has waited {(now - last).days} days "
                                                        "for a review.")
                await self.notify_staff(f"⏰ The application of **{state.rsn}** has waited {(now - last).days} days "
                                        f"for a review · [open Staff notes]({reminder.jump_url})")
        elif state.status == logic.TRIAL and state.decided:
            end = logic.current_trial_end(state)
            if now >= end + logic.TRIAL_PING_AFTER_END and state.trial_reminded < 30:
                state.trial_reminded = 30
                await self.set_state(channel, state)
                await self._trial_ping(channel, f"⏰ the trial of **{state.rsn}** ended on {when(end, 'D')} "
                                                "and has no decision yet.")
            elif now >= end and state.trial_reminded < 14:
                state.trial_reminded = 14
                await self.set_state(channel, state)
                await self._trial_ping(channel, f"⏰ the trial of **{state.rsn}** has ended – check it and decide "
                                                "with the buttons of the trial message.")

    async def _trial_ping(self, channel: discord.TextChannel, text: str):
        """Staff ping as a reply to the trial message, so its buttons are one click away, with what was missing."""
        thread = await self.staff_thread(channel)
        trial_message = None
        async for message in thread.history(limit=100):
            if message.author.id == self.client.user.id and has_button(message, "app:trial-accept"):
                trial_message = message
                break
        missing = next((f.value for f in trial_message.embeds[0].fields if f.name == "Missing for the trial"), None) \
            if trial_message and trial_message.embeds else None
        if missing:
            text += f"\nMissing at the start: **{missing}**"
        await self.to_staff(channel, text, reference=trial_message or discord.utils.MISSING)

    async def _last_human_activity(self, channel: discord.TextChannel) -> date | None:
        """Date of the latest message by a person (not a bot) in the channel's last 50 messages."""
        async for message in channel.history(limit=50):
            if not message.author.bot:
                return message.created_at.date()
        return None


# ---------- status embeds ----------

# how each status is shown in the status embed, and its colour
STATUS_LABELS = {
    logic.OPEN: "Open – waiting for the applicant",
    logic.SUBMITTED: "Submitted – waiting for Staff",
    logic.INFO_NEEDED: "More info needed – waiting for the applicant",
    logic.TRIAL: "On trial",
    logic.ACCEPTED: "Accepted",
    logic.DENIED: "Denied",
}

STATUS_COLOURS = {
    logic.OPEN: discord.Colour.light_grey(),
    logic.SUBMITTED: discord.Colour.blue(),
    logic.INFO_NEEDED: discord.Colour.orange(),
    logic.TRIAL: discord.Colour.gold(),
    logic.ACCEPTED: discord.Colour.green(),
    logic.DENIED: discord.Colour.red(),
}


def status_embed(status: str, title: str, text: str) -> discord.Embed:
    """A message box in the colour of the status (e.g. green for accepted)."""
    return discord.Embed(title=title, description=text or None, colour=STATUS_COLOURS.get(status))


def state_embed(state: AppState) -> discord.Embed:
    """The status embed under the welcome message: shows the status and hides the state in its link."""
    # no title: Discord then keeps the link (the state) without showing it
    return discord.Embed(description=f"**Status:** {STATUS_LABELS.get(state.status, state.status)}",
                         colour=STATUS_COLOURS.get(state.status), url=state.to_url())


# ---------- buttons and pop-ups ----------

# All buttons have a fixed custom_id and no timeout, so they keep working after a restart (register_views).

class ReasonModal(discord.ui.Modal):
    """Pop-up with one text box (reason, what's missing, what's needed); on submit it calls on_done."""

    def __init__(self, title: str, label: str, on_done: Callable[[discord.Interaction, str], Awaitable[None]]):
        super().__init__(title=title)
        self.text = discord.ui.TextInput(label=label, style=discord.TextStyle.paragraph, max_length=1000)
        self.add_item(self.text)
        self.on_done = on_done

    async def on_submit(self, interaction: discord.Interaction):
        await self.on_done(interaction, self.text.value)


class OpenView(discord.ui.View):
    """The "Open application" button (posted by /clan-staff applications post-button)."""

    def __init__(self, apps: Applications):
        super().__init__(timeout=None)
        self.apps = apps

    @discord.ui.button(label="Open application", style=discord.ButtonStyle.primary, custom_id="app:open")
    async def open(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.open(interaction)


class SubmitView(discord.ui.View):
    """The applicant's "Submit for review" button."""

    def __init__(self, apps: Applications):
        super().__init__(timeout=None)
        self.apps = apps

    @discord.ui.button(label="Submit for review", style=discord.ButtonStyle.success, custom_id="app:submit")
    async def submit(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.submit(interaction)


class ReviewView(discord.ui.View):
    """Staff decision buttons under a new application. Accept acts right away; the others open a pop-up first."""

    def __init__(self, apps: Applications):
        super().__init__(timeout=None)
        self.apps = apps

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success, custom_id="app:accept")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.accept(interaction)

    @discord.ui.button(label="Accept on trial", style=discord.ButtonStyle.primary, custom_id="app:trial")
    async def trial(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.apps.require_staff(interaction):
            await interaction.response.send_modal(
                ReasonModal("Accept on trial", "What is missing? (e.g. Rigour, Masori)", self.apps.accept_on_trial))

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger, custom_id="app:deny")
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.apps.require_staff(interaction):
            await interaction.response.send_modal(ReasonModal("Deny application", "Reason", self.apps.deny))

    @discord.ui.button(label="Request more info", style=discord.ButtonStyle.secondary, custom_id="app:info")
    async def info(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.apps.require_staff(interaction):
            await interaction.response.send_modal(
                ReasonModal("Request more info", "What is needed?", self.apps.request_info))


class TrialView(discord.ui.View):
    """Trial result: Done in-game (until clicked) plus the trial decision buttons."""

    def __init__(self, apps: Applications, ingame: bool = True):
        super().__init__(timeout=None)
        self.apps = apps
        if not ingame:
            self.remove_item(self.done)

    @discord.ui.button(label="Done in-game", style=discord.ButtonStyle.secondary, custom_id="app:ingame-done")
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.ingame_done(interaction)

    @discord.ui.button(label="Trial passed", style=discord.ButtonStyle.success, custom_id="app:trial-accept")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.trial_accept(interaction)

    @discord.ui.button(label="Deny after trial", style=discord.ButtonStyle.danger, custom_id="app:trial-deny")
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.apps.require_staff(interaction):
            await interaction.response.send_modal(ReasonModal("Deny after trial", "Reason", self.apps.trial_deny))

    @discord.ui.button(label="Extend trial", style=discord.ButtonStyle.primary, custom_id="app:trial-extend")
    async def extend(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.apps.require_staff(interaction):
            await interaction.response.send_modal(ExtendModal(self.apps))


class ExtendModal(discord.ui.Modal, title="Extend trial"):
    """"Extend trial": how many days (default 2 weeks) and an optional reason for the applicant."""

    def __init__(self, apps: "Applications"):
        super().__init__()
        self.apps = apps
        self.days = discord.ui.TextInput(label=f"Extra days (1 to {logic.MAX_EXTENSION_DAYS})", default="14",
                                         max_length=3)
        self.reason = discord.ui.TextInput(label="Reason (shown to the applicant, optional)", required=False,
                                           style=discord.TextStyle.paragraph, max_length=500)
        self.add_item(self.days)
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        await self.apps.trial_extend(interaction, self.days.value, self.reason.value or "")


class InGameView(discord.ui.View):
    """The "Done in-game" button under an accept or deny result."""

    def __init__(self, apps: Applications):
        super().__init__(timeout=None)
        self.apps = apps

    @discord.ui.button(label="Done in-game", style=discord.ButtonStyle.success, custom_id="app:ingame-done")
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.apps.ingame_done(interaction)
