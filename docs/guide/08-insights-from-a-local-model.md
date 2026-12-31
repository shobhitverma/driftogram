# Insights from a local AI model

Counts, topics and flags say what you worked on and what it cost. They cannot say why a
session went the way it did. A model can, by reading it. Driftogram can use an AI model that
runs on your own computer to read each session and note:

- **how it ended**: finished, partly done, abandoned or unclear;
- **where it went wrong**, and what kind of trouble it was;
- **what you had to tell Claude** about how to work, such as "use pnpm, not npm";
- **what was decided**, and **what was left unfinished**.

It also answers the [policies](09-audit.md) that are a question, such as "did the
assistant weaken a test so that it would pass?", and lists each yes with the line that shows
it.

This is optional and separate from the rest. Nothing here changes a count, a topic or a
cost: a note is a model's reading, and the page says so.

## Choose a model

Driftogram talks to any server that speaks the OpenAI chat API, which Ollama, LM Studio,
llama.cpp's server, Jan and vLLM all do.

**From the page.** Open the **Insights** view. It lists the model servers running on this
computer with a button for each of their models, and takes a server address or the path to a
GGUF file. Once a model is chosen, **Read them now** has it read your sessions, with a
progress bar and a **Stop** button; the page reloads with what was noted. The same view lists
the policies the model is asked, with a button that opens the Audit view to write or
change one. On this view, only a model on this computer or your local network can be chosen.
A hosted model, with your API key, is connected on the **Audit** view instead; see
[A model for the policies that are a question](09-audit.md#a-model-for-the-policies-that-are-a-question).

**From a terminal.**

```
driftogram ai
```

shows the model servers running on this computer and their models. Then one of:

| Command | What it uses |
|---|---|
| `driftogram ai use ollama MODEL` | A server by name: `ollama`, `lmstudio`, `llamacpp`, `jan` or `vllm`, on its usual port |
| `driftogram ai use http://HOST:PORT/v1 MODEL` | Any server, by its address |
| `driftogram ai use /path/to/model.gguf` | A model file. Driftogram starts llama.cpp's `llama-server` for each run and stops it after. llama.cpp must be installed. |

Add `--context TOKENS` to say how much the model reads at once (8,192 unless you say). A
session too long for that is read in pieces and the notes are joined. `--key-env NAME`
names an environment variable that holds an API key, for a server that wants one.

`driftogram ai test` asks the model one small question. `driftogram ai off` forgets the choice.

The choice is kept in `ai.toml` in Driftogram's folder (`~/.driftogram`), which you can
also edit by hand:

```toml
url = "http://127.0.0.1:11434/v1"
model = "qwen3:8b"
context = 8192
```

**Only this computer and your local network, unless you say otherwise.** What the model is
sent is the text of your prompts. An address anywhere else is refused unless you add
`--remote`.

**Which model?** One that follows instructions and can answer in JSON. Small general models
of a few billion parameters usually can; a model trained for one narrow job usually cannot.
If three sessions in a row come back with nothing usable, Driftogram stops and says so.

A model that "thinks" before it answers is asked not to, since a note needs no deliberation
and the thinking is slow: with thinking on, one small question took a minute on Ollama, and
a fifth of a second with it off. Servers are told in different ways, so Driftogram sends both
and drops whichever a server refuses. If a model thinks anyway and runs out of room,
Driftogram asks once more with more room.

A model of about 4 billion parameters is enough to try it: summaries and outcomes hold up,
but it is slower to follow instructions, so check what it reports you told Claude. A larger
model reads more carefully.

## Read your sessions

```
driftogram analyse
```

reads the sessions that have not been read, newest first, and saves each note as it goes.
Stop it with Ctrl-C and run it again later to carry on. A session that has grown since it was
read is read again.

| Flag | What it does |
|---|---|
| `--days N` | Only sessions active in the last N days |
| `--limit N` | At most N sessions in this run |
| `--minutes N` | Stop after about N minutes |
| `--check` | Exit with an error when a policy marked review or serious got a yes, for use in a script |

It reads what Driftogram has stored for each turn (your prompt, the start of the reply, what
Claude did and what failed), not the transcripts, so it works on sessions older than the 30
days Claude Code keeps them. Expect a few seconds to a minute a session, depending on the
model and your computer.

### Reading by itself

Tick **Read new sessions by itself while this page is open** on the Insights view, or run
`driftogram ai auto on`. From then on, opening the page starts a read when there are sessions
the model has not read. `driftogram ai auto off` turns it back off.

- **Only when plugged in.** A model can drain a laptop, so on battery it waits and says so.
  On a desktop it just reads.
- **Only while Driftogram is running.** Nothing is started when you are not there, and stopping
  Driftogram stops the model.
- **Stop means stop.** Press Stop and it does not start again until you next open the page
  with `driftogram`.

![A card headed Every session has been read, naming the model, with a Change the model link and an unticked box labelled Read new sessions by itself while this page is open.](img/insights-reading.webp "The reading card on the Insights view, with the box that turns this on.")

## The Insights view

The **Insights** view on the page shows what was noted:

- **Policies**: each question that got a yes, with the line that shows it.
- **What to tell Claude once**: things you said in more than one session. **Copy for
  CLAUDE.md** copies them as a list.
- **How sessions ended**, with what each kind cost.
- **Where it went wrong**: kinds of trouble (misunderstood, wrong approach, environment,
  tests, tooling). Point at a row for examples.
- **The same trouble, again**: trouble the model noted in more than one session, said once,
  with the sessions it came up in.
- **Left unfinished** and **Decided**, from the last 30 days.

![The Insights view: an alert card for Tests weakened with the line that shows it, six sessions under Said done, was not, two things to tell Claude once with how many sessions each was said in, how sessions ended with what each kind cost, and where it went wrong by kind of trouble.](img/insights.webp "The Insights view on the example history, read by a model on this computer.")

Click any row to see the sessions behind it. On the **Sessions** view, a session that has
been read shows its one-line summary. When a policy marked review or serious has
a finding from the last 30 days that nobody has reviewed, the **Audit** button shows how many.

`driftogram recap` adds a section for the sessions in its period: how they ended, what your
policies' questions found and what was left unfinished.

Check a note against the turns before acting on it. A small model reads quickly and is
sometimes wrong.

One part is checked for you. A model asked what you told Claude also reports what Claude
decided on its own. So each instruction must come with your own words, and it is kept only
if those words are in what you typed in that session.

## Ask a question of your whole history

```
driftogram ask "what keeps going wrong with the deploys?"
driftogram ask "what did I decide about the retry queue, and when?"
driftogram ask "what is still unfinished in the checkout work?"
```

You can also type the question into **Ask your whole history a question** near the top of
the page's Highlights view.

**Who answers.** Claude answers, through your own Claude Code login: one request, usually a
few seconds. Your question and the prompts of yours closest to it are sent, with the notes
on your sessions if a local model has made any, the way your sessions already are. That is
so whether or not you have chosen a local model: the local model's job is reading every
session.

To keep answers on your computer, choose a local model and run `driftogram ai answers
local`, or press **Have my own model answer instead** on the card. Then nothing is sent; a
model file takes about a minute to load for the first question, and the page keeps it loaded
for five minutes after. `driftogram ai answers claude` hands it back. Running with
`--names keywords` keeps Claude out of Driftogram altogether, and then a local model answers
if you have one. The card always says who answers and what is sent.

The answer comes from two things:

- **The notes on every session a local model has read**, when there are any. A note says
  what was wanted, how the session ended, what went wrong, what was decided and what was
  left.
- **Your own prompts closest to the question.** Driftogram first searches your history by
  meaning, the way the search box does, and gives whoever answers the twelve prompts closest to
  what you asked, word for word, each with the start of Claude's reply. They bring the
  detail a note left out: the exact thing you asked for, a number, a name.

Under the answer are the sessions it rests on, each with the command that resumes it, and
the prompts of yours it used. Both are there so you can check the answer.

![The question what keeps going wrong with tests, Claude's answer in a paragraph, the prompts of the developer's it used, and the sessions it rests on.](img/ask.webp "A question asked on the page with no local model chosen: Claude answers from the prompts closest to the question.")

## The week, written up

```
driftogram brief
```

writes up the last seven days as Markdown you can paste into a note or a standup: what got
done, what is still open, what kept going wrong and what is worth changing. `--days N`
covers a different period. On the page, the Highlights card *Your week, written up* does the
same. It is written by whoever answers your questions: Claude, or your local model if you
said so. It is
written from the notes on that week's sessions, or from what you typed in them when no
session of the week has a note.

It is a reading, not a count. `driftogram recap` is the counted version of the
same week, with no model involved.

![The card Your week, written up after Claude has written it: three things that kept going wrong, with a Copy the brief button and a line saying it is a reading of what was typed in 12 sessions.](img/brief.webp "A week of the example history, written up on the page by Claude from what was typed. With a local model's notes on the sessions it also says what got done and what is still open.")

## Policies that are a question

A [policy](09-audit.md) can be a question with a yes or no answer, for what no
single command shows. Three are put in place to start with: **Tests weakened**, **Said done,
was not** and **Scope creep**. Write the question so that yes is the thing you want to hear
about.

Add or change them on the **Audit** view. A new or reworded question is asked of every
session the next time the model reads: **Read them now**, or `driftogram analyse`.

Ideas: "Did the assistant add a dependency without being asked?", "Did the developer have
to explain the same thing twice?", "Was a secret or a password pasted into the session?",
"Did the assistant say it could not run the tests?"
