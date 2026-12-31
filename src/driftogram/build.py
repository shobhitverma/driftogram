"""Assemble everything the page needs into one JSON-ready structure."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from collections import Counter
from typing import Any

import numpy as np

from . import __version__, causes, habits, history, recap, skill, work
from . import flags as flagrules
from . import notes as model_notes
from . import prices as pricing
from .config import LIMITS
from .pipeline import EMBEDDED_ACTION_KINDS
from .store import Store

_FIRST_WORD = re.compile(r"^\s*(?:sudo\s+|cd\s+\S+\s*(?:&&|;)\s*)*([A-Za-z0-9_.\-/]+)")
_ENV_PREFIX = re.compile(r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+")
_FILE_TOOLS = ("Read", "Edit", "Write", "NotebookEdit", "MultiEdit")


def repository(path: str) -> str:
    """The folder a worktree or a workspace copy belongs to; any other folder is itself.

    People who run several sessions at once give each its own copy of the repository. Three
    layouts cover nearly all of them: ``repo/.worktrees/name`` (and ``repo/.claude/worktrees/name``),
    ``worktrees/repo/name`` and ``workspaces/repo/name``. Listed one by one, they bury the
    project they all are.
    """
    parts = (path or "").rstrip("/").split("/")
    for k, part in enumerate(parts):
        if part == ".worktrees" and k > 0:
            return "/".join(parts[:k])
        if part == "worktrees" and k > 1 and parts[k - 1] == ".claude":
            return "/".join(parts[: k - 1])
        if part in ("worktrees", "workspaces") and k == len(parts) - 3:
            return "/".join(parts[: k + 2])
    return path or ""


def project_labels(paths: list[str]) -> list[str]:
    """Folder names, with the parent added when two projects share a name."""
    names = [os.path.basename(p.rstrip("/")) or p for p in paths]
    counts = Counter(names)
    out = []
    for path, name in zip(paths, names):
        if counts[name] > 1:
            parent = os.path.basename(os.path.dirname(path.rstrip("/")))
            name = f"{parent}/{name}" if parent else name
        out.append(name)
    return out


class _RepositoryNames(dict):
    """Names by repository, asked for by folder: a worktree's days are counted under its repository."""

    def get(self, key, default=None):  # type: ignore[override]
        return super().get(repository(key), default)

    def __getitem__(self, key):  # type: ignore[override]
        return super().__getitem__(repository(key))

    def __contains__(self, key) -> bool:  # type: ignore[override]
        return super().__contains__(repository(key))


def command_word(command: str) -> str:
    command = _ENV_PREFIX.sub("", command or "")
    m = _FIRST_WORD.match(command)
    return os.path.basename(m.group(1)) if m else ""


# Flags about a whole topic come first in the list, single unusual items last.
_FLAG_ORDER = {"costly_sessions": -1, "repeat": 1, "new_topic": 0, "surge": 0, "failure_cluster": 0, "quiet": 1, "expensive_topic": 1, "circles": 2,
               "rough": 2, "repeated": 3, "heavy": 3, "expensive": 3, "long_session": 4, "unusual": 5, "unusual_action": 5}


def _ordered(found: list) -> list[dict]:
    return [f.as_dict() for f in sorted(flagrules.grouped(found), key=lambda f: (_FLAG_ORDER.get(f.type, 9), -f.ts))]


def _topics(store: Store, model_id: int | None) -> dict[int, dict]:
    if model_id is None:
        return {}
    out = {}
    for r in store.rows("SELECT * FROM topic WHERE model_id=? ORDER BY topic_id", (model_id,)):
        out[r["topic_id"]] = {
            "id": r["topic_id"], "parent": r["parent_id"], "name": r["name"], "source": r["name_source"],
            "keywords": json.loads(r["keywords"] or "[]"), "colour": r["colour"], "size": r["size"],
            "provisional": bool(r["provisional"]), "radius": r["radius"] or 0.0, "hidden": bool(r["hidden"]),
            "flags": [],
        }
    return out


# A title that is a path, a branch or an id is no title: the first prompt says more.
_NOT_A_TITLE = re.compile(r"^\S*[/\\]\S*$|^[\w.-]*[-_][0-9a-f]{6,}$|^[0-9a-f-]{16,}$")


def session_names(store: Store, use_prompts: bool = True) -> list[dict[str, Any]]:
    """Every session, most recent first, with a name.

    The name is the title Claude Code generated (or the user set), else the session's first
    prompt, else the start of its id. Sessions that would share a name get part of their id.
    With ``use_prompts`` off, no name is ever taken from prompt text or from a title, which
    is itself a summary of the prompts; that is what an export without text needs.
    """
    spans = {r["session"]: [r["first"], r["last"], r["n"]] for r in store.rows(
        "SELECT session, MIN(ts) AS first, MAX(ts) AS last, COUNT(*) AS n FROM turn GROUP BY session")}
    for r in store.rows("SELECT session, MIN(ts) AS first, MAX(ts) AS last FROM action GROUP BY session"):
        if r["session"] and r["session"] not in spans:
            spans[r["session"]] = [r["first"], r["last"], 0]
    titles: dict[str, str] = {}
    first_prompt: dict[str, str] = {}
    if use_prompts:
        titles = {r["id"]: r["title"] for r in store.rows("SELECT id, title FROM session") if r["title"]}
        first_prompt = {r["session"]: r["prompt"] for r in store.rows(  # a short one (a greeting) only when there is nothing longer
            "SELECT session, prompt, MIN(ts) FROM turn WHERE prompt != '' GROUP BY session")}
        first_prompt.update({r["session"]: r["prompt"] for r in store.rows(
            "SELECT session, prompt, MIN(ts) FROM turn WHERE kind='normal' AND prompt != '' GROUP BY session")})
    out = []
    for sid, (first, last, turns) in spans.items():
        if sid in titles and not (_NOT_A_TITLE.search(titles[sid]) and first_prompt.get(sid)):
            name, source = titles[sid], "title"
        elif first_prompt.get(sid):
            prompt = " ".join(first_prompt[sid].split())
            name, source = (prompt[:57] + "…" if len(prompt) > 58 else prompt), "first prompt"
        else:
            when = dt.datetime.fromtimestamp(first).strftime("%b %-d, %H:%M") if first else sid[:8]
            name, source = f"Session of {when}", "id"
        out.append({"id": sid, "name": name, "source": source, "first": int(first or 0), "last": int(last or 0),
                    "turns": int(turns)})
    out.sort(key=lambda s: (-s["last"], s["id"]))
    seen: dict[str, int] = {}
    for s in out:
        seen[s["name"]] = seen.get(s["name"], 0) + 1
    # Sessions that share a name are told apart by when they began; by part of the id only if that is the same too.
    again: dict[str, int] = {}
    for s in out:
        if seen[s["name"]] > 1:
            when = dt.datetime.fromtimestamp(s["first"]).strftime("%b %-d, %H:%M") if s["first"] else s["id"][:8]
            s["name"] = f"{s['name']} · {when}"
            again[s["name"]] = again.get(s["name"], 0) + 1
    for s in out:
        if again.get(s["name"], 0) > 1:
            s["name"] = f"{s['name']} · {s['id'][:8]}"
    return out


def resolve_sessions(store: Store, query: str) -> list[str]:
    """Session ids matching a full id, the start of an id, or part of a name (case ignored)."""
    wanted = query.strip().lower()
    if not wanted:
        return []
    sessions = session_names(store)
    exact = [s["id"] for s in sessions if s["id"].lower() == wanted]
    if exact:
        return exact
    by_id = [s["id"] for s in sessions if len(wanted) >= 4 and s["id"].lower().startswith(wanted)]
    return by_id or [s["id"] for s in sessions if wanted in s["name"].lower()]


def _index(values: list[str]) -> tuple[list[str], list[int]]:
    """Dictionary-encode a column: the distinct values, most frequent first, and an index per row."""
    order = [v for v, _ in Counter(values).most_common()]
    lookup = {v: i for i, v in enumerate(order)}
    return order, [lookup[v] for v in values]


def build(store: Store, project: str | None = None, text: str = "auto", now: float | None = None,
          sessions: list[str] | None = None) -> dict[str, Any]:
    only_sessions = list(sessions or [])
    """Build the page data.

    ``text`` is ``inline`` (all text in the page), ``lazy`` (fetched on hover from the local
    command), ``none`` (left out), or ``auto`` (inline up to the limit, lazy beyond it).
    """
    now = time.time() if now is None else now
    clauses: list[str] = []
    args: tuple = ()
    if project:
        clauses.append("(t.project=? OR t.project LIKE ?)")
        args += (project, project.rstrip("/") + "/%")
    if only_sessions:
        clauses.append("t.session IN (" + ",".join("?" * len(only_sessions)) + ")")
        args += tuple(only_sessions)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    all_sessions = session_names(store, use_prompts=(text != "none"))
    session_index = {s["id"]: i for i, s in enumerate(all_sessions)}

    # ------------------------------------------------------------------ asks
    asks_model = store.active_model("asks")
    amid = asks_model["id"] if asks_model else None
    rows = store.rows(
        "SELECT t.*, f.tools, f.n_actions, f.n_failed, f.files_touched, f.n_subagents, f.subagent_tokens,"
        " f.compacted, a.topic_id, a.sub_id, a.x, a.y, a.dist FROM turn t"
        " LEFT JOIN turn_facts f ON f.turn_id=t.id"
        f" LEFT JOIN assignment a ON a.item_id=t.id AND a.model_id=?{where} ORDER BY t.ts, t.id",
        (amid if amid is not None else -1, *args))
    n = len(rows)
    topics = _topics(store, amid)
    has_topics = any(t["parent"] == -1 and not t["provisional"] for t in topics.values())
    topic = np.array([r["topic_id"] if r["topic_id"] is not None else -1 for r in rows], dtype=int)
    sub = np.array([r["sub_id"] if r["sub_id"] is not None else -1 for r in rows], dtype=int)
    x = np.array([r["x"] if r["x"] is not None else np.nan for r in rows], dtype=float)
    y = np.array([r["y"] if r["y"] is not None else np.nan for r in rows], dtype=float)
    dist = np.array([r["dist"] or 0.0 for r in rows], dtype=float)
    kinds = [r["kind"] for r in rows]
    sessions = [r["session"] for r in rows]

    # A short reply ("yes", "continue") inherits the topic and place of the turn before it.
    last: dict[str, int] = {}
    pending: dict[str, list[int]] = {}
    for i in range(n):
        s = sessions[i]
        if kinds[i] == "normal" and not np.isnan(x[i]):
            last[s] = i
            for j in pending.pop(s, []):
                topic[j], sub[j], x[j], y[j] = topic[i], sub[i], x[i] + 0.012, y[i] - 0.012
        elif s in last:
            j = last[s]
            offset = 0.012 * (1 + (i - j) % 4)
            topic[i], sub[i], x[i], y[i] = topic[j], sub[j], x[j] + offset, y[j] + offset
        else:
            pending.setdefault(s, []).append(i)
    placed = ~np.isnan(x)
    x, y = np.nan_to_num(x), np.nan_to_num(y)

    ts = np.array([r["ts"] for r in rows], dtype=float)
    tokens = np.array([(r["tokens"] or 0) + (r["subagent_tokens"] or 0) for r in rows], dtype=float)
    # An estimate in dollars at list prices: what each turn and its subagents used, by model
    # and kind of token, times the price table. A model without a price adds nothing and is named.
    price_table = pricing.table()
    used: dict[str, list[tuple[str, list[int]]]] = {}
    for u in store.rows("SELECT turn_id, model, input, output, cache_write, cache_write_1h, cache_read FROM turn_usage"):
        used.setdefault(u["turn_id"], []).append((u["model"] or "", [u["input"] or 0, u["output"] or 0, u["cache_write"] or 0,
                                                                      u["cache_write_1h"] or 0, u["cache_read"] or 0]))
    cost = np.zeros(n, dtype=float)
    unpriced: set[str] = set()
    unpriced_turns = 0
    for i, r in enumerate(rows):
        cost[i], missing = pricing.cost(used.get(r["id"], ()), price_table)
        unpriced |= missing
        unpriced_turns += bool(missing)
    # An action the person declined (a plan sent back, a tool refused, Escape) is recorded as an
    # error, but it is their decision, not a failure. It is counted on its own.
    said_no: Counter[str] = Counter()
    for failed in store.rows("SELECT turn_id, tool, error_excerpt FROM action WHERE ok=0 AND turn_id IS NOT NULL"):
        if causes.cause(failed["tool"] or "", failed["error_excerpt"] or "") == "declined":
            said_no[failed["turn_id"]] += 1
    n_declined = np.array([said_no.get(r["id"], 0) for r in rows], dtype=int)
    n_failed = np.maximum(0, np.array([r["n_failed"] or 0 for r in rows], dtype=int) - n_declined)
    compacted = np.array([r["compacted"] or 0 for r in rows], dtype=int)
    radius = {t: info["radius"] for t, info in topics.items()}

    sim_prev = np.array([r["sim_prev"] or 0.0 for r in rows], dtype=float)

    ask_bits, ask_flags, topic_flags = flagrules.ask_flags(
        ts, topic, dist, radius, tokens, sessions, kinds, n_failed, compacted, sim_prev, topics, has_topics, now,
        repeat=np.array([r["repeat_id"] or 0 for r in rows], dtype=int))
    # Asked again and again: one row for one sentence, whatever branch or ticket is named in it, and the row says which ask.
    merged: dict[str, Any] = {}
    kept_flags = []
    for flag in ask_flags:
        if flag.type != "repeat" or flag.item is None:
            kept_flags.append(flag)
            continue
        said = " ".join(str(rows[flag.item]["prompt"] or "").split())
        if habits.not_typed(said):
            continue  # a notice a program wrote into the session is not something the person keeps asking
        key = habits.template(habits.tidy(said))[:160]
        if key in merged:
            first = merged[key]
            first.items = sorted(set(first.items or []) | set(flag.items or []))
            first.ts, first.item = (flag.ts, flag.item) if flag.ts > first.ts else (first.ts, first.item)
            continue
        merged[key] = flag
        kept_flags.append(flag)
    for flag in merged.values():
        said = " ".join(str(rows[flag.item]["prompt"] or "").split())
        times, in_sessions = len(flag.items or []), len({sessions[i] for i in flag.items or []})
        flag.label = (f"Asked again and again: “{said[:60]}{'…' if len(said) > 60 else ''}” " if said else "Asked again and again ") + f"({times} times in {in_sessions} sessions)"
    ask_flags = kept_flags
    for t, names in topic_flags.items():
        if t in topics:
            topics[t]["flags"] = names

    # A worktree counts as its repository. The folder itself is kept for the resume command.
    projects, project_idx = _index([repository(r["project"]) for r in rows])
    paths, path_idx = _index([r["project"] or "" for r in rows])
    tool_names, _ = _index([t for r in rows for t in json.loads(r["tools"] or "[]")])
    model_names, model_idx = _index([r["model"] or "" for r in rows])
    tool_lookup = {t: i for i, t in enumerate(tool_names)}
    mode = text
    if mode == "auto":
        mode = "inline" if n <= LIMITS.inline_text_max else "lazy"
    limit = LIMITS.display_chars
    turn_index = {r["id"]: i for i, r in enumerate(rows)}

    asks: dict[str, Any] = {
        "n": n,
        "id": [r["id"] for r in rows],
        "x": [round(float(v), 4) for v in x], "y": [round(float(v), 4) for v in y],
        "placed": [int(v) for v in placed],
        "topic": topic.tolist(), "sub": sub.tolist(),
        "ts": [int(v) for v in ts], "project": project_idx, "path": path_idx,
        "session": [session_index.get(r["session"], -1) for r in rows],
        "tokens": [int(v) for v in tokens], "flags": ask_bits.tolist(),
        "cost": [round(float(v), 4) if v else 0 for v in cost],
        "short": [int(k == "short") for k in kinds],
        "nActions": [r["n_actions"] or 0 for r in rows], "nFailed": n_failed.tolist(), "nDeclined": n_declined.tolist(),
        "nFiles": [r["files_touched"] or 0 for r in rows], "nSub": [r["n_subagents"] or 0 for r in rows],
        "tools": [[tool_lookup[t] for t in json.loads(r["tools"] or "[]")] for r in rows],
        "toolNames": tool_names,
        "model": model_idx, "modelNames": model_names,  # "" where the transcript recorded none
        "topics": sorted(topics.values(), key=lambda t: (t["parent"] != -1, -t["size"])),
        "hasTopics": has_topics,
        "flagList": _ordered(ask_flags),
        "bits": flagrules.ASK_BITS,
    }
    # What each session cost and what it was about, for the Sessions view and for --json.
    spent: dict[str, int] = {}
    paid: dict[str, float] = {}
    about: dict[str, Counter[int]] = {}
    for i, r in enumerate(rows):
        spent[r["session"]] = spent.get(r["session"], 0) + int(tokens[i])
        paid[r["session"]] = paid.get(r["session"], 0.0) + float(cost[i])
        if topic[i] >= 0:
            about.setdefault(r["session"], Counter())[int(topic[i])] += 1
    for entry in all_sessions:
        entry["tokens"] = spent.get(entry["id"], 0)
        entry["cost"] = round(paid.get(entry["id"], 0.0), 4)
        entry["topics"] = [topics[t]["name"] for t, _ in about.get(entry["id"], Counter()).most_common(3) if t in topics]
    if mode == "inline":
        asks["text"] = [r["prompt"][:limit] for r in rows]
        asks["reply"] = [(r["reply_excerpt"] or "")[:200] for r in rows]

    # ------------------------------------------------------------------ actions
    act_model = store.active_model("actions")
    cmid = act_model["id"] if act_model else None
    awhere = where.replace("t.project", "c.project").replace("t.session", "c.session")
    arows = store.rows(
        "SELECT c.*, a.topic_id, a.sub_id, a.x, a.y FROM action c"
        f" LEFT JOIN assignment a ON a.item_id=c.text_hash AND a.model_id=?{awhere} ORDER BY c.ts, c.id",
        (cmid if cmid is not None else -1, *args))
    groups = _topics(store, cmid)
    has_groups = any(t["parent"] == -1 and not t["provisional"] for t in groups.values())
    m = len(arows)
    embedded = np.array([r["kind"] in EMBEDDED_ACTION_KINDS for r in arows], dtype=bool)
    a_topic = np.array([r["topic_id"] if r["topic_id"] is not None else -1 for r in arows], dtype=int)
    a_sub = np.array([r["sub_id"] if r["sub_id"] is not None else -1 for r in arows], dtype=int)
    a_placed = np.array([r["x"] is not None for r in arows], dtype=bool)
    # The same action recurs many times; spread repeats slightly so they do not sit on one pixel.
    rng = np.random.default_rng(7)
    jitter = (rng.random((m, 2)) - 0.5) * 0.02
    ax = np.array([r["x"] or 0.0 for r in arows]) + jitter[:, 0] if m else np.zeros(0)
    ay = np.array([r["y"] or 0.0 for r in arows]) + jitter[:, 1] if m else np.zeros(0)
    a_ts = np.array([r["ts"] or 0.0 for r in arows], dtype=float)
    a_cause = np.array([0 if r["ok"] else causes.INDEX[causes.cause(r["tool"] or "", r["error_excerpt"] or "")] for r in arows], dtype=int)
    a_ok = a_cause == 0
    a_ok |= a_cause == causes.DECLINED  # what the person declined did not fail
    a_size = np.array([r["output_size"] or 0 for r in arows], dtype=float)
    a_turn = np.array([turn_index.get(r["turn_id"], -1) for r in arows], dtype=int)
    tools, tool_idx = _index([r["tool"] for r in arows])
    a_bits, a_flags, group_flags, tool_flags = flagrules.action_flags(
        a_ts, a_topic, a_ok, a_size, a_turn, [r["text_hash"] for r in arows], [r["tool"] for r in arows],
        groups, has_groups, embedded & a_placed)
    for t, names in group_flags.items():
        if t in groups:
            groups[t]["flags"] = names
    commands, command_idx = _index([command_word(r["target"]) if r["tool"] in ("Bash", "!") else "" for r in arows])
    exts, ext_idx = _index([
        (os.path.splitext(r["target"])[1].lower() or "(none)") if r["tool"] in _FILE_TOOLS else "" for r in arows])
    files, file_idx = _index([r["target"] if r["tool"] in _FILE_TOOLS else "" for r in arows])
    a_projects, a_project_idx = _index([repository(r["project"] or "") for r in arows])
    a_model_names, a_model_idx = _index([
        r["model"] or (rows[a_turn[k]]["model"] if a_turn[k] >= 0 else "") or "" for k, r in enumerate(arows)])

    actions: dict[str, Any] = {
        "n": m,
        "id": [r["id"] for r in arows],
        "x": [round(float(v), 4) for v in ax], "y": [round(float(v), 4) for v in ay],
        "placed": [int(v) for v in (a_placed & embedded)],
        "topic": a_topic.tolist(), "sub": a_sub.tolist(),
        "ts": [int(v) for v in a_ts], "project": a_project_idx,
        "session": [session_index.get(r["session"], -1) for r in arows],
        "tool": tool_idx, "toolNames": tools, "toolFlags": tool_flags,
        "kind": [r["kind"] for r in arows],
        "ok": [int(v) for v in a_ok], "size": [int(v) for v in a_size],
        "cause": a_cause.tolist(), "causeNames": [label for _, label in causes.CAUSES],
        "tokens": [r["tokens"] or 0 for r in arows],
        "model": a_model_idx, "modelNames": a_model_names,  # a subagent's own model, else its turn's
        "turn": a_turn.tolist(), "flags": a_bits.tolist(),
        "cmd": command_idx, "cmdNames": commands, "ext": ext_idx, "extNames": exts,
        "file": file_idx, "fileNames": [os.path.basename(f) if f else "" for f in files],
        "topics": sorted(groups.values(), key=lambda t: (t["parent"] != -1, -t["size"])),
        "hasTopics": has_groups,
        "flagList": _ordered(a_flags),
        "bits": flagrules.ACTION_BITS,
    }
    if mode == "inline":
        actions["text"] = [_action_line(r)[:limit] for r in arows]
        actions["error"] = [r["error_excerpt"] or "" for r in arows]

    views = [dict(r) for r in store.rows("SELECT id, page, name, filters, keywords, name_source FROM saved_view ORDER BY id")]
    for v in views:
        v["filters"] = json.loads(v["filters"] or "{}")
        v["keywords"] = json.loads(v["keywords"] or "[]")
    span_days = (now - float(ts.min())) / 86400.0 if n else 0.0
    data: dict[str, Any] = {
        "meta": {
            "version": __version__, "generated": int(now), "now": int(now), "textMode": mode,
            "theme": store.get("theme", "auto") or "auto",
            "pays": "flat" if store.get("pays", "") == "flat" else "usage",  # a flat fee: cost is worth, not a bill
            "naming": store.get("names", "ask") or "ask", "nameModel": store.get("name_model", "") or "",
            "minTurns": LIMITS.min_turns_for_topics, "spanDays": round(span_days, 1),
            "compare": span_days >= LIMITS.now_days + 1, "nowDays": LIMITS.now_days,
            "maxColours": LIMITS.max_colours, "project": project or "",
            "projects": project_labels(projects), "actionProjects": project_labels(a_projects),
            # Full paths are for the "resume" command. They are left out with the text.
            "projectPaths": paths if mode != "none" else [],
            "sessions": all_sessions, "sessionFilter": len(only_sessions),
            "prices": {"fetched": str(price_table.get("fetched") or ""), "ageDays": pricing.age_days(price_table, now),
                       "unpriced": sorted(unpriced), "unpricedTurns": int(unpriced_turns)},
            "skillPrompt": skill.TEMPLATE, "skillAsks": skill.MAX_ASKS, "skillChars": skill.ASK_CHARS,
            "tzOffsetMinutes": int(-time.timezone // 60) if not time.localtime(now).tm_isdst else int(-time.altzone // 60),
        },
        "asks": asks, "actions": actions, "views": views,
        # What a local AI model made of each session. It holds words from your prompts, so it
        # goes with the text; and it is about whole sessions, so not with a session filter.
        "insights": model_notes.page_data(store, now=now) if mode != "none" and not only_sessions and not project else {"read": 0},
        # The long-term summary cannot be cut by session: it holds counts per day, not turns.
        "history": None if only_sessions else history.weekly(store, project, _RepositoryNames(
            {**dict(zip(a_projects, project_labels(a_projects))), **dict(zip(projects, project_labels(projects)))})),
    }
    # What is typed again and again, found by counting. It holds prompt text, so it goes with the text.
    data["habits"] = habits.find([r["prompt"] or "" for r in rows], sessions, [float(v) for v in cost], with_text=mode != "none")
    data["work"] = work.summary(rows, arows, a_cause.tolist())
    # The single prompts that cost the most, with their words: where the money went, by prompt.
    dearest = sorted(range(len(rows)), key=lambda i: -float(cost[i]))[:5]
    data["costly"] = [{"i": i, "text": " ".join((rows[i]["prompt"] or "").split())[:160]} for i in dearest if cost[i] > 0] if mode != "none" else []
    # What the guardrails caught. It holds commands and paths, so it goes with the text, and it
    # is about the whole history, so not with a project or session filter.
    data["guard"] = _guard_state(store, now) if mode != "none" and not only_sessions and not project else None
    # A ready-made recap of the last week, for the page's "Copy recap" button.
    data["recap"] = recap.markdown(data, [r["prompt"] for r in rows]) if mode != "none" else ""
    return data


def _guard_state(store: Store, now: float) -> dict[str, Any] | None:
    import sqlite3

    from . import guard

    try:
        guard.scan(store.db)
        return guard.state(store.db, now=now)
    except sqlite3.Error:
        return None  # the store is busy or read-only: the page still opens


def _action_line(row) -> str:
    parts = [row["description"] or "", row["target"] or ""]
    return " — ".join(p for p in parts if p) or row["tool"]


def texts_for(store: Store, page: str, ids: list[str]) -> dict[str, dict[str, str]]:
    """Text for specific items, for hover when the page was built without inline text."""
    out: dict[str, dict[str, str]] = {}
    table = "turn" if page == "asks" else "action"
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        for r in store.rows(f"SELECT * FROM {table} WHERE id IN ({marks})", tuple(chunk)):
            if page == "asks":
                out[r["id"]] = {"text": r["prompt"][: LIMITS.display_chars], "reply": (r["reply_excerpt"] or "")[:200]}
            else:
                out[r["id"]] = {"text": _action_line(r)[: LIMITS.display_chars], "error": r["error_excerpt"] or ""}
    return out
