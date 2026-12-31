"""Habits: the short things typed again and again, found by counting. No language model.

The repeated-ask rule in ``pipeline`` looks for longer prompts that mean the same thing. What
people repeat most is shorter and plainer than that: "commit and push" at the end of the
work, "yes" when the assistant stops to ask, a command of their own, a prompt that opens
session after session. Those are matched word for word here, after tidying, so nothing is
guessed and nothing needs an embedding.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from . import config
from .config import LIMITS

# A reply that only says "go on": a few words, all of them from this list, at least one of them a yes.
_YES = frozenset("y ya yes yep yeah yup ok okay k sure go do continue proceed lgtm approve approved agreed confirm confirmed correct".split())
_FILLER = frozenset("ahead for it do that this please sounds looks good great perfect ship on keep going carry right then thanks thank you "
                    "and so now all both them fine nice cool".split())
_THANKS = frozenset("thanks thank you a lot so much great nice awesome perfect cool good job work well done love it wow amazing excellent".split())
_CHOICE = re.compile(r"[1-9]|[a-d]")  # picking an option the assistant offered
# Work at the end of the work: version control and pull requests.
_CHORE = re.compile(r"\b(commit|commits|push|pr|prs|pull request|merge|rebase|stash|branch|changelog|release notes)\b")
_LOOSE = re.compile(r"\b[0-9a-f]{7,}\b|\d+")  # ids and numbers differ between otherwise identical openers


def tidy(prompt: str) -> str:
    """A prompt reduced to its words: lower case, no punctuation, single spaces."""
    return " ".join(re.findall(r"[a-z0-9/:_.-]+", (prompt or "").lower())).strip(".-_:")


def is_go_ahead(prompt: str) -> bool:
    words = re.findall(r"[a-z0-9]+", (prompt or "").lower())
    if not words or len(words) > 5:
        return False
    if len(words) == 1 and _CHOICE.fullmatch(words[0]):
        return True
    return any(w in _YES for w in words) and all(w in _YES or w in _FILLER for w in words)


def _kind(words: str) -> str:
    if words.startswith("/"):
        return "command"
    return "chore" if _CHORE.search(words) else "ask"


# A word that is a name, not part of the sentence: a branch, a path, a ticket, a version, a number.
_NAME = re.compile(r"[a-z0-9_.:-]*/[a-z0-9_./:-]+|[a-z0-9_.-]*\d[a-z0-9_.-]*|[a-z0-9]+(?:[-_][a-z0-9]+){2,}")


def template(words: str) -> str:
    """The sentence with its names taken out, so "merge feature/a into main" and "merge feature/b into main" are one habit."""
    parts = words.split()
    return " ".join(w if k == 0 or not _NAME.fullmatch(w) else "#" for k, w in enumerate(parts))


def not_typed(prompt: str) -> bool:
    """A housekeeping command, or a notice Claude Code wrote into the session: not a habit of the person's."""
    start = prompt.lstrip()
    return start.split(None, 1)[0].lower() in config.BUILT_IN_COMMANDS if start.startswith("/") else start.startswith(("<", "[Request", "Caveat:", "[Image", "{\"", "Base directory for this skill", "This session is being continued", "This skill can only be", "This skill should only be"))


def find(prompts: list[str], sessions: list[Any], cost: list[float] | None = None, with_text: bool = True) -> dict[str, Any]:
    """What is typed again and again, as lists of positions in ``prompts``.

    ``often``: prompts of a few words typed many times in several sessions, with their kind
    (``command`` for a slash command, ``chore`` for commit-and-push work, ``ask`` otherwise).
    ``yes``: replies that only said go on. ``openers``: prompts that open session after session.
    """
    cost = cost or [0.0] * len(prompts)
    yes = [i for i, p in enumerate(prompts) if is_go_ahead(p)]
    said_yes = set(yes)

    groups: dict[str, list[int]] = {}
    for i, p in enumerate(prompts):
        if i in said_yes or not p or len(p.split()) > LIMITS.habit_words or not_typed(p):
            continue
        words = tidy(p)
        if words and not all(w in _THANKS for w in re.findall(r"[a-z]+", words)):  # a thank-you is not a habit to automate
            groups.setdefault(template(words), []).append(i)
    often: list[dict[str, Any]] = []
    for words, where in groups.items():
        in_sessions = len({sessions[i] for i in where})
        if len(where) >= LIMITS.habit_min and in_sessions >= LIMITS.habit_sessions:
            said = Counter(" ".join(prompts[i].split()) for i in where)
            shown = said.most_common(1)[0][0]
            if len({tidy(text) for text in said}) > 1:  # one sentence with a changing name in it: show the sentence, and a gap for the name
                shown = " ".join("…" if _NAME.fullmatch(w.lower().strip(".,;:!?\"'`()")) and k else w for k, w in enumerate(shown.split()))
            often.append({"kind": _kind(words), "n": len(where), "sessions": in_sessions, "cost": round(sum(cost[i] for i in where), 4),
                          "items": where, "text": shown[:120] if with_text else ""})
    often.sort(key=lambda g: (-g["n"], g["items"][0]))

    first: dict[Any, int] = {}
    for i, s in enumerate(sessions):
        first.setdefault(s, i)
    opens: dict[str, list[int]] = {}
    for i in first.values():
        raw = prompts[i] or ""
        if len(raw) > LIMITS.opener_max_chars or raw.count("\n") >= LIMITS.opener_max_lines or "[Image" in raw or not_typed(raw):
            continue  # a pasted report, ticket or picture is not something typed again and again: no skill would replace it
        words = _LOOSE.sub("#", tidy(prompts[i]))[:LIMITS.opener_chars]
        if len(words.split()) >= LIMITS.opener_words:  # a one-word opener is a habit, listed above
            opens.setdefault(words, []).append(i)
    listed = {i for g in often for i in g["items"]}  # an opener that is already a habit above is not said twice
    openers: list[dict[str, Any]] = [{"n": len(where), "items": where, "text": " ".join(prompts[where[-1]].split())[:160] if with_text else ""}
               for where in opens.values() if len(where) >= LIMITS.opener_min and 2 * sum(i in listed for i in where) < len(where)]
    openers.sort(key=lambda g: (-g["n"], g["items"][0]))

    return {"often": often[: LIMITS.habit_listed], "oftenTurns": sum(g["n"] for g in often), "oftenCount": len(often),
            "yes": yes, "openers": openers[: LIMITS.habit_listed], "openerSessions": sum(g["n"] for g in openers)}
