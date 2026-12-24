# Applications: step by step

## 1. The applicant opens an application
The applicant reads the requirements in {APPLICATION_INFO_CHANNEL_ID} and clicks **Open application** at the bottom of that channel. The bot makes a private channel `open-application-<discord name>` that only the applicant, Staff and the bot can see. Someone with an application in progress can't open a second one. The message above the button tells applicants to message a Staff member in game when the button fails (the bot is offline), so expect those messages if the bot is down.

## 2. The applicant submits
The applicant posts the filled-in application form and screenshots, then clicks **Submit for review**. That button always moves below the applicant's latest message while it is active.

The bot then:
• reads the in-game name from `Name (As appears in-game):`
• checks the OSRS hiscores against the **Requirements** tab (combat 120, total 1800, 99 Magic/Strength/Ranged, 90 Attack, 90 Defence, 77 Prayer, 78 Herblore at the time of writing; Prayer unlocks are checked on the screenshot by you)
• tells the applicant the submission was received and that they will hear back in the channel
• posts a short notice in **Staff notifications** (no pings) with a link to the review, so new applications are easy to spot
• puts everything for you in the private **Staff notes** thread of that channel (the applicant can't see it): the review with the decision buttons and any warnings

## 3. Warnings you may see in Staff notes
• **Earlier status**: the person was in the clan before and was kicked, left, inactive, trial-denied or unbanned. Banned people can't open an application
• **Name changed**: the same Discord account applied earlier with another in-game name; the sheet is updated (the old name becomes an alias)
• **Name in use**: the in-game name belongs to another member in the sheet
• Hiscores not reachable or name not found: check the stats yourself

## 4. Your decision (buttons in Staff notes)
• **Accept**: Recruit role, nickname = in-game name, the person is added to Members (`active`) and Points. If they were inactive before, they become active again.
• **Accept on trial**: asks what's missing (e.g. "Rigour, Masori"). Recruit role in Discord, rank **Minion** in-game, status `trial`. The channel is renamed with the trial end date (14 days).
• **Deny**: asks the reason, which the applicant sees. Nothing is written to the sheet.
• **Request more info**: asks what's needed. The applicant can submit again afterwards.

The accept and trial messages tell the applicant to join the clan in game as a **guest** and ask a Staff member who is online for the rank (Recruit, or Minion on trial; after a passed trial: change Minion to Recruit). So the in-game task is: give the rank when they join as guest and ask. When you click **Done in-game**, the applicant gets a message in their channel that their rank was given (not after a removal).

Every decision posts one message for the applicant (with your name, so they know who handled it) and turns the review into the result, with the **in-game task** for you (give a rank, remove someone…) and a **Done in-game** button. Click it when you've done the task.

## 5. Trials
Trial channels get **Trial passed**, **Deny after trial** and **Extend trial** buttons. A first trial lasts **2 weeks**. The bot pings Staff on the trial's end date and again 16 days later if nothing was decided.
• **Trial passed**: status becomes `active`.
• **Deny after trial**: Recruit role removed, Guest role given, status `trial-denied`; points are kept. Remove the person from the clan in-game.
• **Extend trial**: a pop-up asks how many extra days (default 14, at most 90) and an optional reason for the applicant. The trial gets a new end date (counted from the current end, or from today when that end has passed); the channel name, the trial message and the applicant's message show it, and the end-date ping comes again on the new date. You can extend as often as needed.

## 6. Automatic clean-up
• Accepted channels are deleted after 5 days, denied ones after 7 days.
• Open or info-needed channels where the applicant does nothing: warning after 5 days, deleted after 7.
• Staff get a reminder every 2 days about applications waiting for a decision (also in **Staff notifications**, with a link).
• If an applicant leaves the server, their channel is deleted straight away (except trials).

## Good to know
• Don't edit the channel topic or delete the bot's first message in the channel: they hold the application's state.
• Discord allows only about 2 channel renames per 10 minutes, so the channel name can lag a few minutes behind. The buttons and messages are always up to date.
