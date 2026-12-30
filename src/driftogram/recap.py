"""A recap of recent work as Markdown: counts and names only, no language model.

It answers "what did I work on, where did the tokens go, and what is worth a look" for the
last few days, ready to paste into a standup note or a weekly update.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from typing import Any

from .config import LIMITS
from .search import resume_command

DAY = 86400


def short(n: float) -> str:
    """12,345,678 -> 12.3M"""
    n = float(n)
    if n >= 1e9:
        return f"{n / 1e9:.1f}B"
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e4:
        return f"{n / 1e3:.0f}k"
    return f"{int(n):,}"


def _date(ts: float) -> str:
    t = time.localtime(ts)
    return f"{time.strftime('%b', t)} {t.tm_mday}"


def _clip(text: str, limit: int = 110) -> str:
    text = " ".join((text or "").split()).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def markdown(data: dict[str, Any], prompts: list[str] | None = None, days: int = 7) -> str:
    meta, a, x = data["meta"], data["asks"], data["actions"]
    now = meta["now"]
    start, before = now - days * DAY, now - 2 * days * DAY
    cur = [i for i in range(a["n"]) if a["ts"][i] >= start]
    old = [i for i in range(a["n"]) if before <= a["ts"][i] < start]
    title = f"# Claude Code recap: {_date(start)} to {_date(now)}"
    if not cur:
        return f"{title}\n\nNo finished turns in the last {days} days.\n"

    sessions, paths = meta["sessions"], meta.get("projectPaths") or []
    names = {t["id"]: t["name"] for t in a["topics"] if t["parent"] == -1}
    topic_of = lambda i: names.get(a["topic"][i], "No topic")  # noqa: E731
    tokens = lambda idxs: sum(a["tokens"][i] for i in idxs)  # noqa: E731
    acts = [j for j in range(x["n"]) if x["ts"][j] >= start]
    failed = sum(1 for j in acts if not x["ok"][j])
    n_sessions = len({a["session"][i] for i in cur})
    n_projects = len({a["project"][i] for i in cur})

    out = [title, ""]
    line = f"**{len(cur):,} turns** in {n_sessions} session{'s' if n_sessions != 1 else ''} across {n_projects} project{'s' if n_projects != 1 else ''}"
    if acts:
        line += f", {len(acts):,} actions ({failed / len(acts):.0%} failed)"
    if tokens(cur):
        line += f", {short(tokens(cur))} tokens"
    spent = sum((a.get("cost") or [0] * a["n"])[i] for i in cur)
    if spent >= 0.005:
        line += f" (about ${spent:,.2f} at list prices)"
    out.append(line + ".")
    if old:
        out.append(f"The {days} days before: {len(old):,} turns" + (f", {short(tokens(old))} tokens" if tokens(old) else "") + ".")
    out.append("")

    # ---- what you worked on
    by_topic: dict[str, list[int]] = defaultdict(list)
    for i in cur:
        by_topic[topic_of(i)].append(i)
    was = Counter(topic_of(i) for i in old)
    flagged = {(f.get("topic"), f["type"]) for f in a["flagList"] if f.get("topic") is not None}
    ids = {name: tid for tid, name in names.items()}
    if a["hasTopics"]:
        out += ["## What you worked on", "", "| Topic | Turns | Share | Tokens | Against the week before |", "|---|---:|---:|---:|---|"]
        total_tokens = max(tokens(cur), 1)
        for name, idxs in sorted(by_topic.items(), key=lambda kv: -len(kv[1])):
            share = len(idxs) / len(cur)
            if (ids.get(name), "surge") in flagged:
                change = "surge"
            elif not old:
                change = ""
            elif not was[name]:
                change = "new"
            else:
                points = round((share - was[name] / len(old)) * 100)
                change = f"{points:+d} pts" if points else "same"
            out.append(f"| {_clip(name, 60)} | {len(idxs):,} | {share:.0%} | {short(tokens(idxs))} ({tokens(idxs) / total_tokens:.0%}) | {change} |")
        gone = [name for name in was if name not in by_topic and was[name] >= 3]
        if gone:
            out += ["", "Not touched this time: " + ", ".join(_clip(g, 60) for g in gone[:6]) + "."]
        out.append("")

    # ---- by model
    model_names = a.get("modelNames") or []
    by_model: dict[str, list[int]] = defaultdict(list)
    for i in cur:
        name = model_names[a["model"][i]] if model_names else ""
        if name:
            by_model[name].append(i)
    if by_model:
        all_tokens = max(sum(tokens(idxs) for idxs in by_model.values()), 1)
        out += ["## By model", "", "| Model | Turns | Share | Tokens | Share of tokens |", "|---|---:|---:|---:|---:|"]
        for name, idxs in sorted(by_model.items(), key=lambda kv: -len(kv[1])):
            out.append(f"| {name.removeprefix('claude-')} | {len(idxs):,} | {len(idxs) / len(cur):.0%} | {short(tokens(idxs))} | {tokens(idxs) / all_tokens:.0%} |")
        out.append("")

    # ---- sessions, with the costliest first
    by_session: dict[int, list[int]] = defaultdict(list)
    for i in cur:
        by_session[a["session"][i]].append(i)

    def session_line(s: int, idxs: list[int]) -> str:
        info = sessions[s] if 0 <= s < len(sessions) else {"name": "unknown session", "id": ""}
        project = meta["projects"][a["project"][idxs[0]]]
        path = paths[a.get("path", a["project"])[idxs[0]]] if paths else ""
        topics = Counter(topic_of(i) for i in idxs).most_common(1)[0][0] if a["hasTopics"] else ""
        text = f"- **{_clip(info['name'], 70)}** ({project}): {len(idxs)} turns"
        if tokens(idxs):
            text += f", {short(tokens(idxs))} tokens"
        if topics:
            text += f", mostly {_clip(topics, 40)}"
        if info["id"]:
            text += f"  \n  `{resume_command(path, info['id'])}`"
        return text

    ranked = sorted(by_session.items(), key=lambda kv: (-tokens(kv[1]), -len(kv[1])))
    out += ["## Sessions", ""] + [session_line(s, idxs) for s, idxs in ranked[:10]]
    if len(ranked) > 10:
        out.append(f"- and {len(ranked) - 10} more")
    out.append("")

    # ---- worth a look
    notes: list[str] = []
    in_period = set(cur)
    for f in a["flagList"]:
        if f["type"] in ("surge", "quiet", "new_topic", "expensive_topic"):
            notes.append(f"{_clip(f['label'])}.")
    counts: Counter[str] = Counter()
    for f in a["flagList"]:  # a row is one item, or many of a kind listed together
        if f["type"] == "circles":
            counts["circles"] += f.get("item") in in_period
        elif f["type"] in ("rough", "expensive"):
            counts[f["type"]] += len(in_period & set(f.get("items") or [f.get("item")]))
    for kind, text in (("rough", "rough turn{s} (3 or more failed actions)"), ("expensive", "unusually expensive turn{s}"),
                       ("circles", "run{s} of near-identical prompts in a row")):
        if counts[kind]:
            notes.append(f"{counts[kind]} " + text.format(s="s" if counts[kind] != 1 else "") + ".")
    compacted = {a["session"][i] for i in cur if a["flags"][i] & a["bits"]["long_session"]}
    if compacted:
        notes.append(f"{len(compacted)} session{'s were' if len(compacted) != 1 else ' was'} long enough to be compacted. "
                     "Splitting long work into shorter sessions keeps earlier decisions from being summarised away.")
    repeats = [f for f in a["flagList"] if f["type"] == "repeat" and in_period & set(f.get("items") or [])]
    repeats.sort(key=lambda f: -len(f["items"]))
    if repeats:
        listed = []
        for f in repeats[:3]:
            times = f["label"].split("(", 1)[-1].rstrip(")")
            listed.append((f"“{_clip(prompts[f['items'][0]], 80)}” " if prompts else "") + f"({times})")
        more = f", and {len(repeats) - 3} more" if len(repeats) > 3 else ""
        notes.append("Asked again and again: " + "; ".join(listed) + more +
                     ". A skill, a slash command or a line in CLAUDE.md would save retyping these."
                     ' If a program sent one of them, not you, leave it out with: driftogram ignore "how it starts"')
    reads: Counter[tuple[int, int]] = Counter()
    for j in acts:
        if x["toolNames"][x["tool"][j]] == "Read" and x["fileNames"][x["file"][j]]:
            reads[(x["session"][j], x["file"][j])] += 1
    again = sorted(((c, key) for key, c in reads.items() if c >= LIMITS.reread_min), reverse=True)
    if again:
        files = ", ".join(f"{x['fileNames'][key[1]]} ({c} times)" for c, key in again[:4])
        notes.append(f"Files read again and again within one session: {files}. "
                     "Each read spends context; a note on what the file holds, in CLAUDE.md, can replace some of them.")
    if notes:
        out += ["## Worth a look", ""] + [f"- {n}" for n in notes[:12]] + [""]

    # ---- what a local model noted, when one has read these sessions
    noted = data.get("insights") or {}
    seen = {s: n for s, n in (noted.get("notes") or {}).items() if n.get("last", 0) >= start}
    if seen:
        ended = Counter(n["outcome"] for n in seen.values())
        words = {"done": "finished", "partly": "partly done", "abandoned": "abandoned", "unclear": "unclear"}
        lines = [f"- Of {len(seen)} session{'s' if len(seen) != 1 else ''} read: " + ", ".join(f"{ended[o]} {words[o]}" for o in words if ended[o]) + "."]
        for m in noted.get("monitors") or []:
            for h in [h for h in m["hits"] if h["session"] in seen][:5]:
                lines.append(f"- **{'ALERT, ' if m['level'] == 'alert' else ''}{m['name']}**: {_clip(h['evidence'] or 'no line quoted', 140)}")
        lines += [f"- Left unfinished: {_clip(o['text'], 140)}" for o in (noted.get("open") or []) if o["session"] in seen][:8]
        out += ["## Noted by your local model", ""] + lines + [""]
        out.append(f"_Made by Driftogram from files on this computer. The last section is the reading of your local model ({noted.get('model') or 'unnamed'}), not a count._")
    else:
        out.append("_Made by Driftogram from files on this computer. No language model was used._")
    return "\n".join(out) + "\n"
