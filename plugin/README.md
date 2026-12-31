# Driftogram plugin for Claude Code

Keeps [Driftogram](https://driftogram.com)'s data fresh in the background, so the page is
current whenever you open it, and checks your policies as things happen, unless you turn
the guard off.

```
/plugin marketplace add shobhitverma/driftogram
/plugin install driftogram@driftogram
```

Then, in any terminal:

```
uvx driftogram
```

## What the plugin does

| Piece | What it does |
|---|---|
| `hooks/refresh.sh` (on session start, in the background) | Reads new turns into Driftogram's local store. Prints nothing. Never installs anything, never calls a model, never refits topics, and does nothing until you have run `uvx driftogram` once yourself. |
| `hooks/guard.sh` (before each action) | Checks the action against your policies, so one can ask you first or stop it. The guard is on unless you turn it off (`driftogram audit live off`, or **Turn off** on the page's Audit view); then this does nothing at all. Never installs anything, and lets the action through if a policy cannot be checked. |
| `bin/driftogram` | Runs Driftogram through `uv`, and explains how to install `uv` if it is missing. |
| `hooks/open.sh` (switched off) | Would open the page when you type exactly `driftogram` at the prompt. It is not enabled because it is not confirmed that a blocked prompt costs nothing. The file explains how to enable it. |

Everything stays on your computer. See the main README for what is stored and how to delete it.
