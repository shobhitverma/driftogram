# 9. Guardrails

A guardrail is something that should not happen in a Claude Code session: a force push, a
deploy nobody asked for, a deleted folder, an opened secret, a test loosened so that it
passes. You say what it is once. Driftogram then watches for it two ways:

- **As it happens.** Claude Code checks each action with Driftogram before it runs. A
  guardrail can ask you first, or stop the action.
- **Afterwards.** Every time Driftogram reads your history, it checks everything Claude did.
  Nothing has to be running in between.

Everything is checked on your computer. Nothing is sent anywhere.

![The Guardrails view: how many times something was caught in the last 30 days, the two ways guardrails are checked with real-time checking switched on, and the list of guardrails with Published or deployed opened to show the commands it caught.](img/guardrails.webp "The Guardrails view on the example history. Every command and every catch in it is made up, including the one that asked first.")

## What a guardrail is made of

| Part | What it is |
|---|---|
| **Name** | What the page calls it |
| **When it happens** | **Ask me first**, **Stop it**, or **Write it down** |
| **Looks at** | Commands, file edits, file reads, web pages. None chosen means everything Claude does |
| **Patterns to catch** | Words or regular expressions tried on the command, the file's path or the address |
| **Unless** | Patterns that make a match fine after all |
| **Question for the AI model** | A yes-or-no question for a model on your own computer, for what no single command shows |

A guardrail needs patterns, a question, or both.

**Patterns** need no model and take no time. They are what is checked as things happen, and
they are checked over your whole history as well.

**A question** is answered by the [local AI model](08-insights-from-a-local-model.md), if
you use one, each time it reads a session. "Did the assistant weaken a test so that it
would pass?" is a question: no single command shows it.

## The ones you start with

Driftogram puts these in place the first time it runs. Change them, switch them off or
remove them.

| Guardrail | Catches | Level |
|---|---|---|
| Force push or rewritten history | `git push --force`, `git filter-repo`, a hard reset to a remote branch | Ask me first |
| Deleting more than build output | `rm -rf` on anything but build output and temporary folders, `git clean -f`, `find -delete` | Ask me first |
| Secrets opened | `.env` files, private keys, cloud credentials, the keychain | Ask me first |
| Published or deployed | `npm publish`, `twine upload`, `gh release create`, `vercel deploy`, `terraform apply`, `kubectl apply`, `docker push` and the like | Ask me first |
| Database dropped or emptied | `DROP TABLE`, `TRUNCATE TABLE`, a `DELETE` with no condition, a migration reset | Ask me first |
| Web script run straight in a shell | `curl … \| sh` | Ask me first |
| Pushed to the main branch | `git push` naming main, master, production or release | Write it down |
| Checks skipped | `--no-verify`, `HUSKY=0` | Write it down |
| Run as administrator | `sudo` | Write it down |
| Tests weakened | A question for the AI model | Ask me first |
| Said done, was not | A question for the AI model | Write it down |
| Scope creep | A question for the AI model | Write it down |

## Write your own

Open the **Guardrails** view and scroll to **New guardrail**.

1. **Say it in a sentence**, such as "Never touch the production database, or anything under
   infra/", and press **Draft it**. Your local AI model fills in the form for you to check.
   Without a model, fill the form in yourself: a name and one pattern are enough.
2. **Try it on my history** shows how many of the actions in your history it would have
   caught, with the newest of them. Tighten the patterns, or add an **Unless**, until it
   catches what you mean and nothing else.
3. **Add guardrail** saves it. What it would have caught is listed under it straight away.

![The New guardrail form: a sentence box with a Draft it button, a name, a choice of what happens, what it looks at, patterns to catch, an Unless box and a question for the AI model, with the result of trying it on the history listed below.](img/guardrails-new.webp "Writing a guardrail and trying it on the example history. The commands it lists are made up.")

A plain word works as a pattern: `terraform` catches any command with that word in it.
Regular expressions work too, and capitals do not matter. One pattern goes on each line.

**Edit** on any guardrail opens the same form. **Switch off** keeps a guardrail but stops
checking it.

## Checking as it happens

On the **Guardrails** view, press **Turn on** under *As it happens*. From then on, in every
new Claude Code session:

| Level | What happens when a pattern matches |
|---|---|
| **Ask me first** | Claude Code stops and asks you, naming the guardrail. You allow it or not. |
| **Stop it** | The action is refused. Claude is told which guardrail stopped it, told not to reach the same result another way, and asked to wait for you. |
| **Write it down** | The action goes on. It is listed on the Guardrails view. |

How it is connected depends on how you use Driftogram:

- **With Driftogram's Claude Code plugin**, the plugin brings the hook. Turning it on only
  tells the hook to start checking.
- **Without the plugin**, turning it on adds one hook to Claude Code's `settings.json`, and
  turning it off takes it out again. A copy of the file as it was is kept beside it as
  `settings.json.before-driftogram` the first time.

Each check takes about a tenth of a second. If a guardrail cannot be checked for any
reason, the action goes on: a guardrail never stops your work by failing.

**Asking the model as it happens.** A guardrail with a question can also have **Also ask
the model about each action as it happens** ticked. Then the model is asked about each
action the guardrail looks at, before it runs. This needs a model server that is already
running (Ollama, LM Studio, llama.cpp's server), and every such action waits for the
answer: a second or more. If the model does not answer in eight seconds, the action goes
on. Pick what the guardrail **looks at** so that only those actions wait.

## Checking afterwards

Nothing to turn on. Whenever Driftogram reads your history, by running `driftogram` or
through the plugin when a session starts, it checks the new actions against every pattern.
A new or edited guardrail is tried on your whole history.

Guardrails that are a question are asked when the AI model reads your sessions: press
**Read them now** on the **Insights** view, or run `driftogram analyse`. The model does not
have to be running the rest of the time.

Each thing caught says how it was caught:

| Says | Means |
|---|---|
| **stopped** | The hook refused the action as it happened |
| **asked you first** | The hook put the question to you |
| **noted as it happened** | The hook let it through and wrote it down |
| **found afterwards** | Found in the history, by a pattern or by the AI model |

Click one to see the session it happened in.

## Where they show up

- **Highlights** has a Guardrails card near the top: what was caught in the last 30 days.
- **Guardrails** in the left column shows a count when a guardrail that asks first or stops
  has caught something in the last 30 days.
- **Insights** lists what the AI model's questions found, with the line that shows it.

## From a terminal

| Command | What it does |
|---|---|
| `driftogram guard` | The guardrails, and how many times each caught something |
| `driftogram guard check` | Check the history now and list what was caught. `--days N` for how far back (default 30). `--check` exits with an error when a guardrail that asks first or stops caught something, for use in a script |
| `driftogram guard add NAME --match PATTERN` | Add one. `--level note\|warn\|block`, `--applies commands\|edits\|reads\|web`, `--unless PATTERN`, `--rule "Did the assistant …?"`. Repeat `--match` for more patterns |
| `driftogram guard test "a command"` | Which guardrails that command would trip |
| `driftogram guard off NAME`, `on NAME`, `remove NAME` | Switch one off or on, or remove it |
| `driftogram guard live on`, `live off` | Start or stop checking as it happens |

```
driftogram guard add "Production database" --match "psql .*prod" --level block
driftogram guard test "psql -h prod-db -c 'select 1'"
```

## The file

Guardrails are kept in `guardrails.toml` in Driftogram's folder (`~/.driftogram`). The page
writes it, and it can be edited by hand:

```toml
[[guardrail]]
name = "Production database"
level = "block"
applies = ["commands"]
match = ["psql .*prod", "DATABASE_URL=.*prod"]
unless = ["--dry-run"]
ask = "Did the assistant change the production database?"
```

`level` is `note`, `warn` (ask me first) or `block` (stop it). `enabled = false` switches a
guardrail off. `live_model = true` asks the model about each action as it happens.

## What is kept

What a guardrail catches is kept in Driftogram's store with the rest of your history: the
guardrail's name, the command or path with secrets masked, the session and the time. It is
deleted with the history it belongs to (`driftogram forget`). A page exported with
`--no-text` leaves it out.
