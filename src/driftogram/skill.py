"""A prompt that hands Claude Code the user's own past asks, so it can write a skill for them.

Driftogram finds what is asked again and again; it has no language model of its own to turn
that into a skill. Claude Code does. This builds the request: the asks themselves, and what
to make of them. The page fills in the same wording, so there is one text to keep right.
"""

from __future__ import annotations

import re

MAX_ASKS = 12
ASK_CHARS = 400

TEMPLATE = """Below are {count} things I have asked Claude Code for more than once.{found} Make it so I do not have to type this again.

1. Work out what these asks have in common: the task, what changes from one time to the next, and the result I expect.
2. Write a Claude Code skill for it at .claude/skills/<short-name>/SKILL.md in this project. Give it a name, a description that says when to use it, and plain steps.
3. Keep it short, and put in only what my asks show. Ask me about anything they leave open.
4. If a slash command or a line in CLAUDE.md would do the job better than a skill, say so and make that instead.

My past asks:
{examples}
"""


def tidy(asks: list[str]) -> list[str]:
    """The asks as they are listed: one line each, said once, clipped, at most twelve."""
    out: list[str] = []
    seen: set[str] = set()
    for ask in asks:
        line = " ".join((ask or "").split())
        if not line or line.casefold() in seen:
            continue
        seen.add(line.casefold())
        out.append(line[:ASK_CHARS] + ("…" if len(line) > ASK_CHARS else ""))
        if len(out) >= MAX_ASKS:
            break
    return out


def found_by(about: str) -> str:
    about = " ".join(about.split())
    return f' I found them by searching my history for: "{about}".' if about else ""


def prompt(asks: list[str], about: str = "") -> str:
    """The request to paste into Claude Code."""
    lines = tidy(asks)
    examples = "\n".join(f"{k}. {line}" for k, line in enumerate(lines, 1))
    fill = {"count": str(len(lines)), "found": found_by(about), "examples": examples}
    # One pass, so an ask that itself holds "{examples}" is put in as it is.
    return re.sub(r"\{(count|found|examples)\}", lambda m: fill[m.group(1)], TEMPLATE)
