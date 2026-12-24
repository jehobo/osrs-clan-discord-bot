"""Start the bot: python -m clanbot

This is where all parts of the bot are put together: it reads the settings (.env), connects the Google Sheet,
Wise Old Man, the OSRS hiscores and the Wiki, creates the parts (applications, points, name changes, weekly
check, slash commands), starts their timed loops and passes every Discord event to the parts that need it."""
from dotenv import load_dotenv

load_dotenv()  # before the bot's modules: naming.py reads the clan's names when imported

import logging

import discord
from discord import app_commands
from discord.ext import tasks

from . import __version__
from .agenda import Agenda
from .leaderboard import Leaderboard
from .ranks import Ranks
from .applications import Applications
from .catch_up import catch_up
from .combat_achievements import CombatAchievements
from .commands import MemberGroup, StaffCheckedTree, StaffGroup
from .config import Config, load_config
from .hiscores import Hiscores
from .name_changes import NameChanges
from .nightly import Nightly
from .milestones import Milestones
from .offboarding import Offboarding
from .points import Points, background
from .prices import Prices
from .sheets import Sheet
from .summary import Summary
from .uptime import Uptime
from .weekly import Weekly
from .wom import Wom

log = logging.getLogger("clanbot")


class ClanBot(discord.Client):
    """The bot itself: owns every part and hands Discord events (new message, edit, member left) to them."""

    def __init__(self, config: Config):
        """Runs once at start-up: create the connections and the parts, and register the slash commands."""
        # privileged intents (enable both in the Developer Portal -> Bot):
        # members to notice applicants leaving, message content to read applications
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        # never @everyone/@here or a role unless a message allows it itself (member text can contain mentions)
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.config = config
        self.tree = StaffCheckedTree(self, staff_role_id=config.staff_role_id)
        sheet = Sheet(config.service_account_file, config.sheet_id)
        # member names for the pop-up lists; also refreshed after the bot writes to the Members tab
        self.refresh_names = tasks.loop(minutes=30)(sheet.refresh_members_cache)
        wom = Wom(config.wom_api_key, config.wom_user_agent)
        hiscores = Hiscores(config.wom_user_agent)
        # the parts of the bot; they share the same sheet, WOM and hiscores connections
        self.applications = Applications(self, config, sheet, hiscores)
        self.name_changes = NameChanges(self, config, sheet, wom, hiscores, self.applications)
        prices = Prices(config.wom_user_agent)
        self.points = Points(self, config, sheet, hiscores, prices, CombatAchievements(config.wom_user_agent))
        self.uptime = Uptime()  # for the weekly check summary
        # rank-ups: automatic Corporal/Sergeant after points, requests, reminders, the weekly rank check
        self.ranks = Ranks(self, config, sheet, hiscores, self.points)
        self.points.after_points = self.ranks.after_points
        # kick / ban / unban / status, and members who left the clan on WOM (after the hourly name changes)
        self.offboarding = Offboarding(self, config, sheet, wom, self.applications, self.name_changes)
        # max total level congratulations in general chat (also after the hourly WOM check)
        self.milestones = Milestones(self, config, sheet, wom)

        async def after_wom_check():
            if config.on("wom_left"):
                await self.offboarding.check_left()
        self.name_changes.after_wom_check = after_wom_check
        # max total level: checked once a month, just before the monthly message in general chat
        self.nightly = Nightly(self, config, sheet, wom, self.applications, self.name_changes, self.uptime,
                               self.ranks, self.offboarding)
        self.nightly.milestones = self.milestones if config.on("milestones") else None
        self.nightly.summary = Summary(sheet, config.sheet_id)  # the first tab: every rank with its members
        # slash commands: /clan (everyone) and /clan-staff (Staff), only in the clan's server
        guild = discord.Object(id=config.guild_id)
        # Skill of the Week / Boss of the Week: WOM competition, clan agenda (Google Calendar), BoTW reviews
        leaderboard = Leaderboard(sheet, config.sheet_id)
        self.weekly = Weekly(self, config, sheet, wom, Agenda(config.service_account_file, config.google_calendar_id),
                             self.points, leaderboard)
        self.tree.add_command(StaffGroup(config, sheet, wom, self.applications, self.name_changes, self.nightly,
                                         self.weekly, prices, leaderboard, self.ranks, self.offboarding),
                             guild=guild)
        self.tree.add_command(MemberGroup(sheet, self.name_changes, self.ranks), guild=guild)
        self.tree.on_error = self.on_command_error

    async def setup_hook(self):
        """Runs once when the bot connects: make old buttons work again, start the timed loops
        (application reminders, member name list, WOM name changes, weekly check, re-posting old reviews)."""
        self.applications.register_views()
        self.points.register_views()
        self.ranks.register_views()
        self.offboarding.register_views()
        added = await self.name_changes.sheet.ensure_member_columns()  # e.g. the alts column
        if added:
            log.info("Added Members column(s): %s", ", ".join(added))
        on = self.config.on  # FEATURES_OFF in .env: parts that don't run (e.g. while going live step by step)
        if self.config.features_off:
            log.info("Switched off (FEATURES_OFF): %s", ", ".join(sorted(self.config.features_off)))
        if on("applications"):
            self.applications.sweep.start()
        self.refresh_names.start()  # the first refresh runs right away
        if on("name_changes") or on("wom_left"):  # members who left the group are checked after the name changes
            self.name_changes.wom_check.start()
        if on("nightly"):
            self.nightly.loop.start()
        if on("points"):
            self.points.repost_loop.start()
        if on("weekly"):
            self.weekly.loop.start()
        if on("inactivity"):
            self.offboarding.inactivity_loop.start()  # weekly inactivity check
        try:  # the Members dropdowns: every rank (with Minion and Staff) and status
            await self.nightly.update_dropdowns()
        except Exception:
            log.exception("Members dropdowns not set")
        if on("summary"):
            self.nightly.summary.loop.start()  # the Summary tab, rewritten every 15 minutes (the first time now)
        # syncing to one server makes new commands show up immediately
        synced = await self.tree.sync(guild=discord.Object(id=self.config.guild_id))
        log.info("Synced %d command groups to server %s", len(synced), self.config.guild_id)

    async def on_ready(self):
        log.info("Logged in as %s (id %s), version %s", self.user, self.user.id, __version__)
        self.uptime.connected()
        if not getattr(self, "_forms_pinned", False):  # once per start (on_ready also runs after a reconnect)
            self._forms_pinned = True
            try:  # the submission forms pinned in every submission channel
                done = await self.points.pin_forms()
                if done:
                    log.info("Pinned forms: %s", "; ".join(done))
            except Exception:
                log.exception("Forms not pinned")
            background(self._catch_up())  # posts made while the bot was offline (not blocking start-up)
            if self.config.on("ranks"):
                try:  # the rank requirements, pinned in the rank-up channel
                    log.info(await self.ranks.pin_requirements())
                except Exception:
                    log.exception("Rank requirements not pinned")
                try:  # approved rank requests that lost their "Done in-game" button
                    log.info(await self.ranks.restore_done_buttons())
                except Exception:
                    log.exception("Done in-game buttons not restored")

    async def _catch_up(self):
        try:
            log.info(await catch_up(self, self.points, self.ranks))
        except Exception:
            log.exception("Catch-up of missed posts failed")

    # connection to Discord lost / back: counted for the uptime in the weekly check summary
    async def on_disconnect(self):
        self.uptime.disconnected()

    async def on_resumed(self):
        self.uptime.connected()

    # ---------- Discord events, passed on to the parts ----------

    async def on_message(self, message: discord.Message):
        """Every new message in the server: applications (move the Submit button), points (new submissions,
        test posts) and the weekly check (test post)."""
        on = self.config.on
        parts = [part for part, feature in ((self.applications, "applications"), (self.points, None),
                                            (self.ranks, "ranks"), (self.nightly, "nightly"), (self.weekly, "weekly"))
                 if feature is None or on(feature)]  # points checks its own channels (points / weekly)
        for part in parts:
            try:  # one part's error doesn't keep the message from the others
                await part.on_message(message)
            except Exception:
                log.exception("%s couldn't handle message %s", type(part).__name__, message.id)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """A message was edited: a member may have fixed a point submission the bot complained about."""
        for part in [self.points] + ([self.ranks] if self.config.on("ranks") else []):
            try:
                await part.on_raw_message_edit(payload)
            except Exception:
                log.exception("%s couldn't handle an edit of %s", type(part).__name__, payload.message_id)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        """A message was deleted: a deleted submission or rank request closes its open review."""
        for part in [self.points] + ([self.ranks] if self.config.on("ranks") else []):
            try:
                await part.on_raw_message_delete(payload)
            except Exception:
                log.exception("%s couldn't handle the deletion of %s", type(part).__name__, payload.message_id)

    async def on_member_remove(self, member: discord.Member):
        """Someone left the Discord server: their unfinished application channel is deleted."""
        if self.config.on("applications"):
            await self.applications.on_member_remove(member)

    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        """Someone was banned: if done in Discord itself (not the bot's command), Staff give the reason."""
        await self.offboarding.on_ban_change(guild, user, "ban")

    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self.offboarding.on_ban_change(guild, user, "unban")

    async def on_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """A slash command crashed: log it and tell the user (only they see it) instead of failing silently."""
        if isinstance(error, app_commands.CheckFailure):
            return  # the Staff check already answered the user
        log.exception("Command failed", exc_info=error)
        message = f"❌ Something went wrong: {getattr(error, 'original', error)}"
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


def main():
    """Read the settings, turn on logging and run the bot until it is stopped."""
    config = load_config()
    discord.utils.setup_logging(level=logging.INFO)
    ClanBot(config).run(config.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
