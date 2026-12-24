# OSRS clan bot

[![Tests](https://github.com/jehobo/osrs-clan-discord-bot/actions/workflows/tests.yml/badge.svg)](https://github.com/jehobo/osrs-clan-discord-bot/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Discord bot that does the admin work of an Old School RuneScape clan. Members apply, submit drops and request ranks in
Discord. The bot checks what it can against the hiscores, the Grand Exchange and Wise Old Man, and Staff click Approve or
Deny. Everything is stored in a Google Sheet that you own.

You host it yourself, for one clan per bot. It runs fine on a Raspberry Pi and needs no database or open ports.

[Setup](docs/setup.md) · [Hosting](docs/hosting.md) · [Commands](docs/commands.md) · [Changelog](CHANGELOG.md)

## What it does

- **Applications.** An applicant gets a private channel and fills in a form. The bot checks their levels on the hiscores,
  and Staff accept, start a trial, deny or ask for more. Reminders and clean-up are automatic.
- **Clan points.** Members post loot splits, raid kits, combat achievements or learner raids with a screenshot. The bot
  calculates the points from your rules and sends Staff a review.
- **Ranks.** You define your ranks and what they need. Members ask for a rank and the bot shows what's met and what's
  missing. It can hand out points-only ranks by itself.
- **Skill and Boss of the Week.** The bot announces them, creates the Wise Old Man competitions and a Discord event,
  scores the boss drops and pays out the points.
- **Name changes.** Picked up from Wise Old Man every hour. The sheet and the Discord nickname follow.
- **Leavers and inactive members.** Whoever leaves the Wise Old Man group is kicked from Discord. Once a week Staff get a
  list of people who have been inactive for 12 months, and choose who to kick.

You can switch off the parts you don't want with `FEATURES_OFF` in `.env`.

A loot submission is an ordinary Discord message with a screenshot:

```text
Boss attended: Chambers of Xeric
Loot(s) received: Twisted bow
In game name of who received drop: falador finn
Name of members that received split (excluding receiver): ardy ash, catherby cass, seers sol
Item sold for: 84.6m
Split per team member: 21.2m
Screenshot:
```

With the example rules (1 point per 1m) this gives falador finn 85 PvM points and the others 21 each, once Staff approve
it.

## Getting started

Follow [docs/setup.md](docs/setup.md). You need a Discord server, a Google account and a Wise Old Man group. Most of the
work is creating the bot account, the Google service account and the channels.

### With an AI agent

[AGENTS.md](AGENTS.md) is written for coding agents such as Claude Code, Codex, Cursor, GitHub Copilot and Gemini CLI.
Clone this repository, open the folder in your agent and ask:

> Help me set up this bot for my OSRS clan, following AGENTS.md.

It takes you through the setup, asks about your ranks and rules, and checks each step with `tools/check_setup.py`. You do
the steps in your own Discord, Google and Wise Old Man accounts. Paste the Discord token and other secrets into `.env`
yourself, not into the chat.

## Making it yours

| What | Where |
|---|---|
| Clan name, command name, channels, roles | `.env` |
| Ranks, entry requirements, point values, weekly skills and bosses | the Google Sheet |
| Staff guides, points info and application text | `docs/discord/` |
| Submission forms and calculations | the code; see [AGENTS.md](AGENTS.md#fitting-it-to-a-clan-what-to-change) |

The example rules suit a PvM clan with a points system. The bot only speaks English, and weekly events follow the
Wednesday game update in UK time.

## Your data

The bot stores Discord IDs, in-game names, points and Staff notes in your Google Sheet, and the state of open applications
and reviews in its own Discord messages. It talks to Discord, Google, Wise Old Man, the OSRS hiscores and the OSRS Wiki.
Nothing is sent to the author of this project.

## Contributing

Bug reports and ideas are welcome in the [issues](https://github.com/jehobo/osrs-clan-discord-bot/issues). See
[CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request.

## License

[MIT](LICENSE). Not affiliated with or endorsed by Jagex. Old School RuneScape is a trademark of Jagex Ltd.
