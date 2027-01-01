# 2. Reading the page

## One screen, three columns

The page fills the window and does not scroll. Everything is one click away.

![The whole page: the Views list on the left with Topics selected, the topic tree, the per-day chart and the Interesting list in the middle, and the Filters column with the topics on the right.](img/overview.webp "The Topics view. Left: views. Middle: the panels of that view, under a sentence that says what it is for. Right: filters.")

| Column | What it holds |
|---|---|
| **Left: views** | Ways to look at the same history. **Highlights**, where the page opens: the few findings worth acting on, each with the one thing to do about it. **Audit**: your policies for Claude Code, and the findings to review. **Sessions**: one row for each session, above the topic tree. **Insights**: what a local AI model noted, when you use one. **Topics** (the topic tree, the per-day chart and what is interesting), **Over time** (per day, the longer view, the driftogram), **Effort**, **Breakdown** (bar charts), **List** and **Flags**. Views you saved are listed below them. |
| **Middle: panels** | The reports of the view you chose, under one sentence that says what the view is for. **Customise** opens a row that adds a panel to the view or takes one out: click *List* on the Topics view and the list appears beside the charts. **Reset** returns the view to its own panels. A panel that cannot be shown yet is greyed, and hovering it says why. |
| **Right: filters** | What is filtered now, how many items match, the topics, and a short list for each thing you can filter by. Clicking a chart in the middle changes this column, and clicking here changes the charts. |

The page is light or dark with your system. The button at the right of the top bar switches
between **Auto**, **Light** and **Dark**. Driftogram remembers the choice: the next run opens
in it, and so does the waiting page of a long first run, which has the same button.

![The Sessions view in dark mode, with the tree's tiles tinted on a night-blue page.](img/dark-mode.webp "Dark mode.")

A long panel, such as the list, scrolls inside itself. In a narrow window the three columns
stack and the page scrolls instead. Your view and its panels are kept in the address, like
the filters.

Above all of it, a banner appears when there is something to know about Driftogram itself:
a newer version, with the command that updates your install, or an announcement. See
[Announcements and new versions](03-commands-and-settings.md#announcements-and-new-versions).

## Highlights

The page opens on **Highlights**. Each card is one finding and what to do about it:

| Card | What it gives you |
|---|---|
| **Find a session by what you remember** | Type it in your own words. The sessions closest in meaning are listed, each with the command that resumes it. |
| **You keep typing these** | The prompts you have asked again and again. **Copy a skill request** copies a request for Claude Code to write a skill from them; **See them** lists the turns. Under them, **Short ones, typed word for word**: a few words typed five or more times, such as a commit-and-push at the end of the work, or a command of your own. A sentence with a changing name in it (a branch, a ticket, a number) counts as one, shown with … where the name goes. **Copy a request to automate it** asks Claude Code whether a line in CLAUDE.md, a slash command or a hook fits. |
| **Skills that fit your work** | Skills and plugins other people have published that are close to what you keep asking for, leaving out the ones you already use. Each says how many of your prompts it is close to, with one of them, and links to where it lives. **Look for skills** reads the public lists; see [below](#skills-that-fit-your-work). |
| **You said go ahead N times** | Turns that were only a yes, and the topics they come up in. Each is a moment Claude stopped and waited. |
| **You said no N times** | Plans you sent back, tools you refused, turns you stopped, by topic. These are your decisions, so they are not counted as failed actions. |
| **Why actions failed** | Failed actions by cause: a command that ended in an error, an edit before a read, a hook or permission, something that was not there, a timeout. Click a cause to see the actions. |
| **N sessions start the same way** | A prompt that opens session after session: a template, or a program. **See them** selects them; if a program sends them, the page writes the command that leaves them out. |
| **Where the money went** | The estimated cost three ways: by topic, by session and by single prompt, the costliest first, each a click away from what is behind it. Also how few sessions took half of it, the cost per active day, and the share spent in sessions long enough to be compacted. **I pay a flat monthly fee** rewords the figures as what the work was worth at list prices, not a bill. |
| **How you work** | Hours of Claude working, the days you ran sessions side by side and how many at once, and your own commands, skills and helpers (sub-agents) with how often each ran and failed. |
| **What changed, and what went badly** | Topics that surged or went quiet, rough turns and runs of near-identical prompts. |
| **Audit** | How many findings in your history are left to review, the most serious or newest of them (never one marked *may be nothing*), and the policies with the most, serious ones first. See [Audit and guard](09-audit.md). |
| **Tell Claude once**, **Left unfinished** | From a local AI model, when one has read your sessions. Without one, a card says what it would add and how to turn it on. See [Insights from a local AI model](08-insights-from-a-local-model.md). |
| **Your week, written up** | Copies the recap of the last seven days as Markdown. |

Every card leads to the view that holds the detail.

![Highlights: the search box with four things to try, how far back the history goes, the four answer tiles, the notice that the guard is on with its buttons, and the box to ask your history a question.](img/highlights.webp "Highlights, where the page opens.")

![Further down Highlights: 78 go-aheads and 42 plans sent back, each by topic; why 840 actions failed, by cause; where the money went; hours of work with the skills and helpers used most; and what changed.](img/highlights-counted.webp "The cards that are counted from your history, with no model involved.")

![Further down Highlights: two things said in more than one session with a Copy for CLAUDE.md button, what was left unfinished, and a box to ask a question of the whole history.](img/highlights-model.webp "The cards that come from a local AI model, once one has read your sessions.")

Press **/** anywhere to go to the search.

Three things these cards rest on:

- **Habits are matched word for word.** A prompt of twelve words or fewer counts when it was
  typed five or more times in three or more sessions, whatever its capitals and punctuation.
  A thank-you is left out, and a bare yes is counted under *You said go ahead*.
- **What you declined did not fail.** When you send a plan back, refuse a tool or stop a
  turn, Claude Code records an error. Driftogram tells those apart by the error's own words
  and leaves them out of every failure count, on this view and the others. On the *Actions*
  page, the **Outcome** filter has *You said no* and the **Why it failed** filter has the
  causes: blocked by a hook or permission, an edit before a read, something that was not there, out of
  time, a command that ended in an error, too large to read in one go, called the wrong way, a page or
  service that did not answer, and stopped because a call beside it failed.
- **A worktree counts as its repository.** If you give each session its own copy of a
  repository (`repo/.worktrees/name`, `worktrees/repo/name` or `workspaces/repo/name`), the
  **Project** filter lists the repository once. The resume command still goes to the copy.

Highlights has the whole width: the Filters column and the panel chooser come back as soon
as you select something or open another view. Under the search box is a row of tiles, each a question with its answer for your history
(where the money went, what there is to review, whether a skill fits, what failed); each
one takes you to its card. **Ask your whole history
a question** takes a question and answers it from your own prompts closest to it, and from
a local model's notes when there are any. Claude answers unless you set a local model to;
see [who answers](08-insights-from-a-local-model.md#ask-a-question-of-your-whole-history).

### Skills that fit your work

People publish skills for a lot of common work: database migrations, tests in a given
framework, release notes, a design system. It is easy to keep doing by hand what a skill
would do for you, simply because you never came across it.

Driftogram downloads a few public lists of skills and plugins, then compares each line of
them with your own prompts, on your computer. A skill is suggested when it is close to at
least three of your prompts in two or more sessions, and you do not already use it. When
little fits that firmly, the nearest few are shown as well, marked **looser match**.

- **Nothing about your history is sent.** Each list is one fixed address, downloaded whole.
  Nothing is searched for on anyone's server; the matching happens here.
- **Each suggestion shows its evidence**: how many of your prompts it is close to, one of
  them, and **See them** for the rest.
- **A skill is someone else's work.** Follow the link and read what it does before you
  install it. Driftogram does not install anything.
- The lists are read on the first run and once a week after that. **Read the lists again**,
  or `driftogram skills --update`, reads them now. `driftogram skills off` stops Driftogram
  reading them by itself; the button still works.

![The card Skills that fit your work: eight skills, each with the list it came from, one line about what it does, how many prompts and sessions it is close to with one prompt quoted, and a See them button.](img/skills.webp "Skills matched to the example history. The prompts quoted are made up; the skills are real entries from the public lists.")

**Where it looks.** The lists that come with Driftogram are the Claude plugin directory and
two widely used community lists of skills; the card names them, with links. Plugin marketplaces you
have already added to Claude Code are read from your disk, with no download. To add a list
of your own, or switch one off, write `skill-sources.toml` in Driftogram's folder
(`~/.driftogram`):

```toml
[[source]]
name = "Our team's skills"
kind = "list"          # a Markdown list:  - [Name](https://link) - what it does
url = "https://raw.githubusercontent.com/our-org/skills/main/README.md"
home = "https://github.com/our-org/skills"

[[source]]
name = "Our marketplace"
kind = "marketplace"   # a Claude Code plugin marketplace file
url = "https://raw.githubusercontent.com/our-org/plugins/main/.claude-plugin/marketplace.json"
install = "/plugin install {name}@our-org"

[[source]]
name = "Awesome Claude Skills (Composio)"   # the name of one that comes with Driftogram
enabled = false                # switches it off
```

`kind` can also be `json`: a list of objects with `name`, `description` and `url`. Only
`https` addresses are read. To add a list for everyone, see
[CONTRIBUTING](../../CONTRIBUTING.md#adding-a-list-of-skills).

## Prompts and Actions

| Page | One item is | It answers |
|---|---|---|
| **Prompts** (opens first) | A turn: something you asked for, with Claude's reply | What have I been using Claude Code for? |
| **Actions** | One thing Claude did: a tool call, a subagent run, or a slash command | What did Claude actually do, and where did it struggle? |

Switch with the **Prompts** and **Actions** buttons at the top. **A selection on one page carries over to the other.**
Select a topic on *Prompts*, switch to *Actions*, and you see what Claude did for that kind of
request. A chip such as `from Prompts selection (49)` shows the link; remove it to see everything.

![The Actions page on its Groups view: a tree of three kinds of work, Running commands, Reading and editing files and Database work, each with its parts inside.](img/actions-overview.webp "The Actions page. Its tree groups what Claude did into kinds of work.")

## The topic tree

The tree is the centre of the **Topics** view. Each tile is a topic, and its area is that topic's
share of what is selected. A topic with room to spare shows its sub-topics inside it. Tiles too small
to carry a name are gathered into one, **+3 smaller**; hover it for their names, or open the topic to
see each.

| To do this | Do this |
|---|---|
| Read a tile | Hover over it: turns, tokens and their shares, tokens per turn against the average, which model did the work, sessions, when it was last active, failed actions, flagged turns and keywords |
| Open a topic | Click it. Its sub-topics become the tiles, the same figures appear in a row above them, and everything else on the page filters to it. |
| Filter to one sub-topic | Click it, inside a topic or after opening one |
| Go back | Click **All topics** above the tiles |
| Select several topics | Shift-click each one |
| Size by tokens or cost instead of turns | Switch **Measure** to *Tokens* or *Cost* (*Prompts* only) |

![The topic tree with the pointer on the Request ids tile inside API endpoints. A tooltip lists its turns, tokens, tokens per turn, model, sessions, failed actions, flagged turns and keywords.](img/tree-tile-figures.webp "Pointing at a tile shows its figures.")

![The Payments and webhooks topic opened. A row of figures sits above five sub-topic tiles, and the Filters column shows the topic as a chip with its sub-topics listed below it.](img/tree-topic-open.webp "A topic opened. Its figures are in a row above its sub-topics, and the rest of the page is filtered to it: the per-day chart shows only its turns.")

The tree follows every other filter. Pick a project or drag across some days and the tiles
resize to show what that selection was made of.

![The topic tree sized by tokens. Database migrations and Docs and write-ups are now the largest tiles.](img/tree-by-tokens.webp "The same tree with Measure on Tokens: a tile's area is what the topic cost, not how often you asked.")

On *Actions*, **Colour by: Tool** turns the tiles into tools. With too little history for
topics, the tiles are your projects.

How topics are found: similar turns are gathered into small groups, and the groups are joined
pair by pair into a tree, always the two that are most alike. The top branches are the topics
and the branches under them are the sub-topics. A handful of stray turns never becomes a topic
of its own: a topic is at least 8 turns and 2% of your history.

## The map

The map is an optional panel: press **Customise**, then **Map**, to add it to a view. Each dot
is a turn (or an action). Similar ones sit close together, and the colour is the topic. The map
is only a picture of the same topics; the topics come from the tree.

![The Topics view with the row of panels opened by Customise and the Map panel added below the tree: coloured groups of dots, each labelled with its topic name.](img/map-panel.webp "The Map panel added to the Topics view.")

| To do this | Do this |
|---|---|
| Read a dot | Hover over it |
| Select one dot | Click it |
| Select an area | Press **Select area**, then drag a box. Shift-drag also works. |
| Zoom | Scroll, or press `+` and `-` with the map focused |
| Move around | Drag, or use the arrow keys |
| Go back to the full view | Press **Reset view**, or `0` |

What the marks mean:

| Mark | Meaning |
|---|---|
| Coloured dot | A turn in that topic |
| Grey dot with a ring | Unusual: it fits no topic, or sits far from its topic's centre |
| Hollow dot with a dashed edge | Part of a possible new topic (see below) |
| Smaller dot | A short reply such as "yes" or "continue". It sits beside the turn before it and shares its topic. |
| Larger dot | An expensive turn (*Prompts*) or an action with a very large output (*Actions*) |
| Red ring (*Actions*) | The action failed |

Topic names are written on the map. Zoom in and they are replaced by sub-topic names.

At most eight topics get their own colour. The rest are grey and listed with the other topics.

## Topics and sub-topics

The **Topics** list in the Filters column shows the topics with their sizes.

- **Click a topic** to show only it. Click more to add them. Click again to remove.
- With one topic selected, **Split** recolours its dots by sub-topic and lists the sub-topics, which you can click in turn. Split appears for topics that have sub-topics, which needs about 24 turns in the topic.
- **Rename** changes a topic's name. Type and press Enter.
- Hovering a topic shows its keywords.

On *Actions* the groups are kinds of work, such as "running tests" or "git". **Colour by
Tool** switches the colours and the list in the Filters column to tools instead.

### Topics stay put

Driftogram does not reshuffle your topics every time you open it. New turns are placed into
the topics that exist, and no dot moves.

When you start a genuinely new kind of work, those turns fit nowhere and show as unusual.
Once eight or more of them sit close together they are marked as a **possible new topic**,
and a notice offers **Refit to confirm**. A refit recomputes the topics. Topics that kept
most of their turns keep their name and colour.

Topics are also recomputed automatically when your history has doubled since the last time.
If you dislike a refit, `driftogram --undo-refit` returns to the previous topics.

## Filters stack

Almost everything on the page is a filter, and they combine.

| Click or drag | Filters to |
|---|---|
| A topic in the Filters column | That topic |
| A bar in the *Breakdown* view, or a row in a list in the Filters column | That value: a project, a session, a tool, a token range, and so on |
| Across the per-day chart | That date range |
| A cell in the driftogram | That topic on that day |
| A box on the map | The dots inside it |
| Model | Turns answered by that model. When a turn used more than one model, it counts under the one that spent most of its tokens. On *Actions*, a subagent run counts under its own model and every other action under its turn's model. |
| An item under *Interesting* | The turns or topic it refers to |
| Text in the search box | Turns whose text contains it |

**Whatever you click, the turns behind it are listed.** While anything is selected, a list
headed "N turns in this selection" shows under the other panels in every view, each turn with
its session, topic, tokens and a button that copies the command to resume that session.
Clear the selection and the list goes away again.

![The Topics view filtered to one model. The chip reads model: opus-5-5, and the tree has reshaped to the topics that model worked on.](img/filter-by-model.webp "One filter, set from the Breakdown view: the turns answered by one model. The tree, the per-day chart and the Interesting list all follow it.")

Each active filter appears as a chip at the top of the Filters column, whichever chart you
clicked. Remove one with its `×`, or all with **Clear all**. The address in your browser holds the filters, so reloading or going back
returns you to the same view.

If nothing matches, the tree says so and offers **Reset filters**.

## Session names

Driftogram reads every Claude Code session it can find, across all your projects, and each
one has a name.

- **Where the name comes from.** Claude Code writes a short title for each session as you work, and Driftogram uses it. If you renamed the session in Claude Code, your name is used. If a session has no title, its first prompt (shortened) stands in.
- **Filter by session.** The **Session** list in the Filters column, on both pages, shows your sessions newest first with their sizes. Click one to see only that session; click more to add them. It combines with every other filter.
- **See it on every turn.** The session name appears when you hover a dot and in the list of turns.
- **From the command line**, `driftogram --session "part of the name"` opens the page for one session only. See [Commands](03-commands-and-settings.md#everyday).

The list shows the ten most recent sessions. To reach an older one, use the search box, a
date range, or `--session`.

## Turns, tokens or cost

The **Measure** switch at the top of *Prompts* changes what everything counts. On **Turns**,
a topic's size is how many times you asked. On **Tokens**, it is what those turns cost: the
legend shows each topic's tokens and share, the per-day chart, the longer view and the
driftogram stack tokens, and a dot's size follows its tokens. Use it to answer "what subject
used up my allowance", which a per-day or per-session cost tool cannot.

## Sessions

The **Sessions** view has one row for each session, most recent first, with the topic tree
under it.

![The Sessions view: a sentence saying what the view is for, eight sessions listed most recent first with their dates, turns, tokens, cost, topics and failed actions, and the topic tree under them.](img/sessions.webp "The Sessions view.")

| On a row | It means |
|---|---|
| The coloured strip | The topics the session was about, in their share of its turns |
| The name | The title Claude Code gave the session, your own name for it, or its first prompt |
| The line under it | When it last ran, how many turns, tokens, its main topics, how many times it was compacted, and failed actions |
| **Copy resume command** | `cd <project> && claude --resume <session id>`, ready to paste in a terminal |

**Most recent**, **Most tokens** and **Most turns** change the order. Click a row to see that
session's turns in the list below; click it again to let go. A click on a topic in the tree
narrows the rows to the sessions that touched it, and the count then reads "2 turns of 23".

![The Sessions panel ordered by most tokens. Each row has a strip of topic colours, the session's name, its dates, turns, tokens, topics and failed actions, and a Copy resume command button.](img/sessions-by-tokens.webp "The sessions of the example history, the most expensive first.")

## Finding a session again

![The Sessions view after a search by meaning for customers charged twice. Twelve sessions are listed, best match first, each showing the turn about a webhook delivered twice that matched, above the tree and the thirty turns themselves.](img/search-by-meaning.webp "Search by meaning for \"customers charged twice\". None of these turns contains those words.")

- **Typing in the search box** narrows the page at once to prompts that contain those words.
- **Enter, or Find by meaning**, finds the work that means the same in other words: "people
  bounced back after signing in" finds the login-redirect work. It runs on this computer with
  the same model that placed the dots and takes a moment. The answer is the sessions that
  hold the closest turns, best match first, each showing the turn that matched, with the
  turns themselves listed below.
- **Find similar**, on any turn in the list, shows the turns most like it in any session.
- **Copy resume command**, on any turn or action in the list, copies
  `cd <project> && claude --resume <session id>`. Paste it in a terminal to carry on there.
- From a terminal: `driftogram find "what you remember"`.

### A skill from what you found

Whenever turns are selected (a search, a row of *Asked again and again*, a topic), a bar
appears above the panels. It says how many are selected and has **Copy a skill request**,
**Copy resume command** when they are all one session, and **Clear**. It copies a request for Claude Code that lists up to
twelve of the selected asks and tells Claude to write a skill from them, or a slash command or
a line in `CLAUDE.md` if that fits better. Paste it into Claude Code in your project.
Driftogram writes nothing itself and sends nothing anywhere: the request holds your own
prompts, and it goes only where you paste it. `driftogram skill "what you keep asking"` prints
the same request in a terminal.

![The bar above the panels after a search: 30 turns selected, the search as a chip, a Copy a skill request button and Clear.](img/skill-request.webp "The selection bar appears whenever turns are selected.")

## Where effort went

The **Effort** view has three cards on *Prompts* and one on *Actions* that add up work that may
have been avoidable. They count over your current selection, and clicking a row shows its
items in the list below.

- **Sessions that cost the most** (*Prompts*): the six sessions with the most tokens, each with
  its share, how many times it was compacted and how many heavy outputs it had. A long session
  carries everything said so far into every turn, so a few of them can hold most of the cost.
  Click one to see its turns.
- **Where effort went** (*Prompts*): the share of tokens in rough turns, runs of near-identical
  prompts, asks repeated across sessions, the most expensive turns, and sessions long enough
  to be compacted. A turn can be in more than one row.
- **Asked again and again** (*Prompts*): the same ask typed in three or more sessions. These are
  candidates for a skill, a slash command or a line in `CLAUDE.md`.
- **Read again and again** (*Actions*): files read three or more times within one session.
  Each read spends context.

![The Effort view: cards for the sessions that cost the most, where effort went by share of tokens, and asks repeated across sessions, with the list of turns below.](img/effort.webp "The Effort view on Prompts.")

They are observations. A long session or a repeated ask is often the right thing to do.

## The recap

**Copy recap** puts a Markdown summary of the last 7 days on your clipboard: what you worked
on by topic with turns and tokens, your sessions with resume commands, and what is worth a
look. `driftogram recap` prints the same. It is made from counts and names; no language
model is involved.

## The panels

![The Over time view: turns per day, the longer view by week over the past year, and the driftogram grid of topics by day with a column comparing the last seven days with before.](img/over-time.webp "The Over time view: per day, the longer view, and the driftogram.")

![The Breakdown view: bar charts for project, session, model, what the turn involved, tools used, tool calls per turn, tokens per turn and flags.](img/breakdown.webp "The Breakdown view on Prompts. Every bar is a filter.")

- **The longer view.** Turns (or actions) per week over the past year, stacked by topic. It appears once Driftogram has counts older than the turns on the map, which by default is after 90 days. A dashed line marks where full detail begins. Left of it there are only counts. The project filter and the topic filter (on *Actions*, the group or tool filter) apply to this chart. Search, sessions, flags and the other filters do not, because they need the text and the per-turn facts, which are no longer kept that far back; the chart says so when one of them is on. A topic that no longer exists is drawn grey.
- **Per day.** Turns (or actions) per day, stacked by topic. Drag across it to pick dates. On *Actions*, a small triangle marks a day when a long session was compacted.
- **The driftogram.** A grid of topics by day. A darker cell means that topic took a larger share of that day. Once you have more than a week of history, a column on the right compares the last 7 days with everything before: `▲ +12 pts` means the topic's share rose by 12 percentage points.
- **Breakdown.** Bar charts of the same things the Filters column lists. On *Prompts*: project, session, what the turn involved (touched files, ran a subagent, had a failed action, no tool calls), tools used, tool calls per turn, tokens per turn, and flags. On *Actions*: tool (with its failure rate), shell command, file type, most-touched files, outcome, output size, project, session, and flags.
- **List.** The items themselves, newest first. A long paste is shown by its first six lines, with **Show the rest**. How many match, which topics they are made of and their most distinctive words are at the top of the Filters column.

## What gets flagged

![The Flags view: the Interesting list with a surge, repeated asks, a topic gone quiet and rough turns, beside the list of turns.](img/flags.webp "The Flags view: what the rules found, beside the turns themselves.")

The *Interesting* panel lists what the rules found, with flags about a whole topic first.
Every flag is a plain rule on counts, distances or token numbers; no language model is
involved. **A flag appears only when there is enough history for it to mean something**, so
a new user sees few of them. A row for something asked again and again quotes the ask. Beside the
panel, the list shows the flagged turns until you click a flag, which narrows it to that one.

**Many flags of one kind are one row.** When more than three single turns or actions carry
the same flag, the list shows one row for all of them, such as "84 expensive turns" or
"599 heavy outputs". Click it to see every one. Each item still carries its own mark, so
the *Flagged* filter works as before.

| Flag | It means | Needs |
|---|---|---|
| Unusual turn | It fits no topic, or sits far from its topic's centre | Topics |
| Possible new topic | Eight or more recent unusual turns that sit close together | Topics |
| Surge | A topic had more than twice its weekly average this week, and at least 5 turns | 4 weeks of history |
| Gone quiet | A topic was active in at least 3 earlier weeks and has had nothing for 14 days, while you worked on other things. When nothing at all happened in those 14 days, no topic is listed. | 6 weeks of history |
| Expensive turn | Tokens above the 95th percentile of your turns, and above 20,000 | 100 turns |
| Expensive topic | A topic whose typical turn uses at least twice the tokens of your typical turn, with at least 10 turns | 100 turns |
| Going in circles | Five or more near-identical prompts in a row in one session | — |
| Rough turn | Three or more failed actions in one turn | — |
| Half of all tokens went to N sessions | The fewest sessions that together hold half of your tokens are 25 or fewer, and no more than a tenth of your sessions | 20 sessions, 100 turns with tokens |
| Long session | The session grew long enough for Claude Code to compact it. One flag per session, saying how many times | — |
| Asked again and again | Prompts that mean the same, typed three or more times in three or more sessions. Every prompt in a group is close to every other, so a group is one ask and its near variants, not a chain of loosely related ones. Slash commands are not counted: they are already saved prompts. | — |
| Repeated action | The same action three or more times in one turn | — |
| Heavy output | An action whose output is above the 95th percentile and above 20,000 characters | 200 actions |
| Failure cluster | An action group or tool that fails at least twice as often as your overall rate, with at least 10 actions | 200 actions |
| Unusual action | An action that fits no group | Action groups |

These are observations, not alarms. By design about 5% of turns are "expensive" once you
have 100 of them.

**Tokens** counts input, output and newly cached tokens, plus what the turn's subagents
used, read from the subagents' own records. Tokens read back from the cache are left out,
because they would swamp everything else.

**Cost** is an estimate in dollars. Each kind of token (input, output, cache written, cache
read) is priced for the model that used it, at Anthropic's list prices, so cache reads count
for little each and output for a lot. It is the better measure for "what did this cost me",
and it is not a bill: a subscription is not charged per token. A model the price table does
not know is left out and named at the foot of the page. The longer view shows cost too: a
day's cost is worked out when the day is summarised and kept with its counts, so weeks
summarised before Driftogram kept cost show none. See `driftogram prices` in
[Commands and settings](03-commands-and-settings.md).

## Saving a view

When filters are active, the top of the Filters column offers:

- **Save view.** Type a name and save. The view appears in the left column under *Saved views* and reopens the same filters.
- **Name this selection with Claude.** Asks Claude for a short name and saves the view under it. It sends the selection's distinctive words and three example turns, on the model you chose, and only when you click. It needs at least 5 items and is hidden if you turned Claude naming off.

Next: [Commands and settings](03-commands-and-settings.md).
