# 3. Commands and settings

`driftogram` here means `uvx driftogram`, the installed command, or `uv run driftogram` from a checkout.

## Everyday

| Command | What it does |
|---|---|
| `driftogram` | Read what is new, open the page, and serve it until you press Ctrl-C |
| `driftogram --no-open` | The same, but print the address instead of opening a browser |
| `driftogram --project PATH` | Show one project only (a folder you ran Claude Code in) |
| `driftogram find "what you remember"` | Find a past session by meaning, not exact words. Prints the best turn from each of the closest sessions, with the command that resumes it (`cd … && claude --resume …`). Add `--json` for machine-readable output. |
| `driftogram skill "what you keep asking"` | Print a request for Claude Code: write a skill from your asks closest in meaning to those words. Read it, then hand it over with `claude "$(driftogram skill "…")"`. Driftogram itself uses no language model for this. |
| `driftogram ai` | Show, choose or try the local AI model used for insights: `ai use ollama MODEL`, `ai use URL MODEL`, `ai use /path/model.gguf`, `ai test`, `ai answers claude\|local` (who answers questions: Claude, or your local model), `ai off`, and `ai auto on` to read new sessions by itself while the page is open. See [Insights from a local AI model](08-insights-from-a-local-model.md). |
| `driftogram brief` | Have that model write up the last 7 days from its notes: what got done, what is open, what kept going wrong. `--days N`. |
| `driftogram analyse` | Have that model read the sessions it has not read and ask the policies that are a question. `--days`, `--limit`, `--minutes`, `--check`. |
| `driftogram audit` | Your policies and their findings. `audit check`, `audit report -o FILE.csv`, `audit add NAME --match PATTERN`, `audit add --pack finance`, `audit test "a command"`, `audit on\|off\|remove NAME`, `audit live on\|off`. `driftogram guard` does the same. See [Audit and guard](09-audit.md). |
| `driftogram skills` | Skills and plugins published by others that fit what you keep asking for. The public lists are downloaded on the first run and weekly; `skills --update` reads them now, `skills off` stops the weekly read. Nothing about your history is sent. See [Skills that fit your work](02-reading-the-page.md#skills-that-fit-your-work). |
| `driftogram ask "question"` | Have that model answer a question about your whole history, from its notes and from your own prompts closest to the question, with the sessions and prompts the answer rests on. See [Insights from a local AI model](08-insights-from-a-local-model.md) |
| `driftogram prices` | Show the price table behind the Cost measure: its date, its source, and any model in your history it has no price for. `driftogram prices --update` fetches the current list and keeps it in Driftogram's folder; nothing about you is sent. Driftogram tells you when the table is more than 90 days old or a model is missing. |
| `driftogram recap` | Print a Markdown recap of the last 7 days: topics with turns and tokens, sessions with resume commands, and what is worth a look. `--days 14` changes the span, `-o week.md` writes a file. No language model is used. |
| `driftogram --session "name"` | Show one session only. Give part of its name, or the start of its id. If several sessions match a name, all of them are shown. If none match, the most recent sessions are listed with their ids. |

## Topics

| Command | What it does |
|---|---|
| `driftogram --refit` | Recompute topics now |
| `driftogram --undo-refit` | Return to the topics from before the last refit |
| `driftogram --names haiku` | Let Claude name topics, on the cheapest model. Any Claude Code model name works. |
| `driftogram --names keywords` | Use keyword names only. No language model is used at all. |

## Output without the page

| Command | What it does |
|---|---|
| `driftogram export -o page.html` | Write a standalone copy of the page that works offline. **It contains your prompt text.** |
| `driftogram export -o page.html --no-text` | The same without any prompt text |
| `driftogram share -o card.png` | Write an image with topic names and a heatmap. No prompt text. |
| `driftogram share --days 14 --hide "Topic name"` | Choose the span, and leave a topic off the card |
| `driftogram --json` | Print topics, counts, flags, examples and the list of sessions (id, name, dates, size) as JSON |

A standalone copy cannot save views, rename topics, or name selections, because there is no
command behind it.

## Your data

| Command | What it does |
|---|---|
| `driftogram --keep 90` | Keep every turn in full for 90 days (the default). Older turns are reduced to daily counts on each run. |
| `driftogram --keep forever` | Keep every turn in full, with no limit |
| `driftogram --history 365` | Keep the daily counts for a year (the default). `forever` also works. |
| `driftogram forget --project PATH` | Delete one project's history from Driftogram |
| `driftogram forget --before 2026-11-01` | Delete everything before a date |
| `driftogram forget --all` | Delete everything Driftogram has stored |

`forget` asks before deleting; add `--yes` to skip the question. Forgotten history is not
read back in later. Claude Code's own files are never touched.

## Automatic prompts

A prompt that a program sent in your place is not one of your asks. Driftogram leaves out
the ones Claude Code writes itself, such as the summary after compaction. A tool that wraps
Claude Code may add its own, for example a handoff note at the start of each session. Those
look like any typed prompt, so you say how they start and Driftogram leaves them out too.
Prompts that are left out form no topic, are never flagged as *Asked again and again*, and
add nothing to a topic's cost or to the counts by model.

| Command | What it does |
|---|---|
| `driftogram ignore --list` | Show what is left out and why: a number, how many prompts and tokens, and how the prompts start |
| `driftogram ignore "how those prompts start"` | Leave out every prompt that starts with this text (at least 10 characters; case and spacing do not matter), now and as new ones arrive |
| `driftogram ignore --mine 2` | Undo: put the prompts of rule 2 back and switch the rule off |

Nothing is left out by guessing. When prompts that match one of your rules arrive, the next
run says so: `Left out 12 automatic prompts`.
What Claude did in answer to an automatic prompt still shows on the *Actions* view. Work that
follows one of Claude Code's own messages, such as the summary after compaction, counts with
the turn you typed before it.
[How it works](07-how-it-works.md) says how they are found.

## Tiers

Driftogram checks free memory and processor cores when it starts and picks how hard to work.

| Tier | Chosen when | Effect |
|---|---|---|
| low | 2 cores or fewer, or under 1.5 GB free | Smallest batches, topics fitted on 2,000 items, lower priority |
| standard | Otherwise | Topics fitted on 5,000 items |
| high | 8 or more cores and 6 GB or more free | Largest batches, all cores, topics fitted on 10,000 items |

Override the choice with `driftogram --tier low` (or `standard`, `high`), or set
`DRIFTOGRAM_TIER`. The background plugin chooses the same way and runs at lower priority.

A lower tier is slower and uses less memory. The result is the same kind of map; with very
long histories, topics are found from a smaller sample and every turn is still placed.

As a guide, on a history of about 10,000 turns the busiest step used about 320 to
350 MB, and the command that stays running while the page is open used about 50 MB.

## Announcements and new versions

Driftogram reads one public file, `announcements.json` in its GitHub repository, at most
once a day when it runs. The file holds the latest version and a short list of
announcements. The download runs beside the rest of the work and is given up after four
seconds, so it never slows the start, and with no network nothing is said. The first run
tells you this before anything is asked for.

| What the file says | In the terminal | On the page | With the plugin |
|---|---|---|---|
| A newer version is out | One line with the command that updates your install | A banner with the command and a **Copy** button. **×** puts it away until the next version | Nothing |
| News (`info`) | One line, once | A banner. **×** puts it away for good | Nothing |
| Important | Said at the end of every run | A banner that stays until you update or the announcement expires | One line when a Claude Code session starts, once |
| Critical | The same, and after every other command too | The same, in red | The same |

![Two banners at the top of the page, with example text: one marked Important with an update command and a Copy button, and one marked News with a cross to put it away.](img/announcements.webp "Banners at the top of the page. The text here is an example.")

Each announcement names the versions it is for, so after you update, what was about the
old version is gone. Text from the file is shown as plain text, and a link in it can only
lead to Driftogram's own pages.

| Command or variable | What it does |
|---|---|
| `driftogram announcements` | What there is for your version, and when the file was last read |
| `driftogram announcements check` | Read the file now |
| `driftogram announcements off` | Stop reading it. Driftogram then says nothing about new versions. `on` turns it back on |
| `DRIFTOGRAM_ANNOUNCEMENTS=off` | The same switch as an environment variable, for one shell or a whole machine |

The request for the file carries nothing about you: no version, no identifier and nothing
from your history. See [Privacy](04-privacy-and-data.md#what-leaves-your-computer).

## Other settings

| Flag or variable | What it does |
|---|---|
| `--embed-model NAME` | Use another fastembed model, for example a multilingual one. **Changing it re-embeds your whole history.** |
| `DRIFTOGRAM_HOME` | Keep Driftogram's data somewhere other than `~/.driftogram` |
| `CLAUDE_CONFIG_DIR` | Where Claude Code keeps its files, if not `~/.claude` |
| `--version` | Print the version |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done |
| 1 | No history found, or no finished turns yet |
| 2 | A bad argument, no session matching `--session`, a refused deletion, or the embedding model could not be downloaded |

Next: [Privacy and your data](04-privacy-and-data.md).
