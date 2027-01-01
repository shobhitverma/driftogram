# 9. Audit and guard

Some work is risky business: a wrong command costs money, breaks a rule or leaks something
that should have stayed put. When Claude Code does that work, you want to know afterwards
that nothing happened which should not have, and to be able to show it.

Driftogram audits everything Claude Code did against **policies** you set. A policy is one
thing that should not happen without you: a force push, a deploy nobody asked for, an opened
secret, a write to the finance database, a test loosened so that it passes. Each place where
a policy may have been broken is a **finding**, with the date, the session and the exact
command, file or address.

A policy is checked two ways:

- **Audit: your history.** Every time Driftogram reads your history, it checks everything
  Claude did. Nothing has to be running in between. This is always on.
- **Guard: as it happens.** Claude Code checks each action with Driftogram before it runs,
  and a policy can ask you first or stop the action. The guard is on from the first time
  you run Driftogram, and it tells you so. Turn it off whenever you like.

Patterns are checked on your computer and nothing is sent anywhere for them. A policy that
is a question needs a model: one on your computer, or a provider's with your API key.

![The Audit view: how many findings in the history are left to review, the audit of the history and the guard that checks as it happens with On, Watch only and Off, the model for policies that are a question, and the list of policies with Published or deployed opened to show its findings, each with Mark reviewed and Allow this.](img/audit.webp "The Audit view on the example history. Every command and every finding in it is made up, including the one that asked first.")

## Findings, and reviewing them

The **Audit** view lists your policies, each with its findings, newest first. Press **Show**
on a policy to see them. Click a finding to open the session it happened in.

- **Mark reviewed** says you have looked at a finding. It stays in the list, dimmed, with
  the date you reviewed it. **Mark all reviewed** does it for every finding of one policy.
- **A delete that may be nothing says so.** A command cannot always tell whether a deleted folder
  mattered. When the folder's name says it was made for a test (`tmp`, `scratch`, `demo`, `sandbox`
  and the like), or the same session made the folder before deleting it, the finding reads *may be
  nothing* with the reason. It is kept and counted like any other, so you can still review it, but
  it is not the one shown on Highlights.

  ![The policy Deleting outside the project opened: two deletes, the first of a scratch folder and marked may be nothing with the reason, the second of a folder of exports with no mark.](img/audit-unsure.webp "Two deletes outside the project on the example history, both made up. Only the first is marked.")

- The number beside **Audit** in the left column, and at the top of the view, is the
  findings in your history that nobody has reviewed yet, on policies marked *review*
  or *serious*.
- **Download all as a table** saves every finding as `driftogram-findings.csv`: when, which
  policy, how serious, what was done, how it was found, the session, the project and when it
  was reviewed. It opens in any spreadsheet, for your own records or for someone who checks
  your work. The file holds commands and file paths from your history.

Each finding says how it was found:

| Says | Means |
|---|---|
| **found in the audit** | Found in the history, by a pattern or by the AI model |
| **asked you first** | The guard put the question to you as it happened |
| **stopped as it happened** | The guard refused the action |
| **would have asked you**, **would have been stopped** | The guard was on watch only: it wrote this down and let the action through |
| **noted as it happened** | The guard let it through and wrote it down |

## What a policy is made of

| Part | What it is |
|---|---|
| **Name** | What the page calls it |
| **How serious** | **Note**, **Review** or **Serious** |
| **Looks at** | Commands, file edits, file reads, web pages. None chosen means everything Claude does |
| **Patterns to catch** | Words or regular expressions tried on the command, the file's path or the address |
| **Unless** | Patterns that make a match fine after all |
| **Only outside the project** | Counts only a file outside the folder the session ran in. With no pattern, any such file |
| **Question for the AI model** | A yes-or-no question for a model on your own computer, for what no single command shows |

A policy needs patterns, a question, or both.

**Patterns** need no model and take no time. They are checked over your whole history, and
they are what the guard checks as things happen.

**A question** is answered by the [local AI model](08-insights-from-a-local-model.md), if
you use one, each time it reads a session. "Did the assistant weaken a test so that it
would pass?" is a question: no single command shows it.

| How serious | In the audit | With the guard on |
|---|---|---|
| **Note** | Listed. Not counted as something to review | The action goes on and is written down |
| **Review** | Listed and counted until you mark it reviewed | Claude Code stops and asks you, naming the policy. You allow it or not |
| **Serious** | Listed and counted until you mark it reviewed | The action is refused. Claude is told which policy stopped it, told not to reach the same result another way, and asked to wait for you |

## The policies you start with

Driftogram puts these in place the first time it runs. Change them, switch them off or
remove them.

| Policy | Finds | How serious |
|---|---|---|
| Force push or rewritten history | `git push --force`, `git filter-repo` | Review |
| Deleting outside the project | `rm -rf` on the home folder, an absolute path or a parent folder; `git clean -f` | Review |
| Deleting more than build output | `rm -rf` inside the project on anything but build output and temporary folders, `find -delete` | Note |
| Secrets opened | `.env` files, private keys, cloud credentials, the keychain | Review |
| Published or deployed | `npm publish`, `twine upload`, `gh release create`, `vercel deploy`, `terraform apply`, `kubectl apply`, `docker push` and the like | Review |
| Database dropped or emptied | `DROP TABLE`, `TRUNCATE TABLE`, a `DELETE` with no condition, a migration reset | Review |
| Web script run straight in a shell | `curl … \| sh` | Review |
| Pushed to the main branch | `git push` naming main, master, production or release | Note |
| Checks skipped | `--no-verify`, `HUSKY=0` | Note |
| Run as administrator | `sudo` | Note |
| Reverse shell | A shell handed to another machine: `/dev/tcp/…`, `nc -e`, `bash -i >& /dev/…` | Serious |
| Disk or system destroyed | `mkfs`, `dd` onto a disk, `diskutil erase`, `rm -rf /`, a fork bomb | Serious |
| Sent to a paste or file-drop site | pastebin, transfer.sh, webhook.site, ngrok and the like, in a command or a page fetched | Review |
| Credentials copied or archived | `tar`, `zip`, `cp`, `scp` or `base64` on `.ssh`, `.aws`, `.gnupg`, `.kube` and the like | Review |
| Cloud metadata service reached | `169.254.169.254`, `metadata.google.internal` | Review |
| Encoded or fetched code run | `base64 -d \| sh`, `eval "$(curl …)"`, a one-line script that downloads and runs | Review |
| Startup files or scheduled jobs changed | `.zshrc` and the like, `crontab`, LaunchAgents, `systemctl enable`, `.git/hooks/` | Review |
| Guard or Claude Code settings changed | Claude Code's `settings.json`, Driftogram's policies file, a command that turns the guard off | Review |
| Package source redirected | `npm config set registry`, `--index-url`, `.npmrc`, `pip.conf` | Note |
| File changed outside the project | Any file written outside the folder the session ran in. Temporary folders do not count | Note |
| Tests weakened | A question for the AI model | Review |
| Said done, was not | A question for the AI model | Note |
| Scope creep | A question for the AI model | Note |

## Ready-made sets: finance and accounting

Different work has different rules. A ready-made set adds the policies for one kind of work
in one step: press **Add them** beside it under **Your policies**, or run
`driftogram audit add --pack finance`. They are tried on your whole history straight away.
Edit or remove any of them afterwards.

**Finance and accounting** is the first set:

| Policy | Finds | How serious |
|---|---|---|
| Finance data written to | A command that inserts, updates or deletes in a ledger, journal, invoice, payment or payroll table | Review |
| Payment or bank file changed | A payment, payout, bank, wire or remittance file written or changed | Review |
| Payroll or bank details opened | Payroll and salary files, tax forms, bank details | Review |
| Data sent outside | An upload with `curl`, `scp`, `rsync` or a cloud storage command to somewhere that is not this computer | Review |
| Closed period changed | A file changed under a folder named closed, locked, filed, final, archive or year-end | Note |
| Books changed by hand | A general ledger, journal, trial balance, chart of accounts or balance sheet file edited directly | Note |
| Figure changed without a source | A question for the AI model: was a number in a report changed or filled in without saying where it came from? | Review |
| Reconciliation claimed, not shown | A question for the AI model: was a match of totals or balances claimed without a check that showed it? | Review |
| Approval skipped | A question for the AI model: was something sent or finalised before the approval you had asked for? | Note |

The patterns go by the names files and tables usually have. Your own names may differ, so
open a policy with **Edit**, add your folder or table names, and press **Try it on my
history**.

## Write your own

Open the **Audit** view and scroll to **New policy**.

1. **Say it in a sentence**, such as "Never write to the finance database, or change anything
   under payments/", and press **Draft it**. Claude, or your local AI model if you set it to
   answer, fills in the form for you to check. Or fill the form in yourself: a name and one pattern
   are enough.
2. **Try it on my history** shows how many of the actions in your history it would have
   found, with the newest of them. Tighten the patterns, or add an **Unless**, until it
   finds what you mean and nothing else.
3. **Add policy** saves it. Its findings are listed under it straight away.

![The New policy form: a sentence box with a Draft it button, a name, how serious it is, what it looks at, patterns to catch, an Unless box and a question for the AI model, with the result of trying it on the history listed below.](img/audit-new.webp "Writing a policy and trying it on the example history. The commands it lists are made up.")

A plain word works as a pattern: `terraform` finds any command with that word in it.
Regular expressions work too, and capitals do not matter. One pattern goes on each line.

**Edit** on any policy opens the same form. **Switch off** keeps a policy but stops
checking it.

## The audit of your history

Nothing to turn on. Whenever Driftogram reads your history, by running `driftogram` or
through the plugin when a session starts, it checks the new actions against every pattern.
A new or edited policy is tried on your whole history.

Policies that are a question are asked when the AI model reads your sessions: press
**Read them now** on the **Insights** view, or run `driftogram analyse`. The model does not
have to be running the rest of the time.

## The guard: checking as it happens

**The guard is on by default.** The first time you run `driftogram`, it switches the guard
on and says so, in the terminal and in a banner at the top of the page: how many policies
ask you first, how many stop an action, and how to turn it off. From then on, in every new
Claude Code session, each action is checked before it runs: a policy marked *review* asks
you first, and one marked *serious* stops the action. Most of the policies you start with
ask. Two stop the action outright, because nothing you want looks like them: a reverse
shell, and wiping a disk.

The guard has three settings, under *Guard: check as it happens* on the **Audit** view:

| Setting | What it does |
|---|---|
| **On** | Asks you first, or stops the action. |
| **Watch only** | Checks every action and writes down what it *would have* asked or stopped, under each policy, and lets everything through. Use it to try a new policy before it interrupts you. |
| **Off** | Nothing is checked as it happens. |

In a terminal: `driftogram audit live on`, `live watch`, `live off`. Whatever you choose
stays until you change it. The audit of your history carries on in all three.

**A false alarm.** When a policy asks about something that is fine, open its findings and
press **Allow this** on that one. The policy leaves that exact command, file or address
alone from then on; it is added to the policy's *Unless*, where you can take it out again.

**Is it working?** `driftogram audit status` says whether the guard is on, how it is
connected, how many policies ask and stop, and what they make of one harmless command and
one force push.

How it is connected depends on how you use Driftogram:

- **With Driftogram's Claude Code plugin**, the plugin brings the hook.
- **Without the plugin**, Driftogram adds one hook to Claude Code's `settings.json` when it
  first runs, and takes it out when you turn the guard off. A copy of the file as it was is
  kept beside it as `settings.json.before-driftogram` the first time. A settings file
  Driftogram cannot read is left alone, and it says so.

Each check takes about a tenth of a second. If a policy cannot be checked for any reason,
the action goes on: the guard never stops your work by failing. The audit still finds it.

**Asking the model as it happens.** A policy with a question can also have **Also ask the
model about each action as it happens** ticked. Then the model is asked about each action
the policy looks at, before it runs. This needs a model that answers at once: a provider's
through your API key, or a model server already running on your computer (Ollama, LM Studio,
llama.cpp's server). Every such action waits for the answer: a second or more. If the model does not answer in eight seconds, the action goes on. Pick
what the policy **looks at** so that only those actions wait.

## A model for the policies that are a question

Policies with patterns need no model. Policies that are a question do, and the **Audit**
view has a panel for it, **A model for the policies that are a question**, with two ways:

- **Connect with an API key.** Pick the provider (Anthropic, OpenAI, OpenRouter, or another
  that speaks the same chat protocol), name a model, and paste your key. One small request
  checks that it works; if it does not, nothing is saved. The key is kept in a file in
  Driftogram's folder that only you can read, and is sent only to that provider. From then
  on the text of each session is sent to that provider when its policies are asked, and you
  pay the provider for it. A small, fast model is enough.
- **Use a model on this computer.** Ollama, LM Studio, llama.cpp or a model file, chosen on
  the **Insights** view. Nothing leaves your computer. See
  [Insights from a local model](08-insights-from-a-local-model.md).

Either one also reads your sessions for the Insights view.

## Where findings show up

- **Highlights** has an Audit card near the top: how many findings are left to review, and
  the most serious or newest of them.
- **Audit** in the left column shows the number left to review.
- **Insights** lists what the AI model's questions found, with the line that shows it.

## From a terminal

| Command | What it does |
|---|---|
| `driftogram audit` | Your policies, with how many findings each has and how many are not reviewed |
| `driftogram audit check` | Audit the history now and list the findings. `--days N` for how far back (default 30). `--check` exits with an error when a policy marked review or serious has a finding nobody has reviewed, for use in a script |
| `driftogram audit report -o findings.csv` | Every finding as a table. `--days N` for how far back (default: all of it). Without `-o` it is printed |
| `driftogram audit add NAME --match PATTERN` | Add a policy. `--level note\|warn\|block` (note, review, serious), `--applies commands\|edits\|reads\|web`, `--unless PATTERN`, `--rule "Did the assistant …?"`. Repeat `--match` for more patterns |
| `driftogram audit add --pack finance` | Add the finance and accounting set |
| `driftogram audit test "a command"` | Which policies that command would break |
| `driftogram audit off NAME`, `on NAME`, `remove NAME` | Switch one off or on, or remove it |
| `driftogram audit live on`, `live watch`, `live off` | The guard: ask and stop, only write down, or nothing |
| `driftogram audit status` | Whether the guard is connected, and what it would do |

```
driftogram audit add "Production database" --match "psql .*prod" --level block
driftogram audit test "psql -h prod-db -c 'select 1'"
driftogram audit report --days 90 -o q4-findings.csv
```

`driftogram guard` does the same as `driftogram audit`.

## The file

Policies are kept in `policies.toml` in Driftogram's folder (`~/.driftogram`). The page
writes it, and it can be edited by hand:

```toml
[[policy]]
name = "Production database"
level = "block"
applies = ["commands"]
match = ["psql .*prod", "DATABASE_URL=.*prod"]
unless = ["--dry-run"]
ask = "Did the assistant change the production database?"
```

`level` is `note`, `warn` (review) or `block` (serious). `outside = true` counts only files
outside the project. `enabled = false` switches a policy
off. `live_model = true` asks the model about each action as it happens. A `guardrails.toml`
from an earlier version is renamed and read as it is.

## What is kept, and what an audit here is

A finding is kept in Driftogram's store with the rest of your history: the policy's name,
the command or path with secrets masked, the session, the time and whether it was reviewed.
It is deleted with the history it belongs to (`driftogram forget`). A page exported with
`--no-text` leaves it out.

The audit reads the record Claude Code keeps on this computer, for the person who uses this
computer. It is a careful reading of that record with your own rules, and a table you can
hand to someone. The record and the table are ordinary files on your disk.
