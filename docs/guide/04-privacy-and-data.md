# 4. Privacy and your data

## The short version

- Everything is read, embedded and analysed **on your computer**.
- One thing of yours leaves it by default: a few example turns per topic, sent to Claude to name the topics. `driftogram --names keywords` turns that off.
- A few public files are downloaded, with nothing of yours in the request: the embedding model once, lists of published skills weekly, and Driftogram's announcements at most once a day. The last two each have an off switch.
- Everything is in one folder that only you can read, and one command deletes it.

## What is stored

Driftogram keeps one file, `~/.driftogram/driftogram.db`, readable only by your user account.

| Stored | Detail |
|---|---|
| Your turns | The prompt (first 1,000 characters), the start of Claude's reply (400 characters), the time, project, session, token counts, and the name of the model that answered |
| Actions | The tool, a one-line description, the target (file path, command, search pattern or address), whether it succeeded, the size of its output, and the first 200 characters of an error |
| Vectors | One list of numbers per turn and per distinct action, computed locally |
| Topics | Names, keywords, colours and each item's position on the map |
| Session titles | The short title Claude Code wrote for each session, passed through the secret filter |
| The audit's findings | The policy's name, the command, path or address with secrets masked, the session, the time and whether it was reviewed. See [Audit and guard](09-audit.md) |
| Your settings and saved views | |

**Not stored:** the output of tools. File contents and command output stay in Claude Code's
own files. Only their size is recorded.

The embedding model (about 65 MB) is kept in `~/.driftogram/models/`.

## Secrets

Before anything is stored, text that looks like a key or token is replaced with
`[redacted]`: common key formats (such as `sk-…`, GitHub and Slack tokens, AWS key ids,
bearer tokens, JWTs), private key blocks, values assigned to names like `API_KEY` or
`PASSWORD`, and passwords inside addresses.

This catches recognisable shapes. **It is not a guarantee.** An unusual secret pasted into a
prompt will be stored as you typed it.

## How long it is kept

Claude Code deletes its own session files after 30 days by default. Driftogram keeps what it
has read for longer, in two steps. The first run tells you this.

1. **Every turn, in full, for 90 days.** That is the text, the embeddings and the place on
   the map.
2. **Daily counts only, for a year.** When a day is older than 90 days, its text and
   embeddings are deleted. What stays is how many turns, actions, failed actions and tokens
   there were that day, by topic, tool, action group and project. No prompt text is kept, but
   topic names are, and a topic name is made from your prompts.

Both stay on your computer. Nothing is uploaded, and there is no account.

- `driftogram --keep 30` matches Claude Code's 30 days. Any number of days works, or `forever`.
- `driftogram --history 180` keeps the daily counts for half a year. `forever` also works.
- Shortening `--keep` deletes detail on the next run, and that cannot be undone. The counts
  for those days are kept.
- `driftogram forget …` deletes by project, by date, or everything. See [Commands](03-commands-and-settings.md#your-data).
- Forgetting also deletes what a local AI model noted about the sessions it touches, and the audit’s findings in them.

## What leaves your computer

| When | What is sent | To |
|---|---|---|
| First run only | A request to download the embedding model | Hugging Face |
| Only when you run `driftogram analyse` or `driftogram ask`, after choosing a model with `driftogram ai use` | The stored text of each session: your prompts, the start of each reply, what was done and what failed. For `ask`, your question, the model's notes on your sessions, and the twelve prompts of yours closest to the question, each with the start of the reply | The AI model you chose, on this computer or your local network. An address anywhere else is refused unless you chose it with `--remote`. |
| Only if you connect a hosted model with an API key on the Audit view | The same session text as the row above, and for a policy set to ask as it happens, the one action about to run. Your key goes only to that provider | The provider you chose |
| When you ask your history a question, have the week written up or press **Draft it** on a policy, unless you set a local model to do it with `driftogram ai answers local` | For a question: the question, the twelve prompts of yours closest to it, each with the start of Claude's reply, and the notes on your sessions if a local model made any. For the week: the notes on its sessions, or what you typed in them. For a draft: the sentence you wrote. Never with `--names keywords` | Claude, through your Claude Code login |
| Only for a policy you set to ask the model as it happens | The one action Claude is about to take: the tool and the command, path or address | The AI model you chose, on this computer or your network |
| Only when you run `driftogram prices --update` | A request to download a public price list. Nothing from your history is in it. | GitHub |
| At most once a day when Driftogram runs, and when you run `driftogram announcements check`. Never after `driftogram announcements off`, or with `DRIFTOGRAM_ANNOUNCEMENTS=off` set | A request to download one public file, `announcements.json`: the latest version and a short list of announcements. The request carries no version, no identifier and nothing from your history. Which announcements are for your version is worked out on your computer. As with any download, the server sees the address your computer connects from | GitHub |
| On the first run and once a week after that, and when you press **Read the lists again** or run `driftogram skills --update`. Never after `driftogram skills off`, except when you press the button | A request to download each public list of skills, whole. Nothing from your history is in it, and nothing is searched for on a server: the matching is done on your computer | GitHub, or wherever a list you added lives |
| When topics are found or refitted, unless you ran with `--names keywords` | Each topic's keywords and three example turns, each cut to 200 characters and passed through the secret filter | Claude, through your Claude Code login |
| When you click *Name this selection with Claude* | That selection's distinctive words and three example turns | Claude, the same way |

A request to Claude runs apart from your own work with Claude Code. It has its own
instructions and no tools, it does not read your `CLAUDE.md`, hooks, plugins, skills or MCP
servers, and it is not saved as a session, so it never shows up in your history or in
Driftogram's page.

Nothing else. There is no telemetry and no account. The page in your browser asks only
the Driftogram command on your computer: the announcements it shows were fetched by that
command, not by the page. Policies are checked on your computer.
The guard, which is on from the first run, changes one other file: without the plugin, one
hook is added to Claude Code's `settings.json`, and taken out when you turn the guard off. **Search by meaning, find similar, the recap,
the repeated-ask detection and the long-term counts all run on your computer.**

The page holds your project folder paths, so it can build the resume command. A copy exported
with `--no-text` leaves the paths and the recap out.

The turns sent for naming are ones you already sent to Claude when you typed them. To send
nothing at all, run `driftogram --names keywords`.

## The page in your browser

- It is served only on `127.0.0.1`, on a random port, and only while the command is running.
- The address contains a one-time token. Without it, requests are refused, so another website open in your browser cannot read the page.
- **The page contains your prompts.** Anyone who can see your screen can read them, and anyone you give the address to on the same machine can open it while the command runs.

## Files you create

- **`driftogram export`** writes a file that contains your prompt text (each turn cut to 300 characters) unless you add `--no-text`. Treat it like a document full of your prompts. With `--no-text`, session names are left out too, because a title is a summary of what you asked; sessions appear as `session` and the start of their id.
- **`driftogram share`** writes an image with topic names and counts only. Look at it before posting: a topic name can itself give something away. Leave one out with `--hide "name"`.

## Removing everything

```
driftogram forget --all      # delete the stored history
rm -rf ~/.driftogram         # also remove the embedding model and settings
```

If you installed the plugin, uninstall it as well so it stops reading new turns.

Next: [Troubleshooting](05-troubleshooting.md).
