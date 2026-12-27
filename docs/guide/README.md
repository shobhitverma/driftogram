# Using Driftogram

Driftogram reads the Claude Code session history on your computer and opens one interactive
page: a tree of everything you asked for, grouped by topic, with what is unusual or changing
pointed out.

| Read this | When you want to |
|---|---|
| [1. Getting started](01-getting-started.md) | Install it and get to your first page |
| [2. Reading the page](02-reading-the-page.md) | Understand the topic tree, filters, flags and the two pages |
| [3. Commands and settings](03-commands-and-settings.md) | Look up a command, flag or environment variable |
| [4. Privacy and your data](04-privacy-and-data.md) | Know what is stored, what leaves your machine, and how to delete it |
| [5. Troubleshooting](05-troubleshooting.md) | Make sense of a message, or of a page that looks wrong |
| [6. Worked examples](06-worked-examples.md) | Answer a question: what used my tokens, where was that session, what do I keep retyping |
| [7. How it works](07-how-it-works.md) | Know how topics are found, what the numbers mean, and what the words mean |

The pictures in these pages use an example history of a small shop team. No real
prompt appears in them.

> **Status.** Driftogram v0.1 is not released yet. Until it is,
> the `uvx driftogram` command in these pages will not work; run it from a checkout with
> `uv run driftogram` (see [Getting started](01-getting-started.md#run-from-a-checkout)).
> Every other instruction applies as written.

These pages describe what the code does today. If a page and the program disagree, the
program is right and the page needs fixing.
