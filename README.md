# OSRS clan bot

[![Tests](https://github.com/jehobo/osrs-clan-discord-bot/actions/workflows/tests.yml/badge.svg)](https://github.com/jehobo/osrs-clan-discord-bot/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Discord bot that does the admin work of an Old School RuneScape clan. Members apply, submit drops and request ranks in
Discord. The bot checks what it can against the hiscores, the Grand Exchange and Wise Old Man, and Staff click Approve or
Deny. Everything is stored in a Google Sheet that you own.

You host it yourself, for one clan per bot. It runs fine on a Raspberry Pi and needs no database or open ports.

> [!IMPORTANT]
> This bot was built for one clan, and its way of working is that clan's. It won't fit yours out of the box. Read
> [Before you start](#before-you-start) first: you need a machine to run it on, and some decisions from your clan.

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

## Before you start

**You need somewhere to run it.** The bot only works while it's running, so it needs a machine that is always on: a
Raspberry Pi, a home server or a small VPS. Nobody hosts it for you. Someone in your clan has to install it, update it
and look at the log when something breaks.

**You need to customise it.** The ranks, points, requirements and texts in this repository are examples from one clan. Some
choices are in the code too: the submission forms, two kinds of points (PvM and Community), loot only counting when it's
split between clan members, and Boss of the Week giving the receiver full points and the team half. Changing those means
changing Python, by yourself or with an AI agent.

**Your clan needs to decide how it works.** The bot carries out your rules, it doesn't come up with them. Agree on these
with your staff first:

- Points: what earns them, how many, and whether you want points at all.
- Ranks: which ones you have and what each one needs.
- Rank checks: what the bot may check on the hiscores, what staff check on a screenshot, which ranks the bot may give by
  itself, and who changes the rank in game. The bot can't do that last one.
- Boss of the Week: whether it's about drops, kill count or both, which bosses and drops count, and what they're worth.
  Anything else, such as fastest times, isn't built in.
- Skill of the Week: the skills, the XP target for each and the reward.
- Applications: the entry requirements, and whether you do trials.
- Staff: who reviews submissions. Every drop and rank request waits for a person to approve it.

[docs/setup.md](docs/setup.md#decide-first) shows where each answer goes. If you don't use a part, turn it off with
`FEATURES_OFF`.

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

The bot only speaks English, and weekly events follow the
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
