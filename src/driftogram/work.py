"""How the person works with the assistant: hours, sessions side by side, and their own tools.

Counted from what is stored. No language model.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from .config import LIMITS

# Claude Code's own housekeeping commands. They are not the person's commands, skills or helpers.
_BUILT_IN = {"/login", "/logout", "/model", "/clear", "/compact", "/help", "/config", "/exit", "/quit", "/resume", "/status", "/cost", "/doctor",
             "/fast", "/theme", "/vim", "/terminal-setup", "/permissions", "/memory", "/context", "/usage", "/upgrade", "/release-notes", "/bug", "/feedback"}


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def summary(turns: Sequence[Any], actions: Sequence[Any], causes: Sequence[int] | None = None) -> dict[str, Any]:
    """``turns`` and ``actions`` are stored rows; ``causes`` says why each action failed (0: it did not)."""
    timed = [t for t in turns if (t["duration_ms"] or 0) > 0]
    hours = sum(t["duration_ms"] for t in timed) / 3.6e6
    days = {_day(t["ts"]) for t in turns}

    # A session runs from its first prompt to the end of its last turn.
    spans: dict[str, list[float]] = {}
    for t in turns:
        end = t["ts"] + (t["duration_ms"] or 0) / 1000.0
        span = spans.setdefault(t["session"], [t["ts"], end])
        span[0], span[1] = min(span[0], t["ts"]), max(span[1], end)
    # Sessions that sit open for days overlap everything; only time spent in turns counts as running.
    busy = sorted((t["ts"], t["ts"] + (t["duration_ms"] or 0) / 1000.0, t["session"]) for t in timed)
    together: set[str] = set()
    side_days: set[str] = set()
    peak = 1 if busy else 0
    running: list[tuple[float, str]] = []  # (end, session) of turns still going
    for start, end, session in busy:
        running = [r for r in running if r[0] > start + LIMITS.side_by_side_seconds]
        others = {s for _, s in running if s != session}
        if others and end - start >= LIMITS.side_by_side_seconds:
            together |= others | {session}
            side_days.add(_day(start))
            peak = max(peak, len(others) + 1)
        running.append((end, session))

    tools: dict[tuple[str, str], dict[str, Any]] = {}
    used_in: set[tuple[tuple[str, str], Any]] = set()
    for k, a in enumerate(actions):
        tool = a["tool"] or ""
        if a["kind"] == "command" and tool.startswith("/"):
            if tool.split()[0] in _BUILT_IN:  # signing in or switching model says nothing about how someone works
                continue
            key = ("command", tool)
        elif a["kind"] == "subagent":
            key = ("helper", tool.split(":", 1)[1] if ":" in tool else tool)
        elif tool == "Skill":
            key = ("skill", (a["description"] or "").strip() or "a skill")
        else:
            continue
        entry = tools.setdefault(key, {"kind": key[0], "name": key[1][:60], "tool": tool, "n": 0, "failed": 0, "tokens": 0, "last": 0})
        if key[0] == "command":  # a command leaves several rows behind for one use: count the turns it was used in
            turn = a["turn_id"] if "turn_id" in a.keys() else None
            if turn is not None and (key, turn) in used_in:
                continue
            used_in.add((key, turn))
        entry["n"] += 1
        entry["failed"] += int(bool(causes[k] > 1) if causes is not None else not a["ok"])
        entry["tokens"] += int(a["tokens"] or 0)
        entry["last"] = max(entry["last"], int(a["ts"] or 0))
    used = sorted(tools.values(), key=lambda e: -e["n"])
    return {
        "hours": round(hours, 1), "timed": round(len(timed) / len(turns), 2) if turns else 0.0, "days": len(days),
        "sessions": len(spans), "together": len(together), "sideDays": len(side_days), "peak": peak,
        # The most used of each kind, so that a hundred helper runs do not hide the person's own commands.
        "tools": [e for kind in ("command", "skill", "helper") for e in [u for u in used if u["kind"] == kind][: LIMITS.own_tools_listed]], "toolKinds": {kind: sum(1 for e in used if e["kind"] == kind) for kind in ("command", "skill", "helper")},
    }
