# All commands

Commands that take a member's name show a pop-up with suggestions from the clan sheet while you type.

## For everyone
Members find this list in the commands channel too.
• `{COMMAND} ping`: checks the bot is online and shows its version
• `{COMMAND} botw score [name]`: Boss of the Week points this week, and the next threshold
• `{COMMAND} points check [name]`: PvM and Community points and the rank the points qualify for. Empty name = yourself.
• `{COMMAND} points history [name]`: the point entries of the last 30 days (with a link to each post), the older merged points and the totals. Only you see the answer.
• `{COMMAND} name-change <new name>`: report your own new in-game name

## For Staff only
`{STAFF_COMMAND}` is only visible to Staff, and the bot checks the Staff role itself too.
• `{STAFF_COMMAND} member rename <member> <new name>`: change any member's in-game name (sheet, aliases, nickname, notice)
• `{STAFF_COMMAND} member kick <member> [reason]`: kick (points kept, may re-apply); `member ban <member> <reason>`: ban (points deleted, can't come back); `member unban <member> <reason>`: lift a ban. See the post on kick, ban and statuses
• `{STAFF_COMMAND} member status <member> <status>`: change only the status in the sheet (e.g. **on break**, or back to **active**)
• `{STAFF_COMMAND} rank set <member> <rank>`: set a member's rank by hand (also **Staff** and the other ranks that are only set by hand); the Discord role follows, set it in game yourself
• `{STAFF_COMMAND} alt add <member> <alt>` / `alt remove <alt>` / `alt list [member]`: a member's alt accounts (Members tab, column alts); give the alt the **Smiley** rank in game
• `{STAFF_COMMAND} points add <member> <PvM/Community> <amount> <reason>`: give a member points (bonus, event, correction)
• `{STAFF_COMMAND} points remove <member> <PvM/Community> <amount> <reason>`: take points away; both are saved in the sheet with the reason and posted in Staff notifications
• `{STAFF_COMMAND} botw week [week]`: set up a Boss of the Week in a pop-up (bosses from a list, or No Boss of the Week; password, announcement message, notes); the upcoming week unless you pick another
• `{STAFF_COMMAND} botw password <password> [week]`: set the password (the upcoming week, or the running one if it has none); posted right away if the week already started
• `{STAFF_COMMAND} botw drops <boss>`: a boss's Boss of the Week drops and points, edited in a pop-up (one drop per line, `item: points`)
• `{STAFF_COMMAND} botw leaderboard`: update the BoTW Leaderboard tab in the sheet now (it's also updated after every week)
• `{STAFF_COMMAND} botw leaderboard-reset`: restart the leaderboard (all wins and points from zero). Asks you to confirm; the old tab is kept as a copy and Staff notifications says who did it
• `{STAFF_COMMAND} weekly status`: this week and next week: skill, boss, password set or not, steps done
• `{STAFF_COMMAND} weekly run`: run the weekly steps that are due now
• `{STAFF_COMMAND} applications post-button`: post the **Open application** button in the current channel
• `{STAFF_COMMAND} maintenance run-check`: run the weekly check now
• `{STAFF_COMMAND} test sheet`: checks the bot can read the sheet (tabs, members per status)
• `{STAFF_COMMAND} test wom`: checks the bot can read the Wise Old Man group
• `{STAFF_COMMAND} test compare`: who is in the WOM group but not in the sheet, and the other way round

## Buttons instead of commands
Applications and point submissions are handled with buttons: see the posts on applications and on reviewing submissions.
