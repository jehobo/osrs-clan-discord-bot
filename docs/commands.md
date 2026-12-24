# Commands

`/clan` stands for the command name you choose (`COMMAND_NAME` in `.env`). Staff commands are `/<name>-staff` and only
work for people with the Staff role.

| Command | Who | What it does |
|---|---|---|
| `/clan ping` | everyone | Checks the bot is online and shows its version |
| `/clan points check [name]` | everyone | PvM and Community points from the Points tab (empty name = yourself); a pop-up suggests members while typing |
| `/clan points history [name]` | everyone | Point entries of the last `history_days`, merged older points and totals (only you see it) |
| `/clan rank [name]` | everyone | Ranks your points reach and what's met, missing or needs a screenshot |
| `/clan botw score [name]` | everyone | This week's Boss of the Week score and the next threshold |
| `/clan name-change <new name>` | members | Report your own new in-game name: checked on the hiscores, then the sheet (old name to aliases) and your nickname are updated and Staff get a notice |
| `/clan-staff member rename <member> <new name>` | Staff | Same for any member |
| `/clan-staff member kick` / `ban` / `unban` / `status` | Staff | Kick (points kept), ban (reason required, points deleted), lift a ban, change a status in the sheet |
| `/clan-staff rank set <member> <rank>` | Staff | Set a rank by hand (also Staff and the other hand ranks in `HAND_RANKS`); the Discord role follows |
| `/clan-staff alt add <member> <alt>` / `remove <alt>` / `list [member]` | Staff | A member's alt accounts (Members tab, column `alts`) |
| `/clan-staff points add` / `remove <member> <type> <amount> <reason>` | Staff | Give or take PvM or Community points by hand; row in Point Submissions, notice for Staff |
| `/clan-staff botw week [week]` | Staff | Set up a week's Boss of the Week in a pop-up: bosses from a list (or No Boss of the Week), password, message, notes |
| `/clan-staff botw password <password> [week]` | Staff | Set only the password; posted in the events channel right away if the week already started |
| `/clan-staff botw drops <boss>` | Staff | A boss's BoTW drops and points in a pop-up (`item: points`, one per line) |
| `/clan-staff botw leaderboard` / `leaderboard-reset` | Staff | Rewrite the BoTW Leaderboard tab now / restart it (after a warning and a second approval) |
| `/clan-staff weekly status` / `run` | Staff | Skill/Boss of the Week set-up and steps done / run what's due now |
| `/clan-staff maintenance run-check` | Staff | Run the weekly check now |
| `/clan-staff test sheet` / `wom` / `compare` | Staff | Check the sheet, the WOM group, and who is in one but not the other |
| `/clan-staff applications post-button` | Staff | Posts the **Open application** button in the current channel |
