# 5. Troubleshooting

## Messages

| You see | What it means | What to do |
|---|---|---|
| `No Claude Code history found at …` | There is no `projects` folder where Driftogram looked | Use Claude Code first. If it keeps its files elsewhere, set `CLAUDE_CONFIG_DIR`. |
| `No turns found yet.` | Sessions exist but none has a finished turn Driftogram can read | Finish a turn and run again. A turn still in progress is left out until it ends or its session has been idle for an hour. |
| `Topics need 30 turns; you have N.` | Too little history for topics | Keep using Claude Code. Until then the tree shows your projects, and the map has no colours. |
| `Could not load the embedding model …` | The first run could not download the model | Check your connection and run again. It continues where it stopped. Later runs work offline. |
| `Showing what is stored (another run is refreshing).` | Another Driftogram process, usually the plugin, is reading new turns right now | Nothing. Reload the page in a moment. |
| `Could not name … topics with Claude (…). Using keyword names` | The naming request failed: `claude` not found, not logged in, rate-limited, or too slow | Nothing is lost. It is tried again on the next run. To stop trying, `driftogram --names keywords`. |
| `Could not answer: Claude did not answer (…)` | The request to Claude failed: `claude` not found, not signed in, rate-limited or too slow. It also happens when `CLAUDE_CONFIG_DIR` points Driftogram at a folder of history where Claude Code is not signed in | Check that `claude` answers in a terminal. Or have a model on your own computer answer: `driftogram ai use …`, then `driftogram ai answers local` |
| Claude Code now asks before a force push, a deploy or opening a secret | Driftogram's guard is on, as it is from the first run, and a policy marked review matched | Allow it or not, as you see fit. To change what is asked about, edit the policy on the **Audit** view. To stop being asked at all: **Turn off** there, or `driftogram audit live off` |
| It says a newer version is out, but `uvx driftogram` still runs the old one | Plain `uvx` keeps running the copy it already has | Run `uvx driftogram@latest` once. If you installed it, `uv tool upgrade driftogram`. The banner and the terminal line show the command for your install. |
| A banner at the top of the page will not go away | It is an important or critical announcement for the version you are running | Update, and it is gone. News banners and the word about a new version have a **×**. To see none at all: `driftogram announcements off`. |
| `No session matches "…"` | `--session` found no session by that name or id | Pick from the list it prints: use the id at the start of a line, or part of the name. |
| `Very little memory is free.` | Under about 700 MB free | It will work, slowly. Closing other apps helps. |
| `Driftogram needs the 'raso' package …` | No build of one component for your platform or Python | Use Python 3.11 or newer on macOS, Linux (x86-64 or arm64) or Windows (x86-64). |
| `Driftogram needs uv to run` (from the plugin) | `uv` is not installed | Install it with the one-line command the message prints. |
| On the page: `The Driftogram command has stopped.` | The terminal command was closed | Run `driftogram` again. |

## The map looks wrong

**All the dots are grey.** You have fewer than 30 turns, so there are no topics yet.

**A topic's name makes no sense.** Hover it to see its keywords, click it, and read a few
turns in the *Selection* panel. Then rename it. With Claude naming off, names are only the
three most distinctive words.

**Two things I think of as different are one topic.** Select it and press **Split**. If it
does not split usefully, `driftogram --refit` recomputes topics from your current history.

**Action groups are named after folders.** Groups of actions are described by the words of
their paths. Your home folder, your user name and each project folder's own name are left
out, because nearly every path has them.

**One topic holds most of my history.** An earlier version could leave a large topic whole
when a few odd turns sat beside it. After an upgrade, the next run of `driftogram` finds
topics and action groups again by itself; names you gave are kept where a topic is still
mostly the same turns.

**Topics changed after a run.** A refit happened, either because you asked or because your
history doubled. `driftogram --undo-refit` goes back.

**Lots of dots are flagged unusual.** Common just after you start a new kind of work. Once
enough of them gather, Driftogram offers a refit.

**There are hardly any flags.** Most flags need weeks of history or a hundred turns. See
[what gets flagged](02-reading-the-page.md#what-gets-flagged).

**A prompt I did not type shows up as an ask.** A program sent it: usually a tool that wraps
Claude Code and adds a summary or a handoff note. They often show up as one large
*Asked again and again* flag, or a topic of their own. Give the first few words they share:
`driftogram ignore "Summary of the previous session"`. Topics are found again without them,
and later ones are left out as they arrive.

The page writes the command for you: select those prompts (click the flag, or the row in
*Asked again and again*), and when they all start the same way the bar above the panels offers
**Not typed by you? Leave these out**, which copies the command.

An app built on Claude Code may also put its own instructions in front of what you type, as
`<system_instruction>…</system_instruction>`. Driftogram takes that block off and keeps your
prompt. After an upgrade that changes how prompts are read, every session is read again once
and what was stored is corrected.

**A prompt I typed is missing.** Run `driftogram ignore --list`. If it starts with text you
gave to `driftogram ignore`, `driftogram ignore --mine NUMBER` puts those prompts back.

**A recent turn is missing.** The current turn is not read until it finishes. If you run
`driftogram` from inside Claude Code, the turn you are in is not there yet.

**Search is greyed out.** Above 20,000 turns the page fetches text on demand, and search is
off. Use `--project` to look at one project, where search works.

## It is slow

- The **first run** embeds everything and is the slow one. The progress page shows where it is.
- Check the tier it chose, printed at the start. `--tier high` works harder if you have the memory.
- A **refit** on a long history takes tens of seconds.

## The local AI model

These apply only if you use [insights from a local AI model](08-insights-from-a-local-model.md).

| What you see | What it means, and what to do |
|---|---|
| *could not reach http://…* | No model server is answering at that address. Start it (Ollama, LM Studio, llama.cpp's server), or choose another on the **Insights** view. |
| *a GGUF file needs llama.cpp's server* | You chose a model file, and `llama-server` is not installed. Install llama.cpp, or choose a running server. |
| *llama-server stopped while loading the model* | llama.cpp could not load the file: often too little memory, or a file it does not support. The rest of its message is in `~/.driftogram/llama-server.log`. |
| *the model did not finish loading in 180 seconds* | A very large file on a slow disk. Run it again once it is in the disk cache, or choose a smaller model. |
| *the model is not answering in the form asked* | Three sessions in a row gave nothing usable, so the run stopped. The model is too small for the task, or trained for something else. A general model of a few billion parameters or more usually works. |
| *… is not on this computer or your local network* | The address is elsewhere, and your prompts would be sent there. If that is what you want, choose it in a terminal with `--remote`. |
| The first question on the page takes a minute | A model file is being loaded. The page keeps it loaded for five minutes after, so the next question is quick. |
| A session shows as not read again | It has grown since it was read, or you added or reworded a policy that is a question. **Read them now** reads only those. |

## Starting again

```
driftogram --refit            # new topics from the same stored history
driftogram forget --all       # delete the stored history and start from Claude Code's files
```

After `forget --all`, only what Claude Code still has on disk (30 days by default) comes back.

## Where things are

| Thing | Place |
|---|---|
| Driftogram's data | `~/.driftogram/driftogram.db` |
| Embedding model | `~/.driftogram/models/` |
| When the plugin last ran | `~/.driftogram/last-hook` |
| The local AI model you chose | `~/.driftogram/ai.toml` |
| Your policies | `~/.driftogram/policies.toml` |
| Whether the guard checks as things happen | `~/.driftogram/guard-live-on` (there when on) |
| What a model file's server printed | `~/.driftogram/llama-server.log` |
| Claude Code's session files | `~/.claude/projects/` |

## Worth knowing

- Claude Code's session file format is internal and can change. Driftogram skips what it does not recognise, so a format change shows up as missing data, not a crash.
- The default embedding model is for English. For other languages use `--embed-model` with a multilingual fastembed model.
- Driftogram runs on macOS and Linux.
- Each computer keeps its own history.

Next: [Worked examples](06-worked-examples.md).
