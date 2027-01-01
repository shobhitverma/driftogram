# 1. Getting started

Driftogram is one command. It reads the sessions Claude Code has already saved on your
computer and opens a page like this one in your browser.

![The Driftogram page on an example history, open on Highlights: a large box to find a session by what you remember, four tiles that answer where the money went, whether anything happened that should not have, whether a skill fits and what is retyped, a notice that the guard is on, and a box to ask your whole history a question.](img/highlights.webp "The page after a first run. Every picture in this guide uses the same example history of a small shop team, never from a real one.")

## What you need

- **Claude Code**, used at least a little. Driftogram reads the sessions it has already saved.
- **[uv](https://docs.astral.sh/uv/getting-started/installation/).** You do not need Python; uv brings its own (3.11 or newer).
- macOS or Linux.

About 30 finished turns are needed before topics appear. With fewer you still get the page;
the tree shows your projects instead of topics.

## Run it

```
uvx driftogram
```

### Keep it installed

`uvx` fetches Driftogram on first use and runs it without installing anything. To keep it
installed, so that plain `driftogram` works:

```
uv tool install driftogram
driftogram
```

To remove it, run `uv tool uninstall driftogram`.

### New versions

Driftogram tells you when a newer version is out: one line in the terminal, and a banner at
the top of the page with the command to copy. The command fits how you run it:

| How you run it | To update |
|---|---|
| `uvx driftogram` | `uvx driftogram@latest`. Plain `uvx driftogram` keeps running the copy it already has, so run this once and the new version is the one you get from then on |
| `uv tool install driftogram` | `uv tool upgrade driftogram` |
| `pipx install driftogram` | `pipx upgrade driftogram` |
| `pip install driftogram` | `python -m pip install --upgrade driftogram` |

It knows because it reads one public file of announcements from Driftogram's GitHub
repository, at most once a day. The request carries nothing about you, and
`driftogram announcements off` stops it. See
[Announcements](03-commands-and-settings.md#announcements-and-new-versions).

To hear of each release from GitHub as well, open
[the repository](https://github.com/shobhitverma/driftogram) and choose
**Watch › Custom › Releases**.

### Run from a checkout

To read or change the code, use a checkout instead:

```
git clone https://github.com/shobhitverma/driftogram
cd driftogram
uv run driftogram
```

Everywhere these pages say `driftogram ...`, that is `uvx driftogram ...`, the installed command, or
`uv run driftogram ...` from a checkout. The source is open under Apache-2.0; see
[CONTRIBUTING.md](https://github.com/shobhitverma/driftogram/blob/main/CONTRIBUTING.md) to help.

## What happens on the first run

1. **It tells you where it keeps its data** (`~/.driftogram/`) and that it keeps turns longer than Claude Code does.
2. **It switches the guard on, and says so.** From your next Claude Code session, each action is checked against your policies before it runs: some ask you first. The message says how many, and how to turn it off (`driftogram audit live off`). The page opens with the same message in a banner. See [Audit and guard](09-audit.md#the-guard-checking-as-it-happens).
3. **It asks nothing else, and says what it will send.** Topics get short names from Claude. The first run prints one note saying what is sent for that and how to switch it off. See [Topic names](#topic-names).
4. **It says how hard it will work**, for example `Working at the standard tier (8 cores, 3.2 GB of 16 GB free)`. It chooses this from your machine. See [tiers](03-commands-and-settings.md#tiers).
5. **Your browser opens straight away** on a waiting page: how far the whole run is as one percentage and one bar, an estimate of the time left, the current step with its count, and the steps already finished. The percentage is also in the tab's title, so you can look away. Under the bar it counts what it has found so far (turns, sessions, things Claude did, and the date of the first one) and shows a tip about the page to come. On a first run it says when the embedding model is being downloaded, which happens once. It is animated: the openings of your recent prompts fly in and turn into dots, and the dots sort into coloured groups a few at a time as the run advances, so the picture is finished when the bar is. The dots are decoration, not your map yet. The prompt text never leaves the page, and it is not shown when you ran with `--project` or `--session`.
6. **The waiting page gives way to your page by itself** when the data is ready. With a long history, the page opens as soon as your prompts are ready, and what Claude did is read after that: a small bar at the bottom says so, and offers a reload when the Actions page is complete. Everything else on the page works in the meantime.

   ![A dark bar that reads: Still reading what Claude did, for the Actions page, with a Hide link.](img/page-first.webp "The bar at the bottom of the page while what Claude did is still being read.")

7. The terminal prints how many turns, actions and topics it found, then waits. **Press Ctrl-C to stop.** Nothing keeps running after that.

![The waiting page part-way through a first run: dots sorting into coloured groups, above a card with a large percentage, a progress bar, the time left, the steps Read, Embed, Find topics and Build the page, and counts of the turns, sessions and actions found so far.](img/waiting-page.webp "The waiting page. The card is the real progress; the dots are decoration until your page is ready.")

What the terminal prints, on the example history used in this guide:

```
$ uvx driftogram

Driftogram's guard is ON. Before Claude Code runs a command, changes or reads a file, or opens a
web page, it is checked against your policies: 12 ask you first, 2 stop the action. A hook was added to
~/.claude/settings.json. Sessions started from now on are checked. Nothing leaves this computer
for it. See or change the policies on the Audit view. Turn it off: driftogram audit live off

Driftogram keeps its history in ~/.driftogram/driftogram.db, readable only by you.
It keeps every turn for 90 days, longer than Claude Code keeps its own transcripts (30 days by default).
After that it keeps only daily counts by topic, tool and project, for a year. Your history stays on this computer.
Change that with --keep DAYS and --history DAYS (or forever), or delete with: driftogram forget --all

Working at the high tier (10 cores, 29.2 GB of 64 GB free). Change with --tier low|standard|high.
Open this address in a browser on this computer:
  http://127.0.0.1:63195/?t=…

1,472 turns and 8,054 actions (3300 new), read in 40s.
8 topics at the top level.
16 items flagged as interesting.
Press Ctrl-C to stop. Nothing keeps running after that.
```

That run used `--names keywords`, so the note about topic names is not in it.

The first run is the slow one. It downloads the packages and a small embedding model, then
embeds your whole history. As a guide, on an Apple-silicon laptop:

| History | First run |
|---|---|
| About 60 turns and 530 actions | About 70 seconds, including the model download |
| About 3,600 turns and 24,500 actions | About 2 minutes until the page opens; what Claude did is read in the minute or two after |
| About 10,000 turns and 61,000 actions | About 3 minutes |

Later runs only process what is new and usually take a second or two.

## Your first five minutes

Once the page is open, these five steps show most of what it does.

1. **Find something you remember.** The page opens on **Highlights**, with a search box at the top. Type what a past session was about, in your own words, and press Enter. See [Finding a session again](02-reading-the-page.md#finding-a-session-again).
2. **Look at "You keep typing these".** These are the prompts you have asked again and again. **Copy a skill request** on one, paste it into Claude Code in your project, and Claude writes the skill.
3. **See where the money went.** The card names the few sessions that took half the estimated cost. Click one to see its turns.
4. **Open Topics and read the tree.** Each tile is a topic, and its size is its share of your turns. Click the biggest: its sub-topics become the tiles. Switch **Measure** to **Tokens** or **Cost** and the tiles resize to what each topic cost. See [The topic tree](02-reading-the-page.md#the-topic-tree).
5. **Optional: let a model on your own computer read your sessions.** Open **Insights** and choose one. See [Insights from a local AI model](08-insights-from-a-local-model.md).

> **Tip.** Everything you click becomes a chip at the top of the Filters column, and a bar above the panels says what is selected. **Clear all** returns to the whole history, and the browser's back button undoes one step.

[Worked examples](06-worked-examples.md) goes through nine common questions step by step.

## Topic names

Every topic first gets keywords such as `video · render · clip`, computed on your machine.
Claude then turns those into short names such as "Video rendering". **This happens by
itself, on the cheapest model, whenever topics are found.** It is the only use of a language
model in Driftogram, and the only time anything about your history leaves your computer.

- **What is sent:** each topic's keywords and three short example turns, cut to 200
  characters and passed through the secret filter. It goes through your Claude Code login
  and is billed like the rest of your Claude Code use; a first run is well under 30,000 tokens.
- **When:** when topics are first found and when they are refitted. An ordinary run sends
  nothing.
- **To send nothing of yours, ever:** `driftogram --names keywords`. Run it that way the first
  time and none of your history is sent anywhere. The setting is remembered. (Two downloads still
  happen: the embedding model once, and the public lists of skills, which carry nothing of
  yours; `driftogram skills off` stops the second.)
- **If Claude cannot be reached** (not installed, not logged in, too slow), you get the
  keyword names and it is tried again on the next run.

- It runs when topics are first found and again only for new topics after a refit. Opening the page and exploring it never calls a model.
- It goes through your existing Claude Code login, on the cheapest model (`haiku`) unless you choose another.
- It sends each topic's keywords and three short example turns.
- Naming 4 topics and 30 action groups costs under one cent.

Change your mind at any time:

```
driftogram --names keywords     # stop using Claude for names
driftogram --names haiku        # use it, on the cheapest model
driftogram --names sonnet       # use it, on another model
```

You can also rename any topic yourself in the page. Your own names are never overwritten.

## Optional: the Claude Code plugin

The plugin is installed from the same repository, so it too becomes available at release.

```
/plugin marketplace add shobhitverma/driftogram
/plugin install driftogram@driftogram
```

The plugin does one thing: when a Claude Code session starts, it quietly reads any new turns
into Driftogram's store, so the page is current the next time you open it.

- It prints nothing and never calls a model. The one exception: an important or critical
  announcement about Driftogram itself is shown as one line when a session starts, once.
- It runs the copy of Driftogram you already have. To update that copy, run
  `uvx driftogram@latest` once in a terminal.
- It does nothing until you have run `driftogram` once yourself.
- It never recomputes topics. That only happens when you open Driftogram.

You still open the page from a terminal. A Claude Code slash command would pass through the
model each time, and opening Driftogram is meant to cost nothing.

Next: [Reading the page](02-reading-the-page.md).
