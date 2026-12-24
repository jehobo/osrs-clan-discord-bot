# Changelog

## 1.4.0 (2026-12-24)
**When you update:** give the bot's role Create Private Threads, Pin Messages, Create Events and Mention Everyone (or
make the Staff role mentionable). `/clan-staff maintenance run-nightly` is now `run-check`.

- **Weekly check** instead of nightly: it runs on Monday at 03:30 UTC and catches up the next day if the bot was down. The
  monthly rank messages still go out on the 1st.
- **Boss of the Week kill counts**: each Boss of the Week gets its own Wise Old Man competition. A drop list can have a
  kill count reward: item `25 KC` gives its points to everyone who reaches 25 kills that week, without a submission.
- **Edited Boss of the Week posts**: an edit updates the open review until Staff approve or deny it. Members who edit an
  approved post are told that it changes nothing.
- **Posts made while the bot was offline** are handled at start-up, up to 14 days back.
- **Applications**: accepted applicants are told to join in game as a guest and ask Staff for their rank, and hear when
  it's done. New applications also get a notice in Staff notifications.
- **Learner points for The Fractured Archive**, up to 25 kc.
- **Inactivity check**: the two kick buttons work separately from each other.
- **Fixes**: long monthly rank messages are no longer cut off; automatic ranks are also checked after the weekly payouts;
  a slow Wise Old Man no longer breaks the name change check or gives a false alert about a competition.
- **Setup check**: `python tools/check_setup.py` reads your settings, sheet, Wise Old Man group and Discord server and
  lists what to fix, including missing permissions.
- **Template sheet**: the example ranks were in row 1001 and below, where the Points tab couldn't find them. They now start
  in row 2.
- **Documentation**: a shorter README, with the setup, hosting and commands in `docs/`. The list of Discord permissions
  was incomplete, and there is an invite link with all of them. The README and the setup guide say what your clan has to
  decide before you start.

## 1.3.0 (2026-11-24)
- **Switch parts off**: new `.env` setting `FEATURES_OFF` (`applications`, `points`, `weekly`, `ranks`,
  `name_changes`, `wom_left`, `milestones`, `nightly`, `inactivity`, `summary`), e.g. to go live step by step. A part
  that is off starts no timed loop and ignores new posts in its channels; commands and buttons keep working. An
  unknown name stops the bot with a clear message.
- **Rank requests**:
  - After **Approve**, the review itself turns into **Set the rank in game** with a **Done in-game** button (no
    separate reminder; the automatic ranks still get theirs in Staff notifications). After Done in-game the line says
    who set the rank and when. A second Approve click keeps the button; at start-up the bot puts it back on approved
    requests that lost it.
  - Members with a hand rank below the Ranks tab (e.g. a rank that marks inactive members) can request any rank, as
    if they're below the lowest rank; they don't get automatic ranks by themselves.
  - The member gets a confirmation in the post's thread once the request is with Staff.
  - The requirements of every rank are pinned in the rank-up channel, from the Ranks tab, and updated when it changes.
  - Setting someone's rank to Recruit keeps the Recruit role.
- **Special in-game icons**: new setting `WOM_IGNORED_ROLES`: WOM roles that are an icon, not a rank; the nightly rank
  comparison skips WOM for those members. Optional **winner icons**: with SoTW Rotation column `icon_rank` and/or the
  new setting `BOTW_WINNER_RANK`, Staff get an **In-game icon** message after each week (who to give the icon, who
  gets their normal rank back); winners are kept in the Weekly Log. Without them nothing changes.
- **Approval emoji**: new setting `ACCEPTED_EMOJI` (a unicode emoji or a server emoji `<:name:id>`) for approved
  submissions and rank requests. Empty = ✅. Docs placeholders `{ACCEPTED_EMOJI}` and `{BOTW_WINNER_RANK}`.
- **Deleted posts close their review**: a deleted submission or rank request closes its open review (grey, "❌ Post
  deleted by the member", no buttons); Approve on a review whose post is gone writes nothing. Stops one drop being
  approved twice when a member posts it again.
- **Names in Staff approvals**: point, Boss of the Week and rank-up reviews show people by their Discord nickname
  instead of a mention (mentions in embeds only show as a name when the reader's app has the member loaded).
- **Thread names** on submission posts follow the channel, the submitter and the date, e.g.
  "Loot · Iron Ingrid · 2026-11-08".
- **Wise Old Man**: the client keeps to WOM's rate limit itself (18 requests a minute without an API key, 90 with
  one), waits as long as WOM asks on a 429 and tries again. The group is read at most once per 5 minutes; the nightly
  name-change check only reads older pages while they reach into the last 7 days; alts outside the WOM group are
  each checked on one night of the week. A nightly step that still hits the limit is tried again after 90 seconds
  (up to 3 times); the summary is posted once every step is done.
- **Max total level** is checked once a month (in the nightly check on the 1st, just before the monthly message)
  instead of every hour; a member found maxed gets the last day of the month before as their `maxed` date.
- **Inactivity check**: clan members are listed after **12 months** without XP on Wise Old Man (own account and
  every registered alt) and 12 months without a post (was 3 and 6). Members without XP who still post aren't listed.
  Discord accounts that aren't clan members, without a post for 12 months, get a kick button too (kicked from the
  server, no ban; at most 25 per list per week).
- **Boss of the Week**:
  - `/clan-staff botw week [week]`: set up a week in a pop-up (bosses from lists of every boss in BoTW Drops, or "No
    Boss of the Week this week"; password, message, notes). `/clan-staff botw password <password> [week]` sets only
    the password; set after the week started, it's posted in the events channel right away.
  - Not set up by the announcement: the announcement says it **will be decided later**, and the bot posts it in the
    events channel (and adds the bosses to the Discord event) as soon as it's set up. A week set to No Boss of the
    Week is announced as such, without reminders.
  - New BoTW Drops column `aliases`: other items that count as that drop, separated by `;`
    (e.g. "Any Torva piece (damaged)"). The list and the announcement only show the drop's own name.
  - An item several bosses drop goes to the boss the member names in the post; without one, Staff pick it. With a
    list per boss, each list shows its boss as its title.
  - After an approval the thread shows each member's BoTW points this week, the threshold reached and the next one.
  - Drops must be posted **before the week ends** (`LATE_SUBMISSIONS` is now 0, was 24 hours); the BoTW points
    follow right after the end, once every review is decided.
  - The Staff summary is one list of everyone who gets points, highest first, top 3 with medals and the winner marked.
- **Weekly results**: once the Skill of the Week and Boss of the Week points are handed out, Staff notifications gets
  the week's results as text to copy (Skill of the Week, a divider, Boss of the Week; mentions ping once posted).
  Staff post it in general chat; the bot doesn't. The Weekly Log gets a row `results`.
- **Point Submissions** `category` dropdown: the bot sets it at start-up and every night with every category it writes
  (`sotw` was missing).
- **Bot updates channel** (optional): `tools/post_update.py` posts a version's CHANGELOG entry as one message in
  `BOT_UPDATES_CHANNEL_ID`, e.g. after updating the bot (`--dry-run` shows it first).
- Template sheet: SoTW Rotation `icon_rank`, BoTW Drops `aliases`, `sotw` in the category dropdown. Staff guides,
  AGENTS.md, README and `.env.example` updated.

## 1.2.0 (2026-11-08)
- **Shorter point reviews** in Staff approvals: the title, summary, submitter and the points per person stay, with
  the screenshot. Gone: the "as written" line, the "All together" total, the Boss of the Week event explanation,
  the week's password and which week it is, the bot's guess of the drop name, the "screenshot from a separate post"
  link and the "N raids" line. Checks that passed (✅) aren't listed; the notes field is now **Check** and only
  appears when something needs a look.

## 1.1.0 (2026-11-07)
- **Hand ranks**: new `.env` setting `HAND_RANKS` (highest first, the Staff rank always among them) for ranks outside
  the Ranks tab that Staff set by hand only. Ranks before Staff rank above the Ranks tab (e.g. Leader), ranks after it
  below (e.g. a rank that marks inactive members). They're in the `rank set` choices and the Members tab's rank
  dropdown, can't be requested, are never checked or ranked up, and have their own place in the Summary tab.
- **Wise Old Man role mapping**: new `.env` setting `WOM_RANK_ROLES` (`Rank:role,role;Rank:role`) for WOM roles
  named differently from the clan's ranks. The nightly rank comparison uses it; Staff and the hand ranks above it are
  only compared with WOM when mapped, hand ranks below the Ranks tab always (by the same name). Without the settings
  nothing changes.
- **Name changes followed to the end**: A → B → C between two checks now gives C, for main accounts and alts. A name
  another player used earlier, or a change back (A → B → A), doesn't lead anywhere wrong.
- **Alt names outside the WOM group**: a new nightly step checks the WOM name history of alts that aren't in the WOM
  group; a renamed alt is replaced in its member's alts column only (no alias, no notice, no nickname). Several alts
  of one member renamed at once are saved in one write.
- **Sailing** is a known skill for the Skill of the Week rotation (WOM metric `sailing`).

## 1.0.0 (2026-11-05)
First public version: applications with a hiscores check, PvM / Community point submissions, ranks, Skill and
Boss of the Week, name changes, members leaving the clan, the nightly check and the Summary tab. The clan's names
are settings in `.env`; its rules are rows in the Google Sheet. The template sheet (`sheet/clan-dummy-sheet.xlsx`)
has every tab and column the bot uses, filled with a fictional example clan (24 members, points, ranks, alts, Boss of
the Week) to show the format; its rows are deleted before real use. Any AI coding agent can set it up for a clan from AGENTS.md (`CLAUDE.md` and `GEMINI.md` point to it).
