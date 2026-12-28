"""Automatic prompts: text a program sent in the user's place, kept out of the history.

A tool that wraps Claude Code may open every session with a handoff note, or ask for a summary
when the context fills up. Nobody typed those, so they are not asks: they would form a topic
of their own, look like something asked again and again, and add to the cost of a topic.

Three things find them. The transcript marks some itself (see ``reader``). Claude Code begins
its own messages with known words (``config.AUTO_OPENINGS``). And the user can say how a
program's prompts start (``driftogram ignore``). Nothing is guessed: a prompt that only looks
automatic stays in the history until the user says otherwise. Text is compared as text.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from .config import AUTO_OPENINGS, LIMITS
from .store import Store

CLAUDE_CODE = ("opening", "transcript")  # reasons that need no rule


def normalise(text: str) -> str:
    """Text as it is compared: one space between words, case ignored."""
    return " ".join(text.split()).casefold()


def count(store: Store) -> int:
    return store.count("auto_turn")


def _rules(store: Store) -> tuple[list[tuple[int, str]], list[str]]:
    """The openings in force as (id, opening), and the openings the user said are their own."""
    active, kept = [], []
    for r in store.rows("SELECT id, opening, source FROM auto_rule ORDER BY id"):
        if r["source"] == "kept":
            kept.append(r["opening"])
        else:
            active.append((r["id"], r["opening"]))
    return active, kept


def add_rule(store: Store, opening: str, source: str = "user") -> int:
    """Treat prompts that start with this text as automatic. Returns the rule's number."""
    wanted = normalise(opening)
    if len(wanted) < LIMITS.auto_rule_min_chars:
        raise ValueError(f"Give at least {LIMITS.auto_rule_min_chars} characters of how the prompts start.")
    row = store.db.execute("SELECT id FROM auto_rule WHERE opening=?", (wanted,)).fetchone()
    if row:
        store.db.execute("UPDATE auto_rule SET source=? WHERE id=?", (source, row["id"]))
        store.db.commit()
        return int(row["id"])
    cur = store.db.execute("INSERT INTO auto_rule (opening, source, created_at) VALUES (?,?,?)",
                           (wanted, source, time.time()))
    store.db.commit()
    return int(cur.lastrowid or 0)


def keep(store: Store, rule_id: int) -> int:
    """The user typed these after all: put the rule's prompts back and switch the rule off.

    Returns how many prompts came back, or -1 when there is no such rule.
    """
    if not store.db.execute("SELECT 1 FROM auto_rule WHERE id=?", (rule_id,)).fetchone():
        return -1
    store.db.execute("UPDATE auto_rule SET source='kept' WHERE id=?", (rule_id,))
    return store.restore(f"rule:{rule_id}")


def listing(store: Store) -> list[dict[str, Any]]:
    """What is left out and why: one row for what Claude Code marks, then one per rule."""
    totals = {r["reason"]: (r["n"], r["tokens"] or 0) for r in store.rows(
        "SELECT reason, COUNT(*) AS n, SUM(tokens) AS tokens FROM auto_turn GROUP BY reason")}
    out: list[dict[str, Any]] = []
    marked = [totals.get(reason, (0, 0)) for reason in CLAUDE_CODE]
    if sum(n for n, _ in marked):
        out.append({"id": None, "source": "claude code", "opening": "",
                    "prompts": sum(n for n, _ in marked), "tokens": sum(t for _, t in marked)})
    for r in store.rows("SELECT id, opening, source FROM auto_rule ORDER BY id"):
        n, tokens = totals.get(f"rule:{r['id']}", (0, 0))
        out.append({"id": r["id"], "source": r["source"], "opening": r["opening"], "prompts": n, "tokens": tokens})
    return out


def sweep(store: Store) -> int:
    """Set aside every stored turn that is an automatic prompt. Returns how many were moved."""
    active, _ = _rules(store)
    moves: dict[str, list[str]] = defaultdict(list)  # reason -> turn ids
    for r in store.rows("SELECT id, prompt FROM turn"):
        prompt = r["prompt"] or ""
        if prompt.lstrip().startswith(AUTO_OPENINGS):
            moves["opening"].append(r["id"])
            continue
        text = normalise(prompt)
        rule = next((rule_id for rule_id, opening in active if text.startswith(opening)), None)
        if rule is not None:
            moves[f"rule:{rule}"].append(r["id"])
    return sum(set_aside(store, ids, reason) for reason, ids in moves.items())


def set_aside(store: Store, ids: list[str], reason: str) -> int:
    """Move these turns out of the history, and ask for new topics if any of them had a place."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return 0
    model = store.active_model("asks")
    placed = False
    if model is not None:
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            if store.db.execute(f"SELECT 1 FROM assignment WHERE model_id=? AND item_id IN ({marks}) LIMIT 1",
                                (model["id"], *chunk)).fetchone():
                placed = True
                break
    moved = store.set_aside(ids, reason)
    if moved and placed:
        store.set("refit_asks", "1")  # the topics were found with these turns in them
    return moved
