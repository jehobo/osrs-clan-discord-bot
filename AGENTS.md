# AGENTS.md: guide for AI agents

For AI coding agents (Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI and others) that help someone set up this bot
for their Old School RuneScape clan, or change it. Humans can read it too. `CLAUDE.md` and `GEMINI.md` only point here.

Setting it up: follow "Setting it up" below, with [docs/setup.md](docs/setup.md) as the script. Changing it: read "Map of
the code" and "Things that will bite you" first.

## What the bot is
A Discord bot for one OSRS clan. One process serves one Discord server.
- **Applications**: private application channel per applicant, hiscores check against requirements, Staff
  decide with buttons (accept / trial / deny / more info), automatic reminders and clean-up.
- **Point submissions**: members post text forms (loot, kits/dusts, combat achievements, learners) in
  submission channels; the bot checks them, calculates PvM / Community points and sends a review with buttons
  to a Staff channel; approved points are written to a Google Sheet.
- **Ranks, Skill/Boss of the Week, max total level congratulations, members leaving, the Summary tab.**
- **Optional clan habits** (`.env`): the clan's own approval emoji (`ACCEPTED_EMOJI`), special in-game icons the
  rank check skips (`WOM_IGNORED_ROLES`), and in-game icons for weekly winners (`BOTW_WINNER_RANK`, SoTW Rotation
  column `icon_rank`; without them there is no weekly icon message).
- **Name changes**: from Wise Old Man (hourly) and slash commands; sheet, aliases and nicknames are updated.
- **Weekly check** (Monday): merges old point entries into totals, catches missed name changes, fixes nicknames;
  the monthly rank messages go out on the 1st.

Stack: Python 3.12, discord.py 2.x, gspread (Google Sheets as the database), aiohttp, Docker for hosting.
No database server and no open ports: the bot only makes outgoing connections.

## Map of the code (`clanbot/`)
| File | What it does |
|---|---|
| `__main__.py` | Starts the bot (loads `.env` first), wires the parts together, starts the loops |
| `config.py` | Reads the IDs and keys from `.env` into a `Config` |
| `naming.py` | The clan's own names from `.env`: clan name, command names, the ranks the bot names, state link host |
| `commands.py` | Slash commands `/<COMMAND_NAME> …` and `/<COMMAND_NAME>-staff …` |
| `applications.py` / `application_logic.py` | Application flow (Discord side / pure logic, template, timings) |
| `points.py` / `point_logic.py` | Point submissions (Discord side / pure logic: forms, calculations, notes) |
| `name_changes.py`, `names.py`, `wom.py` | Name changes, name matching, Wise Old Man API |
| `catch_up.py` | At start-up: submission-channel posts and edits made while the bot was offline go through the normal path |
| `nightly.py`, `uptime.py` | The weekly check (Monday; file name from when it ran nightly) and the monthly rank messages on the 1st; uptime and connection drops for its summary |
| `weekly.py` / `weekly_logic.py`, `agenda.py` | Skill/Boss of the Week (Discord, WOM, sheet side / pure rules and schedule), Google Calendar |
| `ranks.py` / `rank_logic.py` | Rank-ups (Discord side / pure rules: Ranks tab, incremental requirements, checks) |
| `milestones.py` | Max total level for the monthly message in general chat (WOM time to max, checked on the 1st) |
| `offboarding.py` | Kick, ban, unban, status; members who left the WOM group; the weekly inactivity check |
| `summary.py` | The Summary tab (first tab): every rank with its members, rewritten every 15 minutes |
| `leaderboard.py` | Boss of the Week leaderboard (tab BoTW Leaderboard in the clan sheet) |
| `sheets.py`, `sheet_throttle.py` | Google Sheet access, caching, request throttling (Google allows ~60/min) |
| `hiscores.py`, `prices.py`, `combat_achievements.py` | OSRS hiscores, OSRS Wiki GE prices, OSRS Wiki CA list |

Other: `tests/` (pytest, no network), `sheet/clan-dummy-sheet.xlsx` (template sheet),
`docs/discord/` + `tools/publish_discord_docs.py` (Staff guides and member info published to Discord),
`tools/check_setup.py` (reads `.env`, the sheet, WOM and Discord and lists what's wrong; changes nothing),
`tools/post_update.py` (posts a version's CHANGELOG entry in `BOT_UPDATES_CHANNEL_ID`, optional), `docs/setup.md`,
`docs/hosting.md`, `docs/commands.md`, `CHANGELOG.md`, `Dockerfile`, `compose.yaml`, `.env.example`.

## Setting it up
Take the user through [docs/setup.md](docs/setup.md) one step at a time and wait for them to finish each step.

**Who does what.** The user does everything in their own accounts: the Discord Developer Portal, server settings, Google
Cloud, Google Drive and Wise Old Man. Tell them exactly where to click. You do the local part: create the virtual
environment, copy `.env.example` to `.env`, fill in the IDs they give you, and run the checks.

**Secrets.** `DISCORD_TOKEN`, `WOM_VERIFICATION_CODE`, `WOM_API_KEY` and `secrets/service-account.json` stay out of the
chat. Ask the user to put them in the files themselves, and don't print `.env` or the key file afterwards. If a token does
end up in the chat, tell them to reset it. Never commit `.env` or `secrets/`.

**Order.**
1. Ask first, before you fill in anything:
   - the clan name and the command name they want
   - a test server or the real one (recommend a test server first)
   - which parts they want: applications, points, ranks, weekly events. Turn the rest off with `FEATURES_OFF`
   - where it will run. It needs a machine that is always on (Raspberry Pi, home server, VPS)
   - their points system: what earns points, how many, the caps, or no points at all
   - their full rank ladder and what each rank needs (see "Ranks: every clan sets its own"), who checks each requirement
     (bot or Staff), which ranks the bot may give by itself, and who changes ranks in game
   - Boss of the Week: drops, kill count or both, which bosses, what they're worth, and the thresholds
   - Skill of the Week: the skills, the XP targets and the reward
   - the entry requirements

   The values in the template, the forms and `docs/discord/` come from one clan. Don't present them as defaults that fit.
   If the user hasn't decided something, help them choose or turn that part off; don't fill in the example value. Compare
   their answers with what the bot can do, and say up front what needs a code change.
2. Go through docs/setup.md steps 1 to 6. Never invent an ID, and don't guess which channel an ID belongs to.
3. Give the user the rows for the yellow tabs of the sheet as tables they can paste. You can't edit their sheet.
4. Run `python tools/check_setup.py` after steps 2, 4 and 6. It only reads. It needs every required setting in `.env`, so
   early on it stops at the first one that is missing. Explain each `ERROR` and run it again until none are left. Read the
   `WARN` lines out loud too: some are choices, such as no calendar.
5. Run `python -m pytest -q` if you changed code (`pip install -r requirements-dev.txt`).
6. Start the bot with `python -m clanbot` and look for `Logged in as` in the log. Starting it lets it act in the server,
   so ask the user first. With `wom_left` on, it kicks members who leave the Wise Old Man group.
7. Let the user run the commands in step 7 of docs/setup.md and tell you what they see. You can't run slash commands.
8. If they want it on a server, continue with [docs/hosting.md](docs/hosting.md). Stop the local copy first.

Ask before every step that changes something outside this folder. In production, `SHEET_WRITES` and the `TEST_*` settings
stay empty.

## Fitting it to a clan: what to change
Configuration first, code second. Most clan rules live in the sheet, so many clans only need steps 1 to 3.

1. **`.env`**: the clan section and all IDs (see above). `CLAN_NAME` and `STATE_HOST` must not change once the bot
   is live (open application channels and reviews are recognised by them).
2. **Sheet values** (Staff may edit these; the bot re-reads them within 10 minutes):
   - **Requirements**: minimum levels for applicants (`skill`, `min_level`; `Combat` is calculated).
   - **Point Rules**: GP per point, rounding, loot caps, kit/dust, CA and learner points, `history_days`.
   - **Learner Caps**: kc cap per raid.
   - **Ranks**: the clan's own ladder and requirements; see "Ranks: every clan sets its own" below.
   - **SoTW Rotation**, **BoTW Drops**, **BoTW Thresholds** (and each week a **BoTW Weeks** row): the clan's own
     skills, thresholds, bosses and drop points. BoTW Drops `aliases`: other items that count as a drop (`;`). An item
     such as `25 KC` gives its points to everyone who reaches that kill count in the week.
     Staff can also set up a week with `/<cmd>-staff botw week` and `botw password` instead of the sheet.
   - The template has every tab the bot uses, filled with a fictional example clan (24 members, fake Discord IDs
     `1000000000000001xx`) to show the format. The blue tabs (Summary, Members, Point Submissions, Points, BoTW
     Entries, BoTW Leaderboard, Weekly Log, Rank History) are written by the bot: **delete their example rows**
     (keep row 1) before the bot's first start, or it treats the example members as real (Summary, leaderboard,
     weekly check). The yellow tabs hold example values to replace with the clan's own.
   - Keep tab names and headers exactly as they are: the code finds columns by header
     (`sheets.py`: `MEMBERS`, `TOTALS`, `POINT_SUBMISSIONS`, …). The Points formulas also use fixed columns
     (Members B = `rsn`, F = `status`; Ranks B to D, rows 2 to 50, lowest rank first), so don't move those.
3. **Discord docs**: write `docs/discord/**/*.md` for the clan (the Staff guides, the member points info, the
   member commands and `application-info.md` with the clan's requirements; `# ` = embed, `## ` = field), add
   `docs/discord/images/clan-requirements.webp` with the clan's requirements picture, and set
   `STAFF_GUIDES_FORUM_ID`, `POINTS_INFO_CHANNEL_ID`, `COMMANDS_CHANNEL_ID` and `APPLICATION_INFO_CHANNEL_ID` in
   `.env`. `docs/discord/published.json` holds the ids of messages already posted; never copy it from another
   server. Then run the script.
4. **Application wording**: `APPLY_TEXT` in `application_logic.py` (the post-button embed) and the welcome texts
   in `applications.py`.
5. **Application template**: `application_logic.TEMPLATE` and the in-game-name line `_RSN_LINE`
   (`Name (As appears in-game):`).
6. **Point forms**: field labels in `point_logic.py` (`LOOT_FIELDS`, `KIT_FIELDS`, `CA_FIELDS`,
   `LEARNER_FIELDS`) and the matching `TEMPLATES` (sent back when a post doesn't follow them); learner raids in
   `DEFAULT_CAPS`, `RAID_NAMES`, `HISCORE_RAIDS`; fallback values in `DEFAULT_RULES` (used when a rule is missing
   from the sheet). The per-kind calculations are `calc_loot`, `calc_kit_dust`, `calc_ca`, `calc_learner`; tests in
   `tests/test_point_logic.py` document the rules.
7. **Timings** (optional): application reminders/deletions in `application_logic.py`
   (`DELETE_AFTER_ACCEPT`, `TRIAL_REMIND`, …), `points.REPOST_AFTER` (2 days), `points.SCREENSHOT_WAIT`,
   `nightly.RUN_AT` / `RUN_DAY` (Monday 03:30 UTC), `name_changes.WOM_CHECK_MINUTES`,
   `offboarding.INACTIVITY_DAY`, and the weekly
   cycle in `weekly_logic.py` (`UPDATE_TIME` 11:30 UK on Wednesday, `ANNOUNCE_BEFORE`, `REMIND_BEFORE`,
   `CALENDAR_WEEKS`, `SOTW_PAYOUT_AFTER`, `LATE_SUBMISSIONS` (0: BoTW drops count only before the week ends)),
   and the inactivity check's `offboarding.INACTIVE_AFTER` / `NO_XP_AFTER` (12 months).
8. **Point types**: the bot knows exactly two (PvM and Community). Adding a third touches `point_logic`,
   `sheets` (Points columns) and the sheet itself; plan it with the user first.

## Ranks: every clan sets its own
The Ranks tab in the template, the rank texts in `docs/discord/` (`clan-points-info.md`, `staff/12-ranks.md`) and
the tests show one example clan's ladder (Recruit → Corporal → … → Admiral, mostly points-based).
**Don't keep it.** Ask the user for:
- every rank, lowest to highest, with its in-game name (and the Discord role and emoji icon, if they use them);
- what each rank needs, and whether the bot may give it by itself or Staff decide;
- the ranks the bot names itself (`.env`: `ACCEPTED_RANK`, `TRIAL_RANK`, `ALT_RANK`, `STAFF_RANK`);
- ranks that are only set by hand and aren't in the Ranks tab (`.env`: `HAND_RANKS`, highest first, with
  `STAFF_RANK` among them): those before Staff rank above the Ranks tab (e.g. Leader), those after it below the Ranks
  tab (e.g. a rank that marks inactive members). They can't be requested and are never checked or ranked up;
- Wise Old Man roles named differently from the clan's ranks (`.env`: `WOM_RANK_ROLES`,
  `Rank:role,role;Rank:role`), so the weekly rank comparison maps them.

What one Ranks row can require (requirements add up: a rank also needs everything of the ranks below it):
| Column | Requirement | Checked how |
|---|---|---|
| `pvm_min`, `community_min` | PvM and Community points | Points tab |
| `total_level_min` | Total level | Hiscores |
| `kc` | Any hiscores activity score: boss kills, clue scrolls, minigames (`Name: count; Name: count`, names as on the hiscores) | Hiscores |
| `ca_tier` | Combat Achievement tier (easy … grandmaster) | Screenshot, Staff decide |
| `items` | Item groups (`1 of A, B; C`); Infernal cape and Dizana's quiver come from the hiscores | Screenshot, Staff decide |
| `automatic` | `yes`: the bot gives the rank itself, but only when it needs nothing a screenshot has to show | n/a |

- **A clan without points**: set `pvm_min` and `community_min` to 0 on every rank (they then always count as met;
  the rank check and the monthly reminder still show a "0 PvM / 0 Community points" line). If the clan doesn't use
  the point submissions at all, leave those channels unused.
- **A requirement that isn't in the table** (time in the clan, single skill levels, event attendance, quests,
  Discord activity, …) can't be checked by the bot. Either Staff check it by hand when a member asks for the rank
  (`/<cmd>-staff rank set`), or change `rank_logic.py` (`Rank`, `parse_ranks`, `check`, `own_met`) with the user and
  add tests. Tell the user which of their requirements fall in this group before you start.
- Rewrite the rank parts of `docs/discord/` to match the clan's ladder. The rank tests use their own example rows,
  so they only change when `rank_logic.py` changes.

After changes: `python -m pytest -q` must pass (update the tests where the clan's rules differ). The tests run
with the default names from `naming.py` (`/clan`, Recruit, Minion, …), not with your `.env`.

## Things that will bite you
- **Hidden state in Discord**: application state lives in the bot's first message in each application channel
  and the channel topic (`<CLAN_NAME> application | applicant=<id>`); point reviews keep their state in the review
  embed's invisible link (`https://<STATE_HOST>/…`, `points.encode_state` / `decode_state`). Changing these
  formats, `CLAN_NAME` or `STATE_HOST` breaks open applications and reviews.
- **Persistent buttons** use fixed `custom_id`s (e.g. `pts:approve`, `tpl:<form>`, `sweep:kick`, `ban:reason`,
  `ban:ingame-done`); renaming one makes old buttons dead.
- **Discord IDs are text in the sheet**: Google rounds numbers longer than 15 digits. Keep them as text
  when writing (see how `sheets.py` writes rows).
- **Names**: stored lower case; matching ignores case and treats space / `_` / `-` alike (`names.normalize`).
  Members have `aliases` (old names) and `alts` (alt accounts, `ALT_RANK`); both count as that member's names.
- **Google quota** (~60 requests/min): use `members_cached()` and the cached rule readers; every request goes
  through `ThrottledHTTPClient`, which queues and retries.
- **Discord limits**: ~2 channel renames per 10 minutes (renames are queued), 2000 characters per message.
- **Test switches**: `TEST_SUBMISSIONS=on` lets the bot's own posts act as members/Staff (`🧪 test as: …`,
  `🧪 test approve|deny <id>`, `🧪 test repost`, `🧪 test nightly`, `🧪 test inactivity`,
  `🧪 test weekly <YYYY-MM-DD HH:MM>`, `🧪 test drop <id> <item>`); `SHEET_WRITES=off` stops application and
  name-change writes; `TEST_TRIAL_PING_NOW=on`. All must be off in production.
- **Windows editing**: the code contains emoji (✅ ❌ ❗ 🧪). Edit with UTF-8-safe tools; PowerShell
  `Set-Content` without `-Encoding utf8` corrupts them.
- **Only one running copy** per Discord token, or both bots answer every button.
- **Parts switched off**: `FEATURES_OFF` in `.env` (`config.FEATURES` lists the names) stops a part's timed loop and
  its handling of new posts; commands and buttons keep working. Gate a new part with `config.on("<name>")`.
- **Wise Old Man limits**: every WOM call goes through `wom.Wom`, which keeps to WOM's requests per minute (20
  without an API key, 100 with one), waits on a 429 and shares the group read (`GROUP_CACHE_SECONDS`). Use
  `wom.group()` instead of new calls where you can.

## Working conventions
- New permissions the bot needs go in `PERMISSIONS` in `tools/check_setup.py` and in the invite link in
  `docs/setup.md` (a test compares them).
- Every change to the bot raises `__version__` in `clanbot/__init__.py` and adds a `CHANGELOG.md` entry.
- After a bot change, check whether `docs/discord/` needs an update and republish it with
  `tools/publish_discord_docs.py` (it edits the existing messages). Keep this file current too. A clan that
  tells its members about updates runs `tools/post_update.py` once the new version runs.
- Code style: plain-English comments that say what a part does for the clan and when it runs; lines ≤ 120.
- Clan-specific names never go in the code: use `naming.py` settings, the sheet or `docs/discord/`.
