"""The long-term summary: daily counts that outlive the detail.

Driftogram keeps every turn and action for a while (90 days by default), then drops the text
and the embeddings and keeps only this summary: counts per local day by topic, tool, action
group and project, for a year by default. It never leaves the computer, and it is far smaller
than the detail: a few numbers per day where there were prompts, replies and vectors.

A day is summarised again on every run while its detail still exists, so renamed or refitted
topics show under their current names. Once the detail is dropped, the day's summary is frozen.
"""

from __future__ import annotations

import datetime as dt
import time
from collections import defaultdict

from . import prices
from .config import LIMITS
from .store import Store

TOTAL, TOPIC, TOOL, GROUP, MODEL = "total", "topic", "tool", "group", "model"


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _setting(store: Store, key: str, default: int) -> int | None:
    """Days, or None for forever."""
    value = store.get(key) or str(default)
    if value == "forever":
        return None
    try:
        return int(value)
    except ValueError:
        return default


def detail_days(store: Store) -> int | None:
    return _setting(store, "keep", LIMITS.detail_days)


def history_days(store: Store) -> int | None:
    return _setting(store, "history", LIMITS.history_days)


def _names(store: Store, kind: str) -> tuple[int, dict[int, str]]:
    active = store.active_model(kind)
    if active is None:
        return -1, {}
    rows = store.rows("SELECT topic_id, name FROM topic WHERE model_id=? AND parent_id=-1", (active["id"],))
    return active["id"], {r["topic_id"]: r["name"] or "" for r in rows}


def update(store: Store) -> int:
    """Summarise every day that still has detail. Returns the number of days written."""
    first = store.db.execute(
        "SELECT MIN(ts) FROM (SELECT MIN(ts) AS ts FROM turn UNION ALL SELECT MIN(ts) FROM action)").fetchone()[0]
    if first is None:
        return 0
    counts: dict[tuple[str, str, str, str], list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0.0])  # turns, actions, failed, tokens, cost

    model_id, names = _names(store, "asks")
    turns = store.rows(
        "SELECT t.id, t.ts, t.project, t.session, t.kind, t.tokens, t.model, f.subagent_tokens, a.topic_id"
        " FROM turn t LEFT JOIN turn_facts f ON f.turn_id = t.id"
        " LEFT JOIN assignment a ON a.item_id = t.id AND a.model_id = ? ORDER BY t.ts", (model_id,))
    # A short reply ("yes", "continue") has no place of its own: it counts under the topic of the
    # turn before it in its session, or the first placed turn after it. The page does the same.
    topic: list[int | None] = [r["topic_id"] for r in turns]
    last: dict[str, int | None] = {}
    waiting: dict[str, list[int]] = {}
    for i, r in enumerate(turns):
        s = r["session"]
        if topic[i] is not None and r["kind"] == "normal":
            last[s] = topic[i]
            for j in waiting.pop(s, []):
                topic[j] = topic[i]
        elif topic[i] is None:
            if s in last:
                topic[i] = last[s]
            else:
                waiting.setdefault(s, []).append(i)
    # The estimate in dollars is worked out here, with the prices of the day it is summarised.
    # Days that still have their turns are priced again on every run; older days keep theirs.
    price_table = prices.table()
    used: dict[str, list[tuple[str, list[int]]]] = defaultdict(list)
    for u in store.rows("SELECT turn_id, model, input, output, cache_write, cache_write_1h, cache_read FROM turn_usage"):
        used[u["turn_id"]].append((u["model"] or "", [u["input"] or 0, u["output"] or 0, u["cache_write"] or 0,
                                                       u["cache_write_1h"] or 0, u["cache_read"] or 0]))
    for i, r in enumerate(turns):
        day, project = _day(r["ts"]), r["project"] or ""
        tokens = (r["tokens"] or 0) + (r["subagent_tokens"] or 0)
        cost = prices.cost(used.get(r["id"], ()), price_table)[0]
        placed = topic[i]
        name = names.get(placed, "") if placed is not None else ""
        keys = [(day, project, TOTAL, ""), (day, project, TOPIC, name)]
        if r["model"]:
            keys.append((day, project, MODEL, r["model"]))
        for key in keys:
            counts[key][0] += 1
            counts[key][3] += tokens
            counts[key][4] += cost

    group_model, _ = _names(store, "actions")
    actions = store.rows(
        "SELECT date(x.ts, 'unixepoch', 'localtime') AS day, x.project, COALESCE(x.tool, x.kind, '') AS tool,"
        " COALESCE(g.name, '') AS grp, COUNT(*) AS n, SUM(CASE WHEN x.ok = 0 THEN 1 ELSE 0 END) AS failed"
        " FROM action x LEFT JOIN assignment a ON a.item_id = x.text_hash AND a.model_id = ?"
        " LEFT JOIN topic g ON g.model_id = a.model_id AND g.topic_id = a.topic_id"
        " GROUP BY 1, 2, 3, 4", (group_model,))
    for r in actions:
        project = r["project"] or ""
        for key in ((r["day"], project, TOTAL, ""), (r["day"], project, TOOL, r["tool"]), (r["day"], project, GROUP, r["grp"])):
            counts[key][1] += r["n"]
            counts[key][2] += r["failed"] or 0

    # Actions by model: a subagent's own model, otherwise the model of the turn it belongs to.
    for r in store.rows(
            "SELECT date(x.ts, 'unixepoch', 'localtime') AS day, x.project, COALESCE(x.model, t.model) AS model, COUNT(*) AS n,"
            " SUM(CASE WHEN x.ok = 0 THEN 1 ELSE 0 END) AS failed FROM action x LEFT JOIN turn t ON t.id = x.turn_id"
            " WHERE COALESCE(x.model, t.model) IS NOT NULL GROUP BY 1, 2, 3"):
        key = (r["day"], r["project"] or "", MODEL, r["model"])
        counts[key][1] += r["n"]
        counts[key][2] += r["failed"] or 0

    store.db.execute("DELETE FROM history_day WHERE day >= ?", (_day(first),))
    store.db.executemany(
        "INSERT OR REPLACE INTO history_day (day, project, dim, key, turns, actions, failed, tokens, cost) VALUES (?,?,?,?,?,?,?,?,?)",
        [(*key, *value) for key, value in counts.items()])
    store.db.commit()
    return len({key[0] for key in counts})


def compact(store: Store, now: float | None = None) -> int:
    """Drop detail older than the detail window, and summaries older than the history window.

    Call it after ``update``, so that the days about to lose their detail are summarised first.
    Detail is dropped by whole local days, so a day is either fully detailed or summary only.
    Returns the number of turns whose detail was dropped.
    """
    today = dt.datetime.fromtimestamp(now or time.time()).date()
    keep, history = detail_days(store), history_days(store)
    if keep is None:
        return 0  # detail is kept forever, so there is nothing for the summary to outlive
    cutoff = dt.datetime.combine(today - dt.timedelta(days=keep), dt.time.min).timestamp()
    removed = store.drop_detail_before(cutoff)
    if history is not None:
        oldest = today - dt.timedelta(days=max(history, keep))
        store.db.execute("DELETE FROM history_day WHERE day < ?", (oldest.isoformat(),))
        store.db.commit()
    return removed


def _monday(day: str) -> str:
    d = dt.date.fromisoformat(day)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def _empty() -> dict:
    return {"turns": 0, "actions": 0, "failed": 0, "tokens": 0, "cost": 0.0, "topics": {}, "topicTokens": {}, "topicCost": {},
            "tools": {}, "groups": {}, "models": {}, "modelTokens": {}, "modelCost": {}, "modelActions": {}}


def _add(into: dict, r) -> None:
    if r["dim"] == TOTAL:
        for field in ("turns", "actions", "failed", "tokens", "cost"):
            into[field] += r[field] or 0
    elif r["dim"] == MODEL:
        for field, column in (("models", "turns"), ("modelTokens", "tokens"), ("modelCost", "cost"), ("modelActions", "actions")):
            if r[column]:
                into[field][r["key"]] = into[field].get(r["key"], 0) + r[column]
    else:
        field, amount = {TOPIC: ("topics", r["turns"]), TOOL: ("tools", r["actions"]), GROUP: ("groups", r["actions"])}[r["dim"]]
        into[field][r["key"]] = into[field].get(r["key"], 0) + (amount or 0)
        if r["dim"] == TOPIC:
            into["topicTokens"][r["key"]] = into["topicTokens"].get(r["key"], 0) + (r["tokens"] or 0)
            if r["cost"]:
                into["topicCost"][r["key"]] = into["topicCost"].get(r["key"], 0) + r["cost"]


def weekly(store: Store, project: str | None = None, labels: dict[str, str] | None = None) -> dict | None:
    """The summary by week, for the page. None when there is no summary.

    Each week carries its totals and the same counts per project, so the page can apply its
    project filter. ``labels`` maps a project path to the name the page shows for it; a project
    whose detail is all gone is shown by its folder name.
    """
    where, args = "", []
    if project:
        where, args = " WHERE (project = ? OR project LIKE ?)", [project, project.rstrip("/") + "/%"]
    rows = store.rows(
        f"SELECT day, project, dim, key, turns, actions, failed, tokens, cost FROM history_day{where} ORDER BY day", tuple(args))
    if not rows:
        return None
    labels = labels or {}
    weeks: dict[str, dict] = {}
    for r in rows:
        w = weeks.setdefault(_monday(r["day"]), {**_empty(), "projects": {}})
        _add(w, r)
        path = r["project"] or ""
        name = labels.get(path) or path.rstrip("/").rsplit("/", 1)[-1] or "unknown"
        _add(w["projects"].setdefault(name, _empty()), r)
    first_detail = store.db.execute("SELECT MIN(ts) FROM turn").fetchone()[0]
    return {
        "first": rows[0]["day"], "last": rows[-1]["day"],
        "detailFrom": _day(first_detail) if first_detail else None,
        "keepDays": detail_days(store), "historyDays": history_days(store),
        "weeks": [{"start": start, **w} for start, w in sorted(weeks.items())],
    }
