"""Rule-based flags. Counts, distances and token numbers only; no language model.

A flag is produced only when there is enough history for its rule to mean something.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

from .config import LIMITS, Limits

DAY = 86400.0

# Item-level flags, as bits so the page can filter on them cheaply.
ASK_BITS = {"unusual": 1, "expensive": 2, "circles": 4, "rough": 8, "long_session": 16, "repeat": 32}
ACTION_BITS = {"unusual": 1, "failed": 2, "repeated": 4, "heavy": 8}


@dataclass
class Flag:
    type: str
    page: str  # asks | actions
    label: str
    ts: float
    item: int | None = None  # index into the page's items
    topic: int | None = None
    items: list[int] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def _percentile(values: np.ndarray, q: float) -> float:
    return float(np.quantile(values, q)) if len(values) else 0.0


def ask_flags(
    ts: np.ndarray, topic: np.ndarray, dist: np.ndarray, radius: dict[int, float], tokens: np.ndarray,
    session: list[str], kind: list[str], n_failed: np.ndarray, compacted: np.ndarray,
    sim_prev: np.ndarray, topics: dict[int, dict], has_model: bool, now: float,
    limits: Limits = LIMITS, repeat: np.ndarray | None = None,
) -> tuple[np.ndarray, list[Flag], dict[int, list[str]]]:
    """Flags for turns. Returns per-item bits, the list of flags, and flags per topic."""
    n = len(ts)
    bits = np.zeros(n, dtype=int)
    flags: list[Flag] = []
    topic_flags: dict[int, list[str]] = defaultdict(list)
    if n == 0:
        return bits, flags, topic_flags
    span_days = (now - float(ts.min())) / DAY
    normal = np.array([k == "normal" for k in kind])

    # Unusual: fits no topic, or sits far from its topic's centre.
    if has_model:
        for i in range(n):
            if not normal[i]:
                continue
            t = int(topic[i])
            far = t >= 0 and not topics.get(t, {}).get("provisional") and dist[i] > radius.get(t, 9.0) * 1.25
            if t == -1 or far:
                bits[i] |= ASK_BITS["unusual"]
                flags.append(Flag("unusual", "asks", "Unusual turn", float(ts[i]), item=i))

    # Possible new topic: a provisional group found between fits.
    for t, info in topics.items():
        if info.get("provisional"):
            members = np.flatnonzero(topic == t)
            when = float(ts[members].max()) if len(members) else now
            flags.append(Flag("new_topic", "asks", f"Possible new topic: {info['name']}", when, topic=t))
            topic_flags[t].append("new_topic")

    real = [t for t, info in topics.items() if info.get("parent", -1) == -1 and not info.get("provisional")]
    week = limits.now_days * DAY
    for t in real:
        mine = ts[(topic == t)]
        if not len(mine):
            continue
        recent = int((mine >= now - week).sum())
        # Surge: this week is more than twice the weekly average.
        if span_days >= limits.surge_history_days:
            earlier = mine[mine < now - week]
            weeks = max((now - week - float(ts.min())) / week, 1.0)
            average = len(earlier) / weeks
            if recent >= limits.surge_min and recent > limits.surge_ratio * max(average, 0.5):
                flags.append(Flag("surge", "asks", f"Surge: {topics[t]['name']} ({recent} this week)", now, topic=t))
                topic_flags[t].append("surge")
        # Gone quiet: active in several earlier weeks, nothing lately.
        if span_days >= limits.quiet_history_days:
            quiet_from = now - limits.quiet_days * DAY
            active_weeks = len({int((now - x) // week) for x in mine if x < quiet_from})
            if active_weeks >= limits.quiet_active_weeks and not (mine >= quiet_from).any():
                flags.append(Flag("quiet", "asks", f"Gone quiet: {topics[t]['name']}", float(mine.max()), topic=t))
                topic_flags[t].append("quiet")

    # Cost flags need token counts and enough turns.
    have_tokens = tokens > 0
    if have_tokens.sum() >= limits.cost_min_items:
        cut = max(_percentile(tokens[have_tokens], 0.95), float(limits.expensive_floor_tokens))
        for i in (int(v) for v in np.flatnonzero(tokens > cut)):
            bits[i] |= ASK_BITS["expensive"]
            flags.append(Flag("expensive", "asks", f"Expensive turn ({int(tokens[i]):,} tokens)", float(ts[i]), item=int(i)))
        median = float(np.median(tokens[have_tokens]))
        for t in real:
            mine = tokens[(topic == t) & have_tokens]
            if len(mine) >= limits.expensive_topic_min and float(np.median(mine)) >= limits.expensive_topic_ratio * median:
                flags.append(Flag("expensive_topic", "asks", f"Expensive topic: {topics[t]['name']}", now, topic=t))
                topic_flags[t].append("expensive_topic")

    # Going in circles: near-identical prompts in a row in one session. ``sim_prev`` is each
    # turn's similarity to the one before it in its session, computed when it was embedded.
    by_session: dict[str, list[int]] = defaultdict(list)
    for i in np.argsort(ts, kind="stable"):
        if normal[i]:
            by_session[session[i]].append(int(i))
    for idxs in by_session.values():
        run = [idxs[0]] if idxs else []
        for b in idxs[1:]:
            if float(sim_prev[b]) >= limits.circles_similarity:
                run.append(b)
            else:
                _close_run(run, bits, flags, ts, limits)
                run = [b]
        _close_run(run, bits, flags, ts, limits)

    for i in (int(v) for v in np.flatnonzero(n_failed >= limits.rough_turn_failures)):
        bits[i] |= ASK_BITS["rough"]
        flags.append(Flag("rough", "asks", f"Rough turn ({int(n_failed[i])} failed actions)", float(ts[i]), item=int(i)))
    for i in (int(v) for v in np.flatnonzero(compacted > 0)):
        bits[i] |= ASK_BITS["long_session"]
        flags.append(Flag("long_session", "asks", "Long session (compacted)", float(ts[i]), item=int(i)))

    # Asked again and again: the same ask in several sessions (grouped when it was embedded).
    if repeat is not None:
        again: dict[int, list[int]] = defaultdict(list)
        for i in (int(v) for v in np.flatnonzero(repeat > 0)):
            again[int(repeat[i])].append(i)
        found: list[Flag] = []
        for idxs in again.values():
            sessions = len({session[i] for i in idxs})
            if len(idxs) < 2:
                continue  # the rest of the group is outside what is shown
            idxs.sort(key=lambda i: float(ts[i]))
            for i in idxs:
                bits[i] |= ASK_BITS["repeat"]
            found.append(Flag("repeat", "asks", f"Asked again and again ({len(idxs)} times in {sessions} sessions)",
                              float(ts[idxs[-1]]), item=idxs[-1], items=idxs))
        found.sort(key=lambda f: -len(f.items or []))
        flags += found[: limits.repeat_listed]
    return bits, flags, topic_flags


def _close_run(run: list[int], bits: np.ndarray, flags: list[Flag], ts: np.ndarray, limits: Limits) -> None:
    if len(run) >= limits.circles_run:
        for i in run:
            bits[i] |= ASK_BITS["circles"]
        flags.append(Flag("circles", "asks", f"Going in circles ({len(run)} similar prompts)", float(ts[run[-1]]),
                          item=run[-1], items=list(run)))


def action_flags(
    ts: np.ndarray, topic: np.ndarray, ok: np.ndarray, size: np.ndarray, turn: np.ndarray,
    text_key: list[str], tool: list[str], topics: dict[int, dict], has_model: bool, embedded: np.ndarray,
    limits: Limits = LIMITS,
) -> tuple[np.ndarray, list[Flag], dict[int, list[str]], list[str]]:
    """Flags for actions. Returns per-item bits, flags, flags per group, and flagged tools."""
    n = len(ts)
    bits = np.zeros(n, dtype=int)
    flags: list[Flag] = []
    group_flags: dict[int, list[str]] = defaultdict(list)
    tool_flags: list[str] = []
    if n == 0:
        return bits, flags, group_flags, tool_flags
    bits[~ok] |= ACTION_BITS["failed"]

    if has_model:
        for i in (int(v) for v in np.flatnonzero(embedded & (topic == -1))):
            bits[i] |= ACTION_BITS["unusual"]
            flags.append(Flag("unusual_action", "actions", "Unusual action", float(ts[i]), item=int(i)))

    # Repeated action: the same action several times in one turn.
    seen: dict[tuple[int, str], list[int]] = defaultdict(list)
    for i in range(n):
        if turn[i] >= 0 and embedded[i]:
            seen[(int(turn[i]), text_key[i])].append(i)
    for idxs in seen.values():
        if len(idxs) >= limits.repeated_action:
            for i in idxs:
                bits[i] |= ACTION_BITS["repeated"]
            flags.append(Flag("repeated", "actions", f"Repeated action ({len(idxs)} times in one turn)",
                              float(ts[idxs[-1]]), item=idxs[-1], items=idxs))

    if n >= limits.action_min_items:
        cut = max(_percentile(size[size > 0], 0.95), float(limits.heavy_output_floor))
        for i in (int(v) for v in np.flatnonzero(size > cut)):
            bits[i] |= ACTION_BITS["heavy"]
            flags.append(Flag("heavy", "actions", f"Heavy output ({int(size[i]):,} characters)", float(ts[i]), item=int(i)))

        overall = float((~ok).mean())
        if overall > 0:
            for t, info in topics.items():
                if info.get("parent", -1) != -1:
                    continue
                mask = topic == t
                if mask.sum() >= limits.failure_cluster_min and float((~ok[mask]).mean()) >= limits.failure_cluster_ratio * overall:
                    rate = float((~ok[mask]).mean())
                    flags.append(Flag("failure_cluster", "actions", f"Failure cluster: {info['name']} ({rate:.0%} fail)",
                                      float(ts[mask].max()), topic=t))
                    group_flags[t].append("failure_cluster")
            counts = Counter(tool)
            tools = np.array(tool)
            for name, c in counts.items():
                mask = tools == name
                if c >= limits.failure_cluster_min and float((~ok[mask]).mean()) >= limits.failure_cluster_ratio * overall:
                    tool_flags.append(name)
    return bits, flags, group_flags, tool_flags
