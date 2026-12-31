# 7. How it works

You do not need this page to use Driftogram. It is here for when you want to know what a
number means, or why a turn landed where it did.

![Five steps in a row: Read, Embed, Find topics, Flag and Show. A note below says everything runs on your computer without a language model, with one optional naming step.](img/pipeline.svg "What happens when you run driftogram.")

## 1. Read

Claude Code keeps a transcript of every session in `~/.claude/projects/`. Driftogram reads
those files and never changes them.

| It makes | From |
|---|---|
| A **turn** | A prompt you typed, with the start of Claude's final reply |
| An **action** | One thing Claude did during a turn: a tool call, a subagent run or a slash command |
| A **session name** | The short title Claude Code wrote for the session, or your own name for it |

The output of tools is skipped; only its size is kept. A turn still in progress is left out
until it finishes. A short reply such as "yes" or "continue" is kept with the turn before it
and shares its topic.

Later runs read only what is new, which is why they take a second or two.

### Prompts you did not type

Some prompts in a transcript were sent by a program. They are left out, because they say
nothing about what you asked for. There are two ways one is known, and neither is a guess:

1. **The transcript says so.** Claude Code marks its own messages: the summary after
   compaction, notices from background tasks, the note left when you interrupt. These are
   skipped as they are read, so they do not appear in `driftogram ignore --list`.
2. **You said so**, with `driftogram ignore "how those prompts start"`. Every prompt that
   starts with that text is left out, now and as new ones arrive. Case and spacing do not
   matter.

A prompt left out by your rule is kept aside, not deleted, until its day is reduced to daily
counts, so `driftogram ignore --mine NUMBER` can put it back. Daily counts for days already
reduced before you gave the rule are not changed.

## 2. Embed

Each turn, and each distinct action, is turned into a list of numbers by a small open model
that runs on your CPU. Texts that mean similar things get similar numbers, whatever words
they use. This is what makes topics, search by meaning and *Find similar* possible.

- The model is about 65 MB and is downloaded once, on the first run.
- It is for English. `--embed-model` chooses another, and re-embeds your history.
- This is the slow step of a first run. The waiting page shows its count. Texts are embedded shortest first, which is quicker because each batch then holds texts of about the same length.

## 3. Find topics

Topics come from a tree built over your whole history.

![A tree. At the bottom, dots for single turns. They are gathered into small groups, which join upwards into sub-topics and then topics. A dashed line shows where the tree is cut into topics.](img/tree.svg "How the tree gives topics and sub-topics.")

1. **Gather.** Turns are gathered into at most 256 small, tight groups. With 256 turns or fewer, every turn is its own group.
2. **Join.** The two groups most alike are joined, then the next two, until one tree remains.
3. **Cut into topics.** Every way to divide the tree into 2 to 12 branches is scored by how well its branches are separated. A division that leaves one branch with more than half of your history is passed over when another does not. Real work rarely falls into clean groups, so several divisions often score about the same; of those, the finer one is used, up to eight topics, which is as many as there are colours. A long history is divided further: at least 4 topics from 400 turns, 5 from 1,000 and 6 from 2,500, when the tree divides that far. Those branches are your topics.
4. **Cut again for sub-topics.** Each topic with 24 or more turns is divided into 2 to 5 sub-topics, or up to 8 when it holds 400 turns or more.
5. **Describe.** Each topic gets the three words that set it apart from the others.

The limits that keep the result sensible:

| Rule | Number |
|---|---|
| Turns needed before there are topics at all | 30 |
| Smallest topic | 8 turns, and 2% of your history |
| A topic holding more than this share is divided again | 50% |
| A handful of odd turns | Never a topic of their own, and never a reason to leave a large topic whole: they join the nearest topic |
| Smallest sub-topic | 5% of its topic |
| Topics with their own colour | 8 |

Every turn gets a topic when topics are found. The same is done separately for actions,
which gives the kinds of work on the *Actions* page.

> **Note.** Joining works on the small groups, never on single turns, so its cost does not
> grow with your history. On a history of 10,000 items the whole step takes under a second.

### Names

A topic's keywords, such as `payment · webhook · check`, are computed on your machine. Claude
then turns them into a short name, such as "Payments & webhooks". This is the only use of a
language model in Driftogram, and you can switch it off. See
[Topic names](01-getting-started.md#topic-names).

### Why topics stay put

Topics are not recomputed every time you open the page. New turns are placed into the topics
that exist. A turn that fits none of them is marked *unusual* and waits.

| When | What happens |
|---|---|
| Eight or more recent unusual turns sit close together | They are flagged as a **possible new topic**, named by Claude from the first three things asked in it, and the page offers a refit |
| Your history has doubled since the last fit | Topics are recomputed automatically |
| You run `driftogram --refit` | Topics are recomputed now |
| You dislike the result | `driftogram --undo-refit` returns to the previous topics |

After a refit, a topic that kept most of its turns keeps its name and colour.

## 4. Flag

Every flag is a fixed rule on counts, distances or token numbers. No model decides what is
interesting, so the same history always gives the same flags, and each one can be explained.
The rules and what each needs are listed under
[What gets flagged](02-reading-the-page.md#what-gets-flagged).

A flag appears only once there is enough history for its rule to mean something. A surge
needs four weeks; an expensive turn needs a hundred turns to compare with.

## 5. Show

The result is written into one page, and the command serves it on `127.0.0.1`, on a random
port, until you press Ctrl-C. The tree, the charts and the filters all run in your browser
from the data in that page. A few things ask the command: search by meaning, *Find similar*,
renaming a topic, saving a view and refitting.

The optional **map** is drawn by placing a sample of up to 3,000 turns so that similar ones
sit together, then putting the rest beside their nearest neighbours. It is a picture of the
same topics. Nothing is computed from it.

## What it costs to run

Measured on an Apple-silicon laptop.

| | |
|---|---|
| First run, about 60 turns and 530 actions, with the model download | About 70 seconds |
| First run, 1,472 turns and 8,054 actions, model already downloaded | 40 seconds |
| Later runs | 1 to 2 seconds |
| Building the tree, topics and keywords for 10,000 items | 0.7 seconds |
| Largest worker, on 10,200 turns and 61,000 actions | About 350 MB |
| The command while the page is open, same history | About 50 MB |

Heavy work runs in short-lived worker processes, one after another. The command that stays
open while you look at the page holds only the finished page.

## What is kept, and for how long

- Every turn in full for 90 days, then only daily counts for a year. Both are settings.
- One file, `~/.driftogram/driftogram.db`, readable only by you.

[Privacy and your data](04-privacy-and-data.md) has the full list, including the three
things that can leave your computer.

## Words used in this guide

| Word | Meaning |
|---|---|
| Turn | One prompt you typed, with Claude's reply |
| Automatic prompt | A prompt a program sent in your place. Left out of your history |
| Action | One thing Claude did: a tool call, a subagent run or a slash command |
| Topic | A group of turns about the same kind of work, found from the tree |
| Sub-topic | A part of a topic, one level down the tree |
| Group | The same as a topic, for actions: a kind of work |
| Fit, refit | Finding the topics, and finding them again |
| Unusual | Far from its topic's centre, or new and fitting no topic yet |
| Measure | What sizes are counted in: turns, tokens or estimated cost |
| Tokens | Input, output and newly cached tokens of a turn, plus its subagents'. Tokens read back from the cache are left out. |
| Cost | An estimate in dollars: every kind of token a turn used, cache reads included, at the list price of the model that used it |
| View | One of the six arrangements of panels in the left column |
| Panel | One report in the middle of the page: the tree, a chart, the list |
| The driftogram | The grid of topics by day that the tool is named after |
