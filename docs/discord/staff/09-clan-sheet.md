# The clan sheet

## Tabs the bot writes (don't edit by hand unless you must)
• **Summary** (first tab, rewritten by the bot every 15 minutes): every rank with its members (active, trial and on break), their PvM and Community points and their approved alt accounts. Don't format it by hand: the bot rewrites it.
• **Members**: one row per person: Discord ID, in-game name, old names (aliases), alt accounts (alts, added with `{STAFF_COMMAND} alt add`), Discord name, rank, status (`active`, `trial`, `on break`, `inactive`, `left`, `kicked`, `banned`, `trial-denied`, `archived`; change it with `{STAFF_COMMAND} member status`), ban reason, `maxed` (written by the bot: `no` = not maxed, a date = maxed while in the clan (congratulated in the monthly message), `already maxed` = joined maxed (not congratulated); back to `no` when a new skill comes out). The **rank** and **status** dropdowns are set by the bot (every rank of the Ranks tab plus Minion and Staff; every status); another value only shows a warning, dates and notes
• **Points**: per member the merged points (older than 30 days), the totals and the rank the points qualify for
• **Point Submissions**: every approved entry of the last 30 days, with a link to the post and the Staff member who approved it
• **Rank History**: every rank change (date, member, from, to, how, Staff member); the bot writes it and uses it for the monthly congratulations
• **BoTW Entries**: every approved Boss of the Week drop per person (the weekly BoTW score). A week's entries are deleted 4 weeks after the week ended; its points stay in BoTW Leaderboard
• **BoTW Leaderboard**: BoTW wins (most BoTW points in a week), BoTW points per member per week, total and rank; top three in gold, silver and bronze. It's also where the points of older weeks are kept (hidden column: discord_id). The bot rewrites it, so don't edit or delete it
• **Weekly Log**: which weekly step (announcement, start, payouts, reminders) was done; the bot uses it so nothing runs twice

## Tabs Staff may edit
• **Point Rules**: points per million GP, caps, kit/dust and CA points, learner points, how many days entries stay before merging
• **Learner Caps**: kc cap per raid for learner points
• **Ranks**: per rank the points, extra requirements (total level, Combat Achievement tier, kill counts, items), whether the bot gives it automatically, and its Discord role (see the guide on ranks)
• **Requirements**: the stats an applicant needs
• **SoTW Rotation**: the Skill of the Week rotation, the XP threshold per skill and `icon_rank`, the in-game rank with the skill's icon for the week's winner
• **BoTW Weeks**: per week the Boss of the Week boss(es), password and an optional message for the announcement
• **BoTW Drops**: per boss the drops and their BoTW points (also via `{STAFF_COMMAND} botw drops`); `aliases`: other items that count as that drop, separated by `;`
• **BoTW Thresholds**: BoTW score → PvM and Community points

Change only the **values**. The bot finds columns by their header, so don't rename headers or rule names. Changes are picked up within 10 minutes.

## Rules for manual edits
• Discord IDs must stay **text** (Google rounds long numbers, which breaks the link to the member).
• In-game names are stored in lower case.
• Dates: `YYYY-MM-DD`, and `YYYY-MM-DD HH:MM` (UTC) for points. A date in another form is listed in the weekly check so you can fix it; a point entry with such a date isn't merged until then.
• Denials and application answers are never stored in the sheet.
