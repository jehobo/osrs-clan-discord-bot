# Weekly check and Staff notifications

## The weekly check
Every **Monday at 03:30 UTC** (03:30 UK time in winter, 04:30 in summer) the bot posts a **Weekly check** summary in **Staff notifications**. It starts with the **bot uptime**: since when the bot runs (a restart of the bot or its server resets this) and how often it lost its connection to Discord in the last 7 days, with the minutes offline. Then it runs these steps:

1. **Points merge**: Point Submissions rows older than 30 days are added to the merged totals in **Points** and removed, in one go, so no total changes or doubles.
2. **Missed name changes**: the Wise Old Man name changes of the last 7 days are checked; any the bot missed are applied.
3. **Alt names outside the WOM group**: alts that aren't in the WOM group get their own Wise Old Man name history checked, each alt on one night of the week; a renamed alt is updated in its member's alts column. The summary also says how many alts WOM doesn't know (those can't be followed).
4. **Nicknames**: active and trial members whose nickname doesn't match their in-game name are corrected.
5. **Not in the WOM group**: active members in the sheet who aren't in the clan's Wise Old Man group are listed. Add them to the WOM group, or fix their status in the sheet.
6. **Dates to fix**: dates in the sheet (Members `join_date` / `status_date`, Point Submissions `date`) that aren't written as `YYYY-MM-DD` (`YYYY-MM-DD HH:MM` for points) are listed with tab, row and column. Fix them in the sheet: a point entry with such a date isn't merged until it's fixed.
7. **Rank-ups**: Corporal and Sergeant for members whose points reached them in another way (e.g. weekly events), each with a **Set the rank in game** message. On the 1st of the month also the **max total level** check (members who maxed get the last day of the month before as their `maxed` date) and then the private rank reminders and the monthly message in general chat.
8. **Rank differences**: active members whose rank differs between the sheet, their Discord rank role and Wise Old Man.
Every week the **rank** and **status** dropdowns of the Members tab and the **category** dropdown of Point Submissions are also brought up to date (every rank of the Ranks tab, Minion, Staff and the other hand ranks; every status; every category the bot writes). When the Ranks tab changed, the pinned rank requirements in {RANKUP_CHANNEL_ID} are updated too.

The **inactivity check** is not part of the weekly check: it runs every **Monday at 17:00 UTC** (17:00 UK time in winter, 18:00 in summer), see the post on kick, ban and statuses.

A step that fails is shown as failed in the summary; the other steps still run. A step that hits the Wise Old Man rate limit is tried again after 90 seconds (up to 3 times); the summary is posted once every step is done. Run it any time with `{STAFF_COMMAND} maintenance run-check`. If the bot was down on Monday at 03:30, the check runs the next day at 03:30 instead of a week later.

The **monthly rank messages** (private rank reminders, the congratulations in general chat and who maxed) go out on the **1st of the month at 03:30 UTC**, also when the 1st isn't a Monday; you then get a short **Monthly rank messages** note in Staff notifications.

## What else appears in Staff notifications
• Every name change, with its source (Wise Old Man, the member's command, a Staff command or an application)
• Problems with a name change, e.g. a new name that already belongs to another member
• The weekly check summary
