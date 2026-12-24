# Setup

You need:

- a Discord server where you are an admin
- a Google account
- a [Wise Old Man](https://wiseoldman.net) group for your clan
- Python 3.12, or Docker if you only run the bot on a server ([hosting.md](hosting.md))
- a machine that stays on, such as a Raspberry Pi, a home server or a VPS (your own PC is fine for trying it out)

Try it on a private test server first. The bot kicks people who leave the Wise Old Man group, so you want to see it
work before it runs in your real server. You can also start with parts of it switched off (`FEATURES_OFF` in `.env`).

## Decide first

The example values come from one clan. Settle these with your staff before you fill anything in:

| Decide | Where it goes |
|---|---|
| What earns points, how many, and the caps | Point Rules and Learner Caps tabs |
| Your ranks, and what each one needs | Ranks tab |
| Who checks each requirement: the bot on the hiscores, or Staff on a screenshot | see [Your ranks](#5-your-ranks) |
| Which ranks the bot may give by itself | Ranks tab, `automatic` |
| Which ranks only Staff hand out | `HAND_RANKS` in `.env` |
| Who changes ranks in game after an approval (the bot can't) | your Staff |
| Boss of the Week: drops, kill count or both, and what they're worth | BoTW Drops and BoTW Thresholds tabs |
| Skill of the Week: skills, XP targets and the reward | SoTW Rotation tab, `sotw_points` in Point Rules |
| Entry requirements | Requirements tab |
| Who reviews submissions | the people with the Staff role |

For Boss of the Week, a drop is a row with the item and its points. A kill count reward is a row with an item such as
`25 KC`: everyone who reaches it that week gets the points, without submitting anything. Members' BoTW points then count
towards the thresholds, which pay out clan points. With only a kill count reward the points work, but the weekly
announcement still talks about drops and a password; change that text in `announcement` in `clanbot/weekly.py`.

If your clan works differently from the forms and calculations in the bot, you have to change the code. The list in
[AGENTS.md](../AGENTS.md#fitting-it-to-a-clan-what-to-change) says where.

## 1. Get the code

```bash
git clone https://github.com/jehobo/osrs-clan-discord-bot.git
```

```bash
cd osrs-clan-discord-bot
```

```bash
python -m venv .venv
```

Linux and macOS:

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Windows (PowerShell):

```powershell
.venv\Scripts\pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

The rest of this page writes `python` for the one in `.venv` (`.venv/bin/python` or `.venv\Scripts\python`).

`.env` holds all your settings, and every setting is explained in the file. Git ignores it, so it stays on your machine.
In the clan section, choose `CLAN_NAME`, `COMMAND_NAME` and `STATE_HOST` with care: `CLAN_NAME` and `STATE_HOST` can't
change once the bot is live, because it recognises its open applications and reviews by them.

## 2. Discord bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and click **New Application**.
2. Go to **Bot**, click **Reset Token** and paste the token in `.env` as `DISCORD_TOKEN`. Anyone with this token controls
   the bot, so don't share it or paste it in a chat.
3. On the same page, under **Privileged Gateway Intents**, turn on **Server Members Intent** and **Message Content
   Intent**.
4. Copy the **Application ID** from **General Information**, put it in this link and open the link to invite the bot:

   ```text
   https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&scope=bot+applications.commands&permissions=2269770359753942
   ```

   It asks for: View Channels, Send Messages, Send Messages in Threads, Create Public Threads, Create Private Threads,
   Embed Links, Attach Files, Read Message History, Add Reactions, Pin Messages, Mention Everyone, Manage Roles, Manage
   Channels, Manage Nicknames, Kick Members, Ban Members, View Audit Log and Create Events. The bot needs Mention Everyone
   to ping your Staff role; it never pings @everyone or @here.

## 3. Roles and channels

Turn on **Developer Mode** in Discord (User Settings, Advanced). You can then right-click a server, role or channel and
copy its ID. Create what you don't have yet and put the IDs in `.env`:

| What | Setting |
|---|---|
| Your server | `DISCORD_GUILD_ID` |
| Staff role | `STAFF_ROLE_ID` |
| Role for new members | `RECRUIT_ROLE_ID` |
| Role after a denied trial (optional) | `GUEST_ROLE_ID` |
| Category for the private application channels | `APPLICATION_CATEGORY_ID` |
| Private Staff channel for notices | `STAFF_NOTIFY_CHANNEL_ID` |
| Private Staff channel for approvals | `POINTS_REVIEW_CHANNEL_ID` |
| Loot submissions | `LOOT_CHANNEL_ID` |
| Kits, dusts and combat achievements | `COMMUNITY_CHANNEL_ID` |
| Learner raids | `LEARNER_CHANNEL_ID` |
| Weekly event announcements | `WEEKLY_EVENTS_CHANNEL_ID` |
| Boss of the Week submissions | `BOTW_CHANNEL_ID` |
| Rank requests | `RANKUP_CHANNEL_ID` |
| General chat | `GENERAL_CHANNEL_ID` |

Leave a channel empty if you don't use that part. The server, the Staff role, the role for new members and the
application category are always required. Private channels need the bot added to them. In Server Settings, **Roles**, drag
the bot's role above every role it hands out.

## 4. Google Sheet

The sheet is the bot's database, and most of your clan's rules are rows in it.

1. Upload `sheet/clan-dummy-sheet.xlsx` to Google Drive, open it and choose **File, Save as Google Sheets**. The bot can't
   read the `.xlsx` itself. Delete the uploaded `.xlsx` so nobody edits the wrong file.
2. Look around. The template is filled with a made-up clan of 24 members so you can see what each tab is for.
3. Delete the example rows in the blue tabs (Summary, Members, Point Submissions, Points, BoTW Entries, BoTW Leaderboard,
   Weekly Log and Rank History) and keep row 1. If you leave them in, the bot treats those members as real.
4. Replace the values in the yellow tabs (Ranks, Requirements, Point Rules, Learner Caps and the SoTW and BoTW tabs) with
   your clan's own. Don't rename tabs or column headers.
5. Copy the long ID from the sheet's URL into `.env` as `SHEET_ID`.

The bot logs in to Google with a service account:

1. Create a project in the [Google Cloud Console](https://console.cloud.google.com/) and enable the **Google Sheets API**.
   Enable the **Google Calendar API** too if you want the weekly events in a calendar.
2. Go to **IAM & Admin, Service Accounts** and create one. It needs no roles.
3. Open it, choose **Keys, Add key, JSON** and save the file as `secrets/service-account.json`. Git ignores that folder.
4. Share the sheet with the service account's email address as **Editor**. For the calendar, share it with **Make changes
   to events** and put its ID in `.env` as `GOOGLE_CALENDAR_ID`.

If you already have members, add them to the Members tab: `discord_id`, `rsn`, `rank`, `status` (`active`) and
`join_date` (`2026-01-31`). Format the `discord_id` column as plain text, because Google rounds long numbers. Give
existing point totals with `/clan-staff points add` once the bot runs; it makes the member's row in the Points tab.

## 5. Your ranks

The Ranks tab in the template (Recruit up to Admiral) is an example. Replace it with your own ranks, lowest first,
starting in row 2 without empty rows. Per rank you can ask for:

- PvM and Community points
- a total level
- hiscores scores, such as boss kills, clue scrolls and minigames
- a Combat Achievement tier or items, which Staff check on a screenshot

A clan without points sets both point columns to 0. With `automatic` on `yes` the bot gives the rank by itself. The bot
can't check things like time in the clan or quests; Staff do that and set the rank with `/clan-staff rank set`.

Ranks that only Staff hand out don't go in the tab but in `.env` as `HAND_RANKS`, highest first. `Leader,Staff,Inactive`
puts Leader above Staff, and Inactive (a marker for inactive members) below all normal ranks. If your Wise Old Man roles
have other names than your ranks, map them with `WOM_RANK_ROLES`.
[AGENTS.md](../AGENTS.md#ranks-every-clan-sets-its-own) lists every column.

## 6. Wise Old Man

The number in your group's URL (`wiseoldman.net/groups/<number>`) is `WOM_GROUP_ID`. With the group's verification code in
`WOM_VERIFICATION_CODE`, the bot can create the weekly competitions. Put your Discord name in `WOM_USER_AGENT` so Wise Old
Man can reach you if something goes wrong.

## 7. Check and start

```bash
python tools/check_setup.py
```

This reads your settings, the sheet, the Wise Old Man group and your Discord server, and lists what still needs fixing.
It doesn't post or change anything. When there are no `ERROR` lines left, start the bot:

```bash
python -m clanbot
```

The log shows `Logged in as ...`. Then, in Discord:

1. Run `/clan ping` and `/clan-staff test compare`. The second one compares your sheet with the Wise Old Man group.
2. In Server Settings, **Integrations**, allow `/clan-staff` for the Staff role only. The bot checks the role as well.
3. Run `/clan-staff applications post-button` in the channel where people apply, or publish the full application text as
   described below.
4. Post a test submission and approve it.

To keep the bot running, put it on a machine that stays on: [hosting.md](hosting.md).

## 8. Texts for your server (optional)

`docs/discord/` has Staff guides, the points info, a list of commands and the application info, written for an example
clan. Rewrite them for yours, put the channel IDs at the bottom of `.env` and publish them:

```bash
python tools/publish_discord_docs.py --dry-run
```

```bash
python tools/publish_discord_docs.py
```

Run it again after a change and it edits the same messages.

## When something doesn't work

| What you see | Likely cause |
|---|---|
| `Missing setting ... in .env` | That setting is required. |
| `PrivilegedIntentsRequired` | The two intents in step 2 are off. |
| The slash commands don't show up | The invite link missed `applications.commands`, or `DISCORD_GUILD_ID` is another server. |
| `SpreadsheetNotFound` or `PermissionError` | The sheet isn't shared with the service account, or `SHEET_ID` is wrong. |
| `This operation is not supported for this document` | `SHEET_ID` points to the `.xlsx` file. Save it as a Google Sheet. |
| `This interaction failed` on a button | The bot is offline. |
| Roles or nicknames don't change | The bot's role is too low. It can never rename the server owner. |
