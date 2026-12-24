# Ranks and rank-ups

## How ranks work
• Each rank needs its **PvM and Community points** plus extra requirements, all in the sheet tab **Ranks**. Requirements add up: a rank also needs everything of the ranks below it.
• **Corporal** and **Sergeant** are points only: the bot gives them by itself (column `automatic` = yes). **Captain** is automatic too for a Lieutenant: the bot checks the points and the total level on the hiscores. (Lieutenant itself needs a request because of the Combat Achievements.)
• **Lieutenant and higher** are requested by the member in {RANKUP_CHANNEL_ID}. A member may skip ranks (e.g. Lieutenant straight to General).
• **Staff** is set by hand only (`{STAFF_COMMAND} rank set`). Staff are never checked or ranked up automatically, and the rank can't be requested. The same goes for any other ranks the clan sets by hand only (`HAND_RANKS` in the bot's settings, e.g. a Leader rank above Staff, or a rank below Recruit that marks members for the inactivity check).
• A member with a hand rank **below Recruit** (e.g. the inactivity marker) is never ranked up automatically. When they're active again they can **request a rank** like anyone else (any rank, also the ones others get automatically), or you set it with `{STAFF_COMMAND} rank set`.

## The requirements (tab Ranks)
• `pvm_min`, `community_min`: the points.
• `total_level_min`: e.g. 2000 for Captain (checked on the hiscores).
• `ca_tier`: Hard, Elite or Master Combat Achievements (screenshot).
• `kc`: kill counts, e.g. `Theatre of Blood: 50; Chambers of Xeric: Challenge Mode: 50` (hiscores names, checked on the hiscores).
• `items`: groups separated by `;`, e.g. `1 of Scythe of vitur, Twisted bow, Tumeken's shadow; Infernal cape`. **Infernal cape** (a TzKal-Zuk kill) and **Dizana's quiver** (a Sol Heredit kill) are checked on the hiscores; other items need a screenshot.
• `discord_role_id`: the rank's Discord role. Empty = the bot doesn't change roles for that rank.
• `icon`: the in-game rank icon as a Discord emoji, e.g. `<:rank_captain:123456789012345678>`, shown in the congratulations. Empty = no icon.

## Automatic: Corporal, Sergeant and Captain
After an approval, a Staff points change, the weekly Skill and Boss of the Week payouts and in the weekly check, an active member whose points reach Corporal or Sergeant, or a Lieutenant whose points and total level reach Captain, gets the rank in the sheet and the Discord role (Recruit and the old rank role are removed; setting someone to Recruit keeps the Recruit role). You get a **Set the rank in game** message in Staff notifications.

## Requests: Lieutenant and higher
1. The member posts `Rank requested: <rank>` with screenshots in {RANKUP_CHANNEL_ID}. Once the bot sends it to Staff, the member gets a confirmation in the post's thread. The requirements of every rank are pinned there (📌), from the Ranks tab; the bot updates that message itself.
2. The bot checks the points and the hiscores (total level, kill counts, Infernal cape, Dizana's quiver). Not enough? The member gets "Not yet" with what's missing.
3. The request arrives in **Staff approvals**: what the bot checked (✅) and what you check on the screenshots (📸), e.g. the Combat Achievement tier and the items.
4. **Approve**: the rank goes in the sheet, the Discord role is swapped and the review itself turns into **Set the rank in game**, with a **Done in-game** button in place of Approve / Deny (no extra message in Staff notifications). **Deny**: the member gets your reason in the post's thread.

## Done in-game
Press **Done in-game** once you've given the rank in game: on the approved request in Staff approvals, or for the automatic ranks on the **Set the rank in game** message in Staff notifications. Only then is the member congratulated: in their request's thread, or for the automatic ranks (Corporal, Sergeant, Captain) in {RANKUP_CHANNEL_ID}. On the approved request, the **Set the rank in game** line then changes to who set the rank in game and when.

## Checks and reminders
• The weekly check lists active members whose rank differs between the sheet, their Discord rank role and Wise Old Man. Fix it where it's wrong. Wise Old Man roles with another name than the rank count for the rank they're mapped to (`WOM_RANK_ROLES` in the bot's settings); Staff and the ranks above it are only compared when they're mapped. Special in-game icons are skipped: the roles in `WOM_IGNORED_ROLES` (e.g. event winners or the inactivity marker), the Boss of the Week winner's icon ({BOTW_WINNER_RANK}) and the skill icons of Skill of the Week winners. For them only the sheet and Discord are compared.
• On the 1st of the month, active members (not trial, not Staff) whose points reach a rank they can request get a private message with every such rank and its requirements. If their private messages are closed, nothing happens.
• On the 1st of the month **general chat** gets a message congratulating everyone who ranked up the month before, and in a section of its own everyone who **maxed** that month (only members who maxed while in the clan; no section when nobody did), with their rank icons and a ping (from the tab **Rank History**, where the bot writes every rank change).
• Members see their own situation with `{COMMAND} rank`.
