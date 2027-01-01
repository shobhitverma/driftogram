# Working on Driftogram with Claude Code

Driftogram reads the Claude Code history on a person's computer and shows it as a local page:
topics, sessions, cost, what changed, and optional insights from an AI model on their own
machine. This file is for anyone using Claude Code in this repository.

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. It has the set-up, the checks, the map of the
code and the promises a change must keep. The user guide in [docs/guide/](docs/guide/README.md)
says how the product behaves; [07-how-it-works.md](docs/guide/07-how-it-works.md) explains
the method.

## Checks before any change is done

```
uv run pytest -q
uv run ruff check src tests
uv run mypy
node --check src/driftogram/web/app.js     # if the page changed
```

## What to keep in mind

- **Privacy is the product.** Nothing leaves the computer except what CONTRIBUTING.md lists.
  Do not add a network call, telemetry or an outside font, script or image. The one fetch
  made without being asked for each time is `announcements.json` from this repository, at
  most once a day, to tell users about new versions and important fixes: the request carries
  nothing about the user, and `driftogram announcements off` stops it. Keep it that way:
  never add the version, an identifier or anything else to that request.
- **Tests never touch real history.** Use the fixtures in `tests/conftest.py`; do not read
  `~/.claude` or `~/.driftogram` from a test, and never paste real prompts into a fixture.
- **To try a change by hand** without touching your own store:
  `DRIFTOGRAM_HOME=/some/scratch/folder uv run driftogram`.
- **Thresholds live in `config.py`.** Do not scatter numbers through the code.
- **The page has no build step and no framework.** `src/driftogram/web/app.js` is plain
  JavaScript. Look at any change in a browser, in light and dark, at desktop and phone width.
- **A change in behaviour is a change in the guide.** Update `docs/guide/` and the README in
  the same change, in plain words for a user.
- **The guide and the page explain what the tool is, not what is missing or planned.** They
  are what users read: say what the tool does, how it works and what it needs. Limits, what
  is untested and plans belong in the README, CONTRIBUTING and issues, which are for
  developers and may be as informative as they need to be.
- **Do not publish.** Releases are made by the maintainer.
