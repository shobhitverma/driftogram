# 3. Commands and settings

`driftogram` here means the installed command (or `uvx driftogram`), or `uv run driftogram` from a checkout.

## Everyday

| Command | What it does |
|---|---|
| `driftogram` | Read what is new, open the page, and serve it until you press Ctrl-C |
| `driftogram --no-open` | The same, but print the address instead of opening a browser |
| `driftogram --project PATH` | Show one project only (a folder you ran Claude Code in) |
| `driftogram find "what you remember"` | Find a past session by meaning, not exact words. Prints the best turn from each of the closest sessions, with the command that resumes it (`cd … && claude --resume …`). Add `--json` for machine-readable output. |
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
