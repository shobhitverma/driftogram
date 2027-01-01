<p align="center">
  <a href="https://driftogram.com"><img src="https://raw.githubusercontent.com/shobhitverma/driftogram/main/docs/assets/banner.png" alt="Driftogram. Risky business, supervised. Audit and guard Claude Code, and find the skills that fit your work." width="820"></a>
</p>

<p align="center">
  <a href="https://pypi.org/project/driftogram/"><img src="https://img.shields.io/pypi/v/driftogram?color=1b2468&label=PyPI&cacheSeconds=3600" alt="Driftogram on PyPI"></a>
  <a href="https://github.com/shobhitverma/driftogram/blob/main/LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-1b2468" alt="Apache-2.0 licence"></a>
  <a href="https://driftogram.com/docs/"><img src="https://img.shields.io/badge/docs-driftogram.com-1b2468" alt="Documentation"></a>
</p>

# Driftogram

**Risky business, supervised.** Driftogram audits and guards Claude Code. When a wrong command costs money,
breaks a rule or leaks what should have stayed put, you need to know what Claude Code did.
Set your policies: no force push, no deploy without you, no opened secret; in finance and
accounting, no write to the ledger and no payment file changed. Driftogram audits every
session already on your computer against them and lists each finding with the exact command,
for you to review or hand to someone. It can also guard as it happens: ask you first, or
stop the action.

**And it finds the skills you are missing.** People have published skills for a lot of
common work, and most of us keep doing by hand what one of them would do for us, because we
never came across it. Driftogram already knows what you keep asking for. It matches that
against public lists of skills and plugins, on your own computer, and tells you: you asked
for a database migration 41 times in 23 sessions, and here is a skill for exactly that.

```
uvx driftogram
```

One command reads the session history Claude Code keeps, and opens a page on what is worth
acting on. Your history is read and kept on your machine, there is no account, and it is free
and open source.

<p align="center">
  <a href="https://driftogram.com/#video"><img src="https://raw.githubusercontent.com/shobhitverma/driftogram/main/docs/assets/preview.gif?v=6" alt="A short preview of Driftogram. Risky business, supervised: 7,937 actions Claude Code took, 44 deployed something, 1 asked you first; a policy asking first and another stopping a command; the command, with the page opening while it is still reading; then the page, with the findings and one marked may be nothing, and a new policy tried on the history; and a question about the history answered from your own prompts." width="760"></a>
  <br>
  <a href="https://driftogram.com/#video"><b>Watch the video (1:18)</b></a> · <a href="https://driftogram.com">Website</a> · <a href="https://driftogram.com/docs/">Documentation</a>
</p>

## What it shows you

Driftogram reads the Claude Code session history that is already on your computer and opens
one interactive page:

- **Audit.** A policy is one thing that should not happen without you: a force push, a deploy nobody asked for, a deleted folder, an opened secret. Driftogram checks every policy over your whole history and lists each finding with its date, session and exact command, file or address. A delete of a folder that looks made to be thrown away is marked *may be nothing* and kept. Mark findings reviewed, and download them all as a table for your records or for whoever checks your work. Starter policies come with it, and a ready-made set for finance and accounting adds writes to finance data, payment and bank files, payroll and bank details, data sent outside and figures changed without a source. Write your own on the page and try them on your history before you save them.
- **Skills that fit your work.** People publish skills for a lot of common work, and it is easy never to come across the one that would help. Driftogram downloads public lists of skills and plugins, compares them with your own prompts on your computer, and suggests the ones close to what you keep asking for that you do not already use. Nothing about your history is sent. Add lists of your own in `~/.driftogram/skill-sources.toml`.
- **Guard.** The same policies are checked as things happen, through a Claude Code hook: a policy marked review asks you first, and one marked serious stops the action. The guard is on from the first run and says so. Set it to watch only to see what it would have asked without being interrupted, or turn it off, in one click. A false alarm is fixed from the finding itself with Allow this. Policies that are a question use a model you connect: a provider's with your API key, or one on your own computer.
- **Find a session by what you remember.** Type it in your own words; the sessions closest in meaning are listed, each with the command that resumes it.
- **The prompts you keep typing**, long and short, each with a ready-made request for Claude Code to turn it into a skill, a command or a line in CLAUDE.md.
- **How you work with it**: how often you only said yes, what you said no to, why actions failed, the hours Claude worked, and the sessions you ran side by side.
- **Where the cost went.** An estimate at list prices by session, topic and model, and how few sessions took half of it.
- **A tree of topics.** Every topic is a tile sized by its share of your turns, tokens or cost, with its sub-topics inside. Click to open one.
- **What changed, flagged**: surges, topics gone quiet, possible new topics, expensive turns, turns where many tool calls failed, prompts going in circles.
- **Filters that stack**: topic, project, session, dates, tokens, tools used, text search, or a box drawn on an optional map of every turn.
- **A second page for what Claude did**: every tool call, subagent run and slash command, grouped into kinds of work, with failure rates and output sizes.
- **Optional: insights from an AI model on your own computer.** It reads each session and notes how it ended, where it went wrong and what you had to tell Claude. It answers the policies that are a question (did the assistant weaken a test?), and answers questions about your whole history. Works with Ollama, LM Studio, llama.cpp or a GGUF file.

Everything is computed locally. A language model is used in three places, each of which
you can turn off or keep on your computer: giving topics short names (the cheapest Claude
model by default); answering a question, the weekly write-up and a policy draft (Claude by
default, through your own Claude Code login, or a local model); and the insights above and
the policies that are a question (a model on your computer, or a provider's if you give it
an API key). [What it stores, and where](#what-it-stores-and-where) says what each one sends.

**Full guide: [driftogram.com/docs](https://driftogram.com/docs/)** (getting started, reading the page,
commands, privacy, troubleshooting, worked examples, how it works).

## Install and run

You need [`uv`](https://docs.astral.sh/uv/getting-started/installation/). You do not need
Python: `uv` brings its own.

```
uvx driftogram
```

To keep it installed, so that plain `driftogram` works: `uv tool install driftogram`.

**New versions.** Driftogram tells you when one is out, in the terminal and on the page, with
the command that fits how you installed it. Plain `uvx driftogram` keeps running the copy it
already has, so the command to update it is `uvx driftogram@latest` (`uv tool upgrade
driftogram` if you installed it). To hear of each release from GitHub as well, open this
repository and choose **Watch › Custom › Releases**. Every version has a page under
[Releases](https://github.com/shobhitverma/driftogram/releases).

The page opens in your browser straight away and shows progress while Driftogram reads your
history; it switches to the page by itself when ready. The first run downloads the packages
and a small embedding model. On a history of about 60 turns and 530 actions it took about 70
seconds on an Apple-silicon laptop; later runs take a second or two.

**It is built to stay small.** Embedding and topic fitting run in short-lived worker
processes, and Driftogram checks free memory and processor cores to choose how hard to work.
On a history of 10,200 turns and 61,000 actions the largest worker peaked at about
320 to 350 MB (the embedding model), and the command that stays running while the page is open
used 51 MB.

### As a Claude Code plugin

```
/plugin marketplace add shobhitverma/driftogram
/plugin install driftogram@driftogram
```

The plugin keeps the page's data fresh in the background when a session starts. It prints
nothing, never calls a model, and does nothing until you have run `uvx driftogram` once
yourself. The one exception to printing nothing: an important or critical announcement about
Driftogram itself is shown as one line when a session starts, once. You still open the page with `uvx driftogram` in a terminal: a Claude Code slash
command would pass through the model on every use, and Driftogram is meant to cost nothing
to open.

## Commands

```
driftogram                      refresh and open the page
driftogram --no-open            print the address instead of opening a browser
driftogram --project PATH       one project only
driftogram --session NAME       one session only (part of its name, or the start of its id)
driftogram --refit              recompute topics
driftogram --undo-refit         return to the previous topics
driftogram --names MODEL        who names topics: haiku (default), another Claude model, or keywords
driftogram --tier TIER          how hard to work: auto (default), low, standard or high
driftogram --keep DAYS          how long to keep every turn in full (default: 90, or forever)
driftogram --history DAYS       how long to keep daily counts after that (default: 365, or forever)
driftogram find "what you remember"   the sessions closest in meaning, each with its resume command
driftogram skill "what you keep asking"   a request for Claude Code to write a skill from those asks
driftogram ignore "how they start"    leave out prompts a program sent (--list, --mine N)
driftogram recap                a Markdown recap of the last 7 days (--days N, -o FILE)
driftogram ai                   choose a local AI model for insights (Ollama, LM Studio, llama.cpp, a GGUF file)
driftogram analyse              have that model read your sessions and ask the policies that are a question
driftogram audit                your policies and their findings (check, report, add, test, live on|off)
driftogram skills --update      skills published by others that fit your work, matched on your computer
driftogram ask "a question"     an answer from your prompts closest to the question, by Claude or your local model
driftogram brief                the last 7 days written up: done, open, what kept going wrong
driftogram prices               the price table behind the Cost measure (--update fetches the current one)
driftogram --json               topics, counts, flags and examples as JSON
driftogram export -o page.html  a standalone copy of the page (add --no-text to leave prompts out)
driftogram share -o card.png    an image with topic names and a heatmap, no prompt text
driftogram forget --all         delete Driftogram's store (or --project PATH, --before DATE)
```

## What it stores, and where

| What | Where | Notes |
|---|---|---|
| Your turns (prompt, start of the reply, token counts) | `~/.driftogram/driftogram.db` | Readable only by you. |
| Actions (tool, description, target, size, success) | same file | **Tool outputs are never stored**, only their size. |
| Embeddings and topics | same file | Computed on your machine with `BAAI/bge-small-en-v1.5`. |

- Driftogram keeps every turn for 90 days, longer than Claude Code keeps its own transcripts (30 days by default). After that it keeps only daily counts by topic, tool and project, for a year. Change both with `--keep DAYS` and `--history DAYS`.
- Things that look like keys and tokens are masked before anything is stored. This catches common shapes, not every possible secret.
- **Naming topics** sends each topic's keywords and three short example turns to Claude through your existing Claude Code login. It happens when topics are fitted, not on every run. `--names keywords` turns it off, and then nothing of yours leaves your machine. Naming 4 topics and 30 action groups on the cheapest model costs under one cent.
- **Announcements and new versions** come from one public file, [`announcements.json`](announcements.json) in this repository, downloaded from GitHub at most once a day when Driftogram runs. The request carries nothing about you: no version, no identifier, nothing from your history. What applies to your version is worked out on your computer. `driftogram announcements off` stops it, and so does setting `DRIFTOGRAM_ANNOUNCEMENTS=off`.
- **Looking for skills** downloads a few public lists of skills, whole, on the first run and weekly after that. Nothing from your history is in the request, and the matching is done on your computer. `driftogram skills off` stops it.
- **Asking a question, the weekly write-up and drafting a policy** go to Claude through the same login when you ask for one. To keep them on your computer, choose a local model and run `driftogram ai answers local`. For a question, what is sent is the question and the twelve prompts of yours closest to it. `--names keywords` turns this off too. Reading every session for notes is only ever done by a local model.
- **Insights from a local model** are optional. `driftogram analyse` sends the stored text of each session to the AI model you chose with `driftogram ai use`, on this computer or your local network; an address anywhere else is refused unless you add `--remote`. The choice is kept in `~/.driftogram/ai.toml` and your policies in `~/.driftogram/policies.toml`. See [the guide](docs/guide/08-insights-from-a-local-model.md).
- **Policies** are checked on this computer. The guard, which checks as it happens, is on unless you turn it off; with the plugin the plugin's hook does it, and without the plugin Driftogram adds one hook to Claude Code's `settings.json` on its first run (and says so), and takes it out when you turn the guard off. If you connect a hosted model with an API key, the text of your sessions goes to that provider when its question policies are asked; the key is kept in a file only you can read. See [Audit and guard](docs/guide/09-audit.md).
- The page is served from `127.0.0.1` on a random port while the command runs, and needs a per-run token. Closing the command ends it.
- An exported page contains your prompt text. The share card does not.

To remove everything: `driftogram forget --all`, and uninstall the plugin.

## How it works

1. **Read.** Each typed prompt and Claude's final reply is a *turn*. Tool calls, subagents and slash commands are *actions*. Tool results, system messages, prompts a program sent in your place and Driftogram's own naming requests are skipped.
2. **Embed.** Turns and action descriptions become vectors with [fastembed](https://github.com/qdrant/fastembed), on your CPU. With a long history the page opens as soon as your prompts are ready, and what Claude did is read after that, while you look around.
3. **Find topics.** Similar items are gathered into at most 256 small groups, and the groups are joined pair by pair into a tree (Ward's method on cosine distance). The tree's top branches are the topics and the branches below them are the sub-topics. Class-based TF-IDF picks each one's keywords, as [BERTopic](https://github.com/MaartenGr/BERTopic) does. The tree is built on the groups, never on single items, so its cost does not grow with the square of your history. [raso](https://github.com/mmacpherson/raso), a small Rust library, draws the optional map with UMAP.
4. **Stay stable.** Topics change only on a refit. New turns are placed into existing topics, and a group of new turns that fit nowhere is shown as a *possible new topic* until you refit.
5. **Flag.** Plain rules on counts, distances and token numbers. No model.

## Limits to know about

- Claude Code's transcript format is internal and can change. The reader skips what it does not recognise; a format change could still mean missing data until Driftogram is updated.
- Topics need about 30 turns. With fewer, the tree shows your projects instead.
- Several flags need weeks of history before they can appear.
- The default embedding model is English-only. For other languages use `--embed-model` with a multilingual fastembed model.
- Needs Python 3.11 or newer (uv provides it). Runs on macOS and Linux; the tests run on both. Windows is untested.

## Run from source

```
git clone https://github.com/shobhitverma/driftogram && cd driftogram
uv run driftogram
```

## Contributing

Bug reports, fixes and small improvements are welcome. See [CONTRIBUTING.md](https://github.com/shobhitverma/driftogram/blob/main/CONTRIBUTING.md)
for how to set up, what to check, and the promises a change must keep.

## In this repository

| Path | What |
|---|---|
| `src/driftogram/` | The Python package, including the page it serves (`web/`) |
| `plugin/`, `.claude-plugin/` | The Claude Code plugin and its marketplace file |
| `tests/` | Tests. They build a temporary Claude Code folder and never load the real model |
| `docs/guide/` | The user guide, also published at [driftogram.com/docs](https://driftogram.com/docs/) |
| `announcements.json` | What running copies are told: the latest version, and announcements by level. See [CONTRIBUTING](CONTRIBUTING.md#announcements-and-new-versions) |

## Licence

Apache-2.0. See [LICENSE](https://github.com/shobhitverma/driftogram/blob/main/LICENSE).
