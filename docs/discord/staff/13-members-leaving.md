# Kick, ban, statuses and inactive accounts

## Kick (mostly after the weekly inactivity check)
`{STAFF_COMMAND} member kick <member> [reason]` (reason default: inactive):
• Sheet: status **kicked**, their **points are kept**.
• Discord: kicked from the server, **not banned**: they can join again with an invite and re-apply. Accepted again → **active** with their old points.
• Wise Old Man: **not changed**. The group is synced with the in-game clan register, so the bot only reads it to see which of their accounts (alts included) are still in the clan.
• Staff notifications: what was done and by whom, and **Remove (expel) … from the clan** with the accounts still in the clan (alts included) and **Done in-game**. Press it once you've done it in game. If Wise Old Man shows they already left the clan, there's no in-game task.

## Ban (they may not come back)
`{STAFF_COMMAND} member ban <member> <reason>` (the reason is required):
• Sheet: status **banned**, the reason in `ban_reason`, **points deleted**.
• Discord: **banned** from the server (also when they already left it), so they can't come back or re-apply.
• Wise Old Man and in game: like a kick (the group is only read; no in-game task if they already left the clan).

## Banned or unbanned in Discord itself
Always use the commands above if you can: their reason is required, so no button is needed. Discord's own ban window doesn't require a reason. If a clan member is banned or unbanned there (Server Settings or right-click → Ban) and a reason was typed, the bot uses it and finishes the ban or unban by itself. Without a reason the bot pings Staff in Staff notifications: click **Give the reason** and type it (required). For more information about who did it and when, the notice points to the server's **audit log** (Server Settings → Audit Log). For a ban the same message lists their **alts** and asks you to **remove their accounts that are still in the clan from the clan in game**: press **Done in-game** once done. With the reason the bot does the rest: for a ban the sheet (banned, reason, points deleted); for an unban the sheet (archived, reason cleared).

## Unban
`{STAFF_COMMAND} member unban <member> <reason>`: the Discord ban is lifted, status **archived**, ban reason cleared. The points stay deleted. If they re-apply, you see "previously banned, later unbanned".

## Status by hand
`{STAFF_COMMAND} member status <member> <status>` changes **only the sheet** (nothing on Discord, Wise Old Man or in game), e.g. a kicked member back to **active**.
• **on break**: a member who told Staff they stopped playing for a while. They're never kicked by the inactivity check. When they post a point submission or rank request again, the bot sets them back to **active** and tells you in Staff notifications.
Statuses: active, trial, on break, inactive, left, kicked, banned, trial-denied, archived.

Every notice says exactly where it was **triggered from**, for example "Banned through the {CLAN_NAME} bot's ban command", "Banned manually in Discord (from the member list or Server Settings)", "Left the clan in game, seen by the {CLAN_NAME} bot's hourly Wise Old Man check" or "Kicked through the kick button of the {CLAN_NAME} bot's weekly inactivity check".

## Left the clan (Wise Old Man)
Every hour the bot checks the Wise Old Man group. A member (active, trial, on break or inactive) who **left the group** gets status **left** (points kept) and is **kicked from the Discord server**; Staff are pinged in Staff notifications with what was done. Staff members are never kicked: you're asked to check. Name changes are checked first, so a new name isn't seen as leaving.

## Inactivity check (every Monday)
Every **Monday at 17:00 UTC** (17:00 UK time in winter, 18:00 in summer; later that day than the weekly check) the bot looks back over a rolling window and posts **one Weekly inactivity check message** in Staff notifications, with two lists as sections of it. Each line says **how long** the person has been inactive, in months. Members **on break** are not checked at all.
• **Clan members inactive on Discord and in XP**: active, trial or inactive members (not Staff) with **no XP on Wise Old Man for 12 months** on their own account **and on every registered alt** (some members play more on an alt) **and no post in the server for 12 months**. Button: **Kick inactive clan members**.
• **Inactive Discord accounts (not clan members)**: not linked to a clan member in the sheet, **no post for 12 months**, in the server for more than 12 months (not bots, not Staff). Button: **Kick Discord accounts** (kicked from the server, no ban: they can join again with an invite).
Clan members without XP who still post on Discord are fine: they aren't listed.
Each line also lists the member's **alts**.
Each button opens a list where everyone is ticked (at most 25 per week; the rest come next week): untick whoever you want to keep, then **Yes, kick N …**. Untick everyone and the list closes without kicking anyone. While one Staff member has the kick in progress (from opening the list until it's done or cancelled, at most 2 minutes), nobody else can press the button. Each ticked clan member is kicked in the sheet (status kicked, points kept) and on Discord (no ban); members whose status changed since (e.g. on break) are skipped. A ticked Discord account is checked again (still not a clan member, not Staff) and kicked from the server. After clan members, **one reminder** in Staff notifications lists every account you still have to remove in game (alts included, checked against Wise Old Man), with **Done in-game**. The buttons work for 7 days; next Monday's check has fresh lists.
