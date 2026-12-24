# Limits, known issues and tips

## Things the bot can't do
• **Other events** (Bingo, rallies): give the points with `{STAFF_COMMAND} points add`. Skill of the Week and Boss of the Week are in the bot (see their post).

## Discord limits
• **Adding a screenshot by editing**: Discord doesn't let members add images when editing a post. Tell them to post the screenshot as a separate message within 10 minutes, or to post the submission again.
• **Edits while the bot is offline** (e.g. during the weekly update of the server, Sunday around 04:00) are missed. The member can edit again or post again.
• **Channel names** of applications can lag a few minutes (Discord allows about 2 renames per 10 minutes).
• **Threads**: the bot can't delete the feedback threads on submissions. Discord's "started a thread" notice is deleted automatically.
• **Nicknames** of the server owner and of people with a role above the bot can't be changed.

## Outside services
• **Hiscores**: can lag or not show low kill counts; a ⚠️ hiscores note is a hint, not proof.
• **Wise Old Man**: name changes only show up after someone updates the player on WOM (or the RuneLite plugin does). The weekly check (Monday) catches the ones the hourly check missed.
• **Grand Exchange prices**: from the OSRS Wiki (same GE trades as GE Tracker). Prices move; a ⚠️ price note means "have a look", not "deny".
• **Google Sheets**: allows about 60 requests per minute. When it's busy, the bot waits and retries instead of failing, so a burst of submissions can take a little longer.

## Tips
• Approve or deny from the newest copy of a review. Old copies are replaced after 2 days.
• Write deny reasons for the member: they see them as written.
• If a member's submission keeps failing because a person "can't be found", check the person is in the sheet with the right name and status.
• Something odd? Note the time and take a screenshot, and tell the bot owner.
