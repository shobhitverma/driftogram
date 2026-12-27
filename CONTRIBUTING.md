# Contributing to Driftogram

Thank you for helping. Bug reports, fixes and small improvements are all welcome.

## Before you start

- **Bugs and ideas:** open an issue. For a bug, say what you ran, what you expected and what
  happened. Please do not paste your own prompts or transcripts; describe them instead.
- **Larger changes:** open an issue first so we can agree on the approach before you write code.
- **Security or privacy problems:** do not open a public issue. Use GitHub's private
  vulnerability reporting on this repository.

## Set up

You need [`uv`](https://docs.astral.sh/uv/getting-started/installation/). It brings its own Python.

```
git clone https://github.com/shobhitverma/driftogram && cd driftogram
uv sync
uv run driftogram            # run it on your own Claude Code history
```

## Check your change

```
uv run pytest --cov=driftogram
uv run ruff check src tests
uv run mypy
```

If you touched the plugin: `claude plugin validate ./plugin && claude plugin validate .`

All three must pass. Tests never read your real Claude Code history and never download the
embedding model: `tests/conftest.py` gives every test a temporary folder and fake embeddings.
Add a test for what you change.

## What a change must keep true

These are the promises the tool makes to its users. A change that breaks one will not be merged.

1. **Nothing leaves the machine** except the optional topic naming, which the user can turn off
   with `--names keywords`. No telemetry, no analytics, no update checks.
2. **Tool outputs are never stored**, only their size.
3. **Text that looks like a secret is masked before it is stored** (`redact.py`).
4. **The analysis uses no language model.** Topics and flags come from embeddings, counts and
   plain rules. A model is used only to turn a topic's keywords into a short name.
5. **The page makes no outside request.** Fonts, scripts and styles are served from the package.
6. **It stays small.** Heavy work runs in short-lived worker processes; the command that stays
   open holds only the finished page.

## Where things are

| Path | What |
|---|---|
| `src/driftogram/reader.py` | Reads Claude Code's transcript files into turns and actions |
| `src/driftogram/embed.py`, `model.py` | Embeddings, the topic tree and the optional map |
| `src/driftogram/flags.py` | The rules behind every flag |
| `src/driftogram/store.py`, `history.py` | The local SQLite store and what is kept for how long |
| `src/driftogram/build.py`, `render.py`, `server.py` | Builds the page data, renders and serves it |
| `src/driftogram/web/` | The page itself: plain HTML, CSS and JavaScript, no build step |
| `src/driftogram/config.py` | Every threshold and default |
| `plugin/` | The Claude Code plugin |
| `docs/guide/` | The user guide. Update it when behaviour changes |

## Style

- Python 3.11+, formatted and linted with ruff (line length 130), typed for mypy.
- The page is plain JavaScript without a framework or a build step. Keep it that way.
- Write user-facing text in plain words, and keep the guide in step with the behaviour.

## Licence

By contributing you agree that your contribution is licensed under the
[Apache License 2.0](LICENSE), the licence of this project.
