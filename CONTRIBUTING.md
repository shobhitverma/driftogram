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
node --check src/driftogram/web/app.js     # if you touched the page
```

If you touched the plugin: `claude plugin validate ./plugin && claude plugin validate .`

All of them must pass. Tests never read your real Claude Code history, never download the
embedding model and never need a local AI model: `tests/conftest.py` gives every test a
temporary folder and fake embeddings, and the tests for insights use a stand-in server.
A warning fails the tests, so close what you open. Releases are tested on the newest Python
too: `uv run --python 3.14 --isolated pytest`. Add a test for what you change, and look at
any change to the page in a browser, in light and dark and at a phone's width.

## What a change must keep true

These are the promises the tool makes to its users. A change that breaks one will not be merged.

1. **Nothing leaves the machine** except what the user chooses: topic naming through
   their own `claude` command; a question, a week's write-up or a policy draft, sent to
   Claude the same way only when they ask for one, unless they set a local model to do it
   (`--names keywords` turns all of Claude off); public lists of skills, downloaded whole
   when they ask, with nothing from their history in the request; and the insights, which
   send session text only to the AI model they set with `driftogram ai use` (a policy set
   to ask the model as it happens sends that one action to the same model). That model is on
   this computer or the local network, unless the user connects a hosted one themselves
   with an address and an API key. The guard's hook is added to Claude Code's settings on
   the first run and announced; turning the guard off takes it out. One public file,
   `announcements.json` in this repository, is downloaded from GitHub at most once a day
   to tell the user about new versions and important fixes: the request carries nothing
   about them (no version, no identifier), the first run says so, and
   `driftogram announcements off` stops it. No telemetry and no analytics.
2. **Tool outputs are never stored**, only their size.
3. **Text that looks like a secret is masked before it is stored** (`redact.py`).
4. **Counts, topics and flags use no language model.** They come from embeddings, counts and
   plain rules. A model is used only to turn a topic's keywords into a short name, and for
   the optional insights, which are always labelled as a model's reading and never mixed
   into the counts.
5. **The page makes no outside request.** Fonts, scripts and styles are served from the package.
6. **It stays small.** Heavy work runs in short-lived worker processes; the command that stays
   open holds only the finished page.

## Where things are

| Path | What |
|---|---|
| `src/driftogram/cli.py` | Every command and flag |
| `src/driftogram/reader.py`, `redact.py` | Reads Claude Code's transcript files into turns and actions; masks what looks like a secret |
| `src/driftogram/automatic.py` | Leaves out prompts a program sent in the user's place |
| `src/driftogram/store.py`, `history.py` | The local SQLite store, its upgrades, and what is kept for how long |
| `src/driftogram/embed.py`, `model.py`, `pipeline.py` | Embeddings, the topic tree, and the run that reads, embeds, fits and finds repeated asks |
| `src/driftogram/worker.py`, `resources.py` | Heavy stages in a short-lived process; how hard to work on this machine |
| `src/driftogram/naming.py` | Topic names from the user's own `claude` command |
| `src/driftogram/flags.py` | The rules behind every flag |
| `src/driftogram/habits.py`, `causes.py`, `work.py` | Counted findings for Highlights: prompts typed again and again, why actions failed and what the person declined, hours and side-by-side sessions |
| `src/driftogram/prices.py`, `prices.json` | List prices and the cost estimate |
| `src/driftogram/announce.py`, `announcements.json` (top of the repository) | Announcements and the word that a newer version is out: the file, how it is read at most once a day, and what is shown where |
| `src/driftogram/search.py`, `skill.py`, `recap.py`, `share.py` | Find by meaning, the skill request, the Markdown recap, the share card |
| `src/driftogram/ai.py`, `notes.py` | The connection to a local AI model; what it is asked about each session, the weekly brief, and answering a question from its notes plus the prompts a search by meaning finds for it |
| `src/driftogram/guard.py` | The audit and the guard: policies (called guardrails in the code), the starter and ready-made sets, the check over stored actions, findings and their reviewed marks, the findings table, and the hook that checks an action before it runs. Standard library only, because the hook imports it on every action |
| `src/driftogram/suggest.py`, `skill_sources.toml` | Skills that fit the work: the lists of skills to read, reading them, and matching them to the stored prompts on the person's computer |
| `src/driftogram/build.py`, `render.py`, `server.py` | Builds the page data, renders it, serves it and answers the page's requests |
| `src/driftogram/web/` | The page itself: plain HTML, CSS and JavaScript, no build step |
| `src/driftogram/config.py` | Every threshold and default |
| `plugin/`, `.claude-plugin/` | The Claude Code plugin and its marketplace entry |
| `docs/guide/` | The user guide. Update it, and its pictures' captions, when behaviour changes |

A run goes: transcripts → `reader` (with `redact` and `automatic`) → `store` → `embed` →
`model` (topics) → `naming` → `flags`, `history` and `prices` → `build` → `render` → `server`. The store is one SQLite file; a change to its tables needs a
step in `store.py` that upgrades older files, and a test for it.

## Style

- Python 3.11+, formatted and linted with ruff (line length 130), typed for mypy.
- The page is plain JavaScript without a framework or a build step. Keep it that way.
- Write user-facing text in plain words, and keep the guide in step with the behaviour.

## Licence

By contributing you agree that your contribution is licensed under the
[Apache License 2.0](LICENSE), the licence of this project.

## Adding a list of skills

Driftogram suggests skills that fit a person's work from public lists. The lists it reads by
default are in [`src/driftogram/skill_sources.toml`](src/driftogram/skill_sources.toml). To
add one, add an entry there and open a pull request:

```toml
[[source]]
name = "What the page should call it"
kind = "list"          # or "marketplace", or "json"; the file's header says what each is
url = "https://raw.githubusercontent.com/owner/repo/main/README.md"
home = "https://github.com/owner/repo"
```

A good source is public, kept up to date, served as a raw file over https, and has one line
about each item. Try it first in your own `~/.driftogram/skill-sources.toml`, run
`driftogram skills --update`, and say in the pull request how many items it gave. The whole
file is downloaded and nothing is sent with the request; a source that needs a search
request with words from someone's history does not fit, because that would send their work
to a server.

## Announcements and new versions

[`announcements.json`](announcements.json), at the top of this repository, is how users
hear about a new version or an important fix. Driftogram downloads it from GitHub's raw
address at most once a day, beside a run and with a four-second limit, and decides
everything on the user's computer: which entries are for their version, which have expired,
which they dismissed. The request says nothing about them. No network, a file that does
not parse or the switch being off (`driftogram announcements off`, or
`DRIFTOGRAM_ANNOUNCEMENTS=off`) all mean silence.

```json
{
  "schema": 1,
  "latest": "0.4.0",
  "announcements": [
    {
      "id": "2027-01-cost-fix",
      "date": "2027-01-09",
      "level": "important",
      "text": "One plain sentence, at most 240 characters.",
      "link": "https://github.com/shobhitverma/driftogram/releases/tag/v0.4.0",
      "versions": "<0.4.0",
      "expires": "2027-03-01"
    }
  ]
}
```

| Field | What it is |
|---|---|
| `schema` | `1`. A file with another number is ignored by versions that read this one |
| `latest` | The newest released version. A user on an older one is shown the command that updates their install |
| `id` | Letters, digits, `.`, `_` and `-`. Never reuse one: dismissals and "said once" are kept by id |
| `level` | `info`: one line in the terminal, once, and a banner on the page that can be dismissed. `important` and `critical`: said on every run and shown on the page until the user updates or the entry expires, and shown once when a Claude Code session starts, through the plugin |
| `text` | Shown as plain text everywhere. Control characters are removed and it is cut at 240 characters |
| `link` | Optional. Only an `https` address on this repository, driftogram.com or the PyPI project is kept |
| `versions` | Optional. Comparisons joined by commas, such as `<0.4.0` or `>=0.3.0,<0.3.2`. Left out, the entry is for every version |
| `expires` | The first day (UTC) the entry is no longer shown. Every entry has one |

An entry that breaks a rule is left out and the rest are kept. `tests/test_announce.py`
checks that the file in the repository is read in full and that `latest` is the version in
`pyproject.toml`, so both change in the same commit. To see an entry before it is
published, point Driftogram at a copy on disk:

```
DRIFTOGRAM_ANNOUNCEMENTS=/path/to/announcements.json DRIFTOGRAM_HOME=/some/scratch/folder uv run driftogram announcements check
```

The same variable, with the page open, shows the banners.
