# 6. Worked examples

Nine questions people ask about their Claude Code sessions, and how to answer each one on
the page. The pictures and numbers come from the example history used throughout this guide:
a small shop team, 1,472 turns over 90 days.

| Question | Where to look |
|---|---|
| [What used up my tokens?](#what-used-up-my-tokens) | The tree, with **Measure** on *Tokens* |
| [Which model did the work?](#which-model-did-the-work) | *Breakdown*, then **Model** |
| [Where was that session?](#where-was-that-session) | The search box and Enter, or `driftogram find` |
| [What did I work on this week?](#what-did-i-work-on-this-week) | **Copy recap**, or `driftogram recap` |
| [What do I keep retyping?](#what-do-i-keep-retyping) | *Effort*, then **Asked again and again** |
| [Where did Claude struggle?](#where-did-claude-struggle) | The *Actions* page |
| [Has my work changed lately?](#has-my-work-changed-lately) | *Over time*, and the flags |
| [What about one project, or one session?](#what-about-one-project-or-one-session) | The Filters column, or `--project` and `--session` |
| [Can I show someone without showing my prompts?](#can-i-show-someone-without-showing-my-prompts) | `driftogram share`, or `export --no-text` |

## What used up my tokens?

1. On *Prompts*, switch **Measure** from *Turns* to *Tokens*.
2. Read the tree. A tile's area is now what that topic cost.
3. Point at a tile. **Tokens per turn** says how it compares with your average: `2.1× the average` is a topic where each ask is expensive.
4. Click the tile to open it and see which sub-topic the tokens went to.
5. Switch **Measure** to *Cost* for an estimate in dollars at list prices. It weighs output more and cache reads less than a plain token count, so the order of topics can change.

![The topic tree sized by tokens. Database migrations and Docs and write-ups are the two largest tiles.](img/tree-by-tokens.webp "The example history by tokens. By turns, Storefront UI is the largest topic; by tokens it is third.")

> **Example.** In the last week of the example history, Performance was 8 of 110 turns but 35%
> of the tokens. A cost tool that reports by day would show a normal week.

To look at one stretch of time, drag across those days in the per-day chart first. The tree
then shows only that stretch.

## Which model did the work?

1. Open the **Breakdown** view and find the **Model** card. Each bar is the turns answered by that model.
2. Click a model. It becomes a filter, and the count beside every topic changes.
3. Go back to **Topics**. The tree now shows what that model was used for.

![The Topics view filtered to one model: the chip reads model: opus-5-5 and the tree shows the topics that model worked on.](img/filter-by-model.webp "The turns one model answered, as a tree of topics.")

The other way round also works: point at any tile and its figures include a **Model** line,
such as `sonnet-5-5, 65% of its tokens, then haiku-5-5 25%`.

When a turn used more than one model, it counts under the one that spent most of its tokens.

## Where was that session?

You remember what it was about, not what you typed.

1. Type what you remember in the search box, in your own words.
2. Press Enter (or **Find by meaning**). The sessions that hold the closest turns are listed, best match first, each with the turn that matched.
3. On the session you wanted, press **Copy resume command** and paste it in a terminal. It is `cd <project> && claude --resume <session id>`.
4. Not quite it? Press **Find similar** on the nearest one.

![The Sessions view after searching by meaning for customers charged twice: twelve sessions, each showing the turn about a webhook delivered twice that matched.](img/search-by-meaning.webp "Searching for \"customers charged twice\" finds the sessions with the work on webhooks delivered twice.")

From a terminal, without opening the page:

```
$ driftogram find "customers charged twice"
2026-12-20  the chargeback webhook is delivered twice, make the handler idempotent
            session: Handle the saved card update webhook from the payment provider (shop-api)
            cd /work/shop-api && claude --resume 96d859d9-448c-447e-a262-f53f76244bf7
```

It prints the best turn from each of the closest sessions.

> **Note.** Search by meaning runs on your computer, with the same small model that placed
> the turns. Nothing is sent anywhere.

## What did I work on this week?

Press **Copy recap** at the top of *Prompts*. A Markdown summary of the last 7 days is on
your clipboard, ready to paste into a status update or a notes file.

```
$ driftogram recap
# Claude Code recap: Dec 19 to Dec 26

**110 turns** in 17 sessions across 4 projects, 596 actions (11% failed), 5.4M tokens.
The 7 days before: 116 turns, 3.2M tokens.

## What you worked on

| Topic | Turns | Share | Tokens | Against the week before |
|---|---:|---:|---:|---|
| Payments & webhooks | 40 | 36% | 1.6M (31%) | surge |
| Storefront UI | 18 | 16% | 254k (5%) | +1 pts |
| API endpoints | 16 | 15% | 1.1M (21%) | +3 pts |
```

The recap goes on to list each session with its resume command, then what is worth a look.

- `driftogram recap --days 14` covers two weeks.
- `driftogram recap -o week.md` writes a file.
- It is made from counts and names. No language model is involved.

## What do I keep retyping?

1. Open the **Effort** view on *Prompts*.
2. Read **Asked again and again**: asks that mean the same, typed three or more times in three or more sessions.
3. Click a row to see every time you typed it.
4. Press **Copy a skill request** in the bar above the panels and paste it into Claude Code in your project. Claude writes the skill from your own asks. From a terminal: `claude "$(driftogram skill "run the tests and fix what fails")"`.

![The Effort view with the Asked again and again card listing asks repeated across sessions.](img/effort.webp "Asks repeated across sessions, most repeated first.")

Each one is a candidate for a skill, a slash command or a line in `CLAUDE.md`, so you stop
typing it. On most histories this is a short list.

## Where did Claude struggle?

1. Switch to the **Actions** page. Each item is now one thing Claude did.
2. Open **Breakdown**. The **Tool** card shows each tool with its failure rate, and **Outcome** splits succeeded from failed.
3. Click **Failed**, then go to **Topics**: the tree shows which kinds of work the failures were in.
4. Back on *Prompts*, the **Rough turn** flag marks turns where three or more actions failed.

![The Actions page: a tree of three kinds of work, each with its parts, above actions per day.](img/actions-overview.webp "The Actions page. The groups are kinds of work, not topics of conversation.")

A selection carries across. Pick a topic on *Prompts*, switch to *Actions*, and you see what
Claude did for that kind of request.

## Has my work changed lately?

- **The flags say so first.** *Surge* is a topic with more than twice its weekly average this week. *Gone quiet* is a topic that was active for weeks and has had nothing for 14 days. Both are in the *Interesting* list and as badges on the tree.
- **The driftogram shows it.** In the **Over time** view, the grid has a row per topic and a column per day. The column on the right compares the last 7 days with everything before: `▲ +30 pts` means that topic's share of your turns rose by 30 percentage points.
- **The longer view goes back a year**, by week, once you have more than 90 days of history.

![The Over time view: turns per day, the longer view by week, and the driftogram grid.](img/over-time.webp "In the example, Payments and webhooks is up 28 points on the week and Database migrations is down 17.")

## What about one project, or one session?

On the page, open **Project** or **Session** in the Filters column and click one. Everything
follows, and the tree shows what that project or session was made of.

From the terminal, to load only that slice:

```
driftogram --project ~/work/shop-api
driftogram --session "saved card"
```

`--session` takes part of the session's name, or the start of its id.

## Can I show someone without showing my prompts?

| Command | What you get | Holds prompt text |
|---|---|---|
| `driftogram share -o card.png` | An image: topic names and a heatmap of the last 30 days | No |
| `driftogram export -o page.html --no-text` | The whole page as one file that works offline, without prompts or session names | No |
| `driftogram export -o page.html` | The same, with prompts | **Yes** |

> **Careful.** A topic name is made from your prompts and can itself give something away.
> Look at the card before posting it, and leave a topic out with `--hide "name"`.

Next: [How it works](07-how-it-works.md).
