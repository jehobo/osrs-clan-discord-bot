# Contributing

## Reporting a bug

Say what you did, what you expected and what happened, and add the version (`/clan ping`) and the lines from the log.
Remove tokens, Discord IDs and member names first. If a token or key ended up somewhere public, reset it right away in the
Discord Developer Portal or the Google Cloud Console.

Found a security problem? Use **Report a vulnerability** on the repository's Security tab if it's there. Otherwise open an
issue that only asks for a way to contact the maintainer, without the details.

## Changing the code

```bash
pip install -r requirements-dev.txt -r requirements.txt
```

```bash
python -m pytest -q
```

The tests need no network, token or sheet. [AGENTS.md](AGENTS.md) has a map of the code and the things that break easily.

- Keep names, IDs and rules of a specific clan out of the code. They belong in `.env`, the sheet or `docs/discord/`.
- Add a test for new logic, raise `__version__` in `clanbot/__init__.py` and add an entry to `CHANGELOG.md`.
- For a bigger change, open an issue first so we can agree on the approach.
