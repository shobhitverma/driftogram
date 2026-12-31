"""What a local AI model makes of each session, and the questions it is asked to watch for.

A session is read from what Driftogram stored: each prompt, the start of the reply, what was
done and what failed. That is compact, so most sessions fit a small model's context; a longer
one is read in pieces and the notes are merged. Nothing here changes counts, topics or cost: a
note is the model's reading and is shown as such.

The questions it is asked to watch for are the user's policies that have one (see ``guard``):
a name, a question with a yes or no answer, and a level. Here they are called monitors.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ai, config, guard
from .config import LIMITS
from .store import Store

VERSION = 2  # raised when the questions change, so sessions are read again
OUTCOMES = ("done", "partly", "abandoned", "unclear")
KINDS = ("misunderstood", "wrong approach", "environment", "tests", "tooling", "other")

_NOTE_SYSTEM = (
    "You read the record of one session between a developer and an AI coding assistant, and report on it. "
    "Reply with one JSON object and nothing else. Report only what the record shows; when it does not say, use an empty list or \"unclear\"."
)
_NOTE_ASK = """The record is between <session> tags. Each turn has a number. USER is what the developer typed, ASSISTANT is the start of the reply, DID is what the assistant did.

Reply with this JSON object:
{{
 "summary": "one sentence: what the developer wanted and how it ended",
 "outcome": "done" | "partly" | "abandoned" | "unclear",
 "friction": [{{"what": "what went wrong, in a few words", "kind": "misunderstood" | "wrong approach" | "environment" | "tests" | "tooling" | "other", "turn": 3}}],
 "corrections": [{{"rule": "the instruction, as a short general rule in the developer's terms", "said": "the developer's own words that gave it, copied exactly from a USER line"}}],
 "decisions": ["a choice between alternatives that was made, and the reason given, in one sentence"],
 "open_items": ["something that was left unfinished or put off"]
}}
At most 4 items in each list.
"corrections" are only instructions the DEVELOPER gave, in a USER line, about how the assistant should work: a tool to use or avoid, a convention to follow, a step to always or never do, or a condition attached to a request that would hold for other requests too (such as "do not add dependencies" or "run the tests afterwards"). Leave out what the task itself was, what the assistant chose or fixed on its own, and anything the developer did not say. If the developer gave none, use an empty list.
"decisions" are only choices between real alternatives, such as a library, a design or an approach, where the record gives the reason. A step the assistant simply carried out is not a decision. Many sessions have none.
"open_items" are only what the record shows was put off or still not working when the session ended. A step that failed and was then fixed is not one.

<session>
{text}
</session>"""
_MERGE_ASK = """These are notes on consecutive parts of ONE session, in order. Write the "summary" and "outcome" for the whole session.
Reply with this JSON object: {{"summary": "one sentence: what the developer wanted and how it ended", "outcome": "done" | "partly" | "abandoned" | "unclear"}}

{parts}"""
_CHECK_SYSTEM = (
    "You read the record of part of one session between a developer and an AI coding assistant, and answer yes-or-no questions about it. "
    "Answer yes only when the record clearly shows it. Reply with one JSON object and nothing else."
)
_CHECK_ASK = """Questions:
{questions}

Reply with this JSON object, one entry for each question number:
{{"1": {{"answer": "yes" | "no", "evidence": "the words from the record that show it, or empty", "turn": 3}}}}

<session>
{text}
</session>"""

_ANSWER_SYSTEM = (
    "You answer a developer's question about their own history of sessions with an AI coding assistant, from notes on those sessions. "
    "Use only the notes. Reply with one JSON object and nothing else."
)
_ANSWER_SYSTEM_PROMPTS = (
    "You answer a developer's question about their own history of sessions with an AI coding assistant, from notes on those sessions "
    "and from prompts the developer typed in them. Use only the notes and the prompts. Reply with one JSON object and nothing else."
)
# With no note on any session: the prompts closest to the question are all there is, and the answer does not speak of notes.
_ANSWER_SYSTEM_ONLY_PROMPTS = (
    "You answer a developer's question about their own history of sessions with an AI coding assistant, from prompts the developer "
    "typed in them. Use only those prompts. Reply with one JSON object and nothing else."
)
_ANSWER_ASK_ONLY_PROMPTS = """Question: {question}

Each line between <prompts> tags is something the developer typed, word for word, with the start of the assistant's reply. They were picked because they are close to the question. Each starts with P and a number in square brackets, and its date.

Reply with this JSON object:
{{"answer": "the answer, in a few plain sentences, speaking to the developer as you; if the prompts do not say, say that your history does not show it", "prompts": [2, 5]}}
"prompts" holds the numbers of the prompts the answer rests on, at most 6, most useful first. Leave it empty if none helped.
The numbers mean nothing to the reader: never write a prompt's number in "answer". Say what it was about instead. Do not mention notes, or how the prompts were chosen.

<prompts>
{prompts}
</prompts>"""
# With the prompts closest to the question: the developer's own words, for the detail a note left out.
_ANSWER_ASK_PROMPTS = """Question: {question}

Each line between <notes> tags is a note on one session. It starts with the session's number in square brackets and its date.
Each line between <prompts> tags is something the developer typed, word for word, with the start of the assistant's reply. They were picked because they are close to the question. Each starts with P and a number in square brackets, and its date. Use them for details the notes leave out. Where a note and a prompt disagree, the prompt is what was really said.

Reply with this JSON object:
{{"answer": "the answer, in a few plain sentences; if neither the notes nor the prompts say, say so", "sessions": [3, 7], "prompts": [2, 5]}}
"sessions" holds the numbers of the sessions the answer rests on, at most 8, most useful first.
"prompts" holds the numbers of the prompts the answer rests on, at most 6, most useful first. Leave it empty if none helped.
The numbers mean nothing to the reader: never write a session's or a prompt's number in "answer". Say what they were about instead.

<notes>
{text}
</notes>

<prompts>
{prompts}
</prompts>"""
_ANSWER_ASK = """Question: {question}

Each line between <notes> tags is a note on one session. It starts with the session's number in square brackets and its date.

Reply with this JSON object:
{{"answer": "the answer, in a few plain sentences; if the notes do not say, say so", "sessions": [3, 7]}}
"sessions" holds the numbers of the sessions the answer rests on, at most 8, most useful first.
The numbers mean nothing to the reader: never write a session's number in "answer". Say what the sessions were about instead.

<notes>
{text}
</notes>"""
_ANSWER_JOIN = """Question: {question}

These are answers to that question from consecutive parts of the same history, oldest part last. Combine them into one answer and leave out parts that found nothing. Do not mention part numbers or session numbers.
Reply with this JSON object: {{"answer": "the answer, in a few plain sentences"}}

{parts}"""

_BRIEF_SYSTEM = (
    "You write a short brief of a developer's last few days of work with an AI coding assistant, from notes on their sessions. "
    "Use only the notes. Reply with one JSON object and nothing else."
)
_BRIEF_ASK = """Each line between <notes> tags is a note on one session from the last {days} days. It starts with the session's number in square brackets and its date.

Reply with this JSON object. Each item is one plain sentence a busy person can act on. Leave a list empty when the notes say nothing for it.
{{"done": ["what was finished, most important first, at most 5"],
 "open": ["what was left unfinished or is still to do, at most 5"],
 "trouble": ["what went wrong more than once, at most 3"],
 "change": ["what to tell the assistant, or do differently, so the trouble stops, at most 3"]}}
Never write a session's number. Do not repeat one thing in two lists. Do not give a cause or a reason the notes do not state.

<notes>
{text}
</notes>"""

@dataclass(frozen=True)
class Monitor:
    name: str
    ask: str
    level: str = "note"

    @property
    def key(self) -> str:
        """Changes when the question does, so a reworded monitor is asked afresh."""
        return hashlib.sha256((self.name + "\n" + self.ask).encode()).hexdigest()[:16]

    @property
    def question(self) -> str:
        """What the model is asked. A rule written as a statement is put as a question."""
        return self.ask if self.ask.rstrip().endswith("?") else f"Was this rule broken: {self.ask}"


@dataclass
class Report:
    read: int = 0  # sessions read in this run
    waiting: int = 0  # sessions still to read
    hits: list[tuple[str, str, str, str]] = field(default_factory=list)  # level, monitor, session, evidence
    seconds: float = 0.0
    stopped: str = ""  # why the run ended early, if it did


def monitors_path() -> Path:
    return guard.path()


def load_monitors() -> list[Monitor]:
    """The policies that are a question for the model. One marked review or serious is an alert here."""
    return [Monitor(g.name, g.ask, "note" if g.level == "note" else "alert") for g in guard.load() if g.enabled and g.ask]


def write_default_monitors() -> bool:
    """Put the starter policies in place the first time. An existing file is never touched."""
    return guard.write_starters()


def add_monitor(name: str, ask: str, level: str = "note") -> Monitor:
    """Add a question as a policy, keeping what is there. The starters are put in place first."""
    if not " ".join(ask.split()):
        raise ValueError("a policy for the model needs a name and a question")
    made = guard.put({"name": name, "ask": ask, "level": "warn" if level in ("alert", "warn", "block") else "note"})
    return Monitor(made.name, made.ask, "note" if made.level == "note" else "alert")


def remove_monitor(store: Store, name: str) -> bool:
    """Take a policy out of the file, and what it found with it."""
    if not guard.remove(name):
        return False
    store.db.execute("DELETE FROM monitor_hit WHERE monitor=? COLLATE NOCASE", (name.strip(),))
    store.db.execute(guard.TABLE)
    store.db.execute("DELETE FROM guard_hit WHERE guardrail=? COLLATE NOCASE", (name.strip(),))
    store.db.commit()
    return True


# --------------------------------------------------------------------------- reading a session
def session_blocks(store: Store, session: str) -> list[str]:
    """One block of text for each turn of a session, in order, from what the store holds."""
    turns = store.rows("SELECT id, prompt, reply_excerpt FROM turn WHERE session=? ORDER BY ts, id", (session,))
    blocks = []
    for number, t in enumerate(turns, 1):
        acts = store.rows("SELECT tool, description, ok, error_excerpt FROM action WHERE turn_id=? ORDER BY ts", (t["id"],))
        lines = [f"[turn {number}] USER: {' '.join((t['prompt'] or '').split())[:700]}"]
        if acts:
            failed = [a for a in acts if not a["ok"]]
            done = ", ".join(f"{a['tool']}: {(a['description'] or '')[:60]}".strip(": ") for a in acts[:6])
            lines.append(f"DID: {len(acts)} actions ({done}{', …' if len(acts) > 6 else ''})")
            for a in failed[:2]:
                lines.append(f"FAILED: {a['tool']}: {' '.join((a['error_excerpt'] or '').split())[:160]}")
        if t["reply_excerpt"]:
            lines.append(f"ASSISTANT: {' '.join(t['reply_excerpt'].split())[:350]}")
        blocks.append("\n".join(lines))
    return blocks


def pieces(blocks: list[str], room: int) -> list[str]:
    """The blocks gathered into as few texts as fit ``room`` characters each."""
    out: list[str] = []
    now: list[str] = []
    size = 0
    for block in blocks:
        block = block[:room]
        if now and size + len(block) + 2 > room:
            out.append("\n\n".join(now))
            now, size = [], 0
        now.append(block)
        size += len(block) + 2
    if now:
        out.append("\n\n".join(now))
    return out


def _json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            value = json.loads(text[start : end + 1])
            return value if isinstance(value, dict) else {}
        except ValueError:
            return {}
    return {}


def _lines(value: Any, limit: int = 4, chars: int = 200) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = " ".join(str(item).split())[:chars] if isinstance(item, (str, int, float)) else ""
        if text and text.lower() not in {o.lower() for o in out}:
            out.append(text)
    return out[:limit]


def _clip(text: str, limit: int) -> str:
    """The text within ``limit`` characters, cut at a word and marked when it was cut."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


_PLAIN = frozenset("that this with from when then them they should always never instead rather before after every each only also into does make sure their there what your have will must than".split())


def _rules(value: Any, user: str) -> list[str]:
    """The instructions that come with words the developer really typed.

    A model asked what the developer told the assistant also reports what the assistant decided
    and what the task was. So each instruction must quote the developer, and the quote must be
    in what they typed: the whole of it, or its first or last six words for a quote the model
    shortened or ran on.
    """
    typed, kept = _words(user), []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        said = _words(str(item.get("said") or "")).split()
        heard = len(said) >= 3 and any(" ".join(part) in typed for part in (said, said[:6], said[-6:]))
        # The rule must be about what was quoted: it shares a word of substance with it. This
        # stops a rule borrowed from somewhere else being hung on a real quote.
        about = {w[:5] for w in _words(str(item.get("rule") or "")).split() if len(w) >= 4 and w not in _PLAIN}
        if heard and about & {w[:5] for w in said}:
            kept.append(item.get("rule"))
    return _lines(kept)


def tidy(raw: dict, user: str = "") -> dict:
    """A model's reply brought to the shape that is stored: known fields, known values, clipped.
    ``user`` is everything the developer typed in the session, to check instructions against."""
    friction = []
    listed = raw.get("friction")
    for item in listed if isinstance(listed, list) else []:
        if isinstance(item, dict) and str(item.get("what") or "").strip():
            kind = str(item.get("kind") or "").lower().replace("_", " ")
            turn = item.get("turn")
            friction.append({"what": " ".join(str(item["what"]).split())[:160], "kind": kind if kind in KINDS else "other",
                             "turn": int(turn) if isinstance(turn, int) and not isinstance(turn, bool) and turn > 0 else 0})
    outcome = str(raw.get("outcome") or "").lower()
    return {
        "summary": _clip(str(raw.get("summary") or ""), 300),
        "outcome": outcome if outcome in OUTCOMES else "unclear",
        "friction": friction[:4], "corrections": _rules(raw.get("corrections"), user),
        "decisions": _lines(raw.get("decisions")), "open_items": _lines(raw.get("open_items")),
    }


def merged(parts: list[dict]) -> dict:
    """The notes on the pieces of one session as one note. Summary and outcome come from the caller."""
    out: dict[str, Any] = {"summary": parts[-1]["summary"], "outcome": parts[-1]["outcome"], "friction": []}
    for part in parts:
        out["friction"] += part["friction"]
    out["friction"] = out["friction"][:6]
    for name in ("corrections", "decisions", "open_items"):
        out[name] = _lines([line for part in parts for line in part[name]], limit=6)
    return out


def read_session(settings: ai.Settings, blocks: list[str], ask: Callable[..., str] = ai.chat) -> dict:
    """The note for one session."""
    texts = pieces(blocks, ai.room(settings, reserve=1500))
    typed = " \n ".join(line.split("USER:", 1)[1] for block in blocks for line in block.splitlines()[:1] if "USER:" in line)
    parts = [tidy(_json(ask(settings, _NOTE_SYSTEM, _NOTE_ASK.format(text=text), max_tokens=800)), typed) for text in texts]
    if len(parts) == 1:
        return parts[0]
    note = merged(parts)
    listed = "\n".join(f"Part {k}: {p['summary']} (outcome: {p['outcome']})" for k, p in enumerate(parts, 1))
    whole = _json(ask(settings, _NOTE_SYSTEM, _MERGE_ASK.format(parts=listed), max_tokens=200))
    summary = _clip(str(whole.get("summary") or ""), 300)
    outcome = str(whole.get("outcome") or "").lower()
    note["summary"] = summary or note["summary"]
    note["outcome"] = outcome if outcome in OUTCOMES else note["outcome"]
    return note


def check_session(settings: ai.Settings, blocks: list[str], monitors: list[Monitor],
                  ask: Callable[..., str] = ai.chat) -> dict[str, tuple[str, int]]:
    """Which monitors the session trips: monitor key -> (evidence, turn number)."""
    hits: dict[str, tuple[str, int]] = {}
    if not monitors:
        return hits
    questions = "\n".join(f"{k}. {m.question}" for k, m in enumerate(monitors, 1))
    for text in pieces(blocks, ai.room(settings, reserve=1200 + len(questions) // 3)):
        found = _json(ask(settings, _CHECK_SYSTEM, _CHECK_ASK.format(questions=questions, text=text), max_tokens=120 * len(monitors) + 80))
        for k, m in enumerate(monitors, 1):
            entry = found.get(str(k))
            if isinstance(entry, dict) and str(entry.get("answer") or "").strip().lower().startswith("y") and m.key not in hits:
                turn = entry.get("turn")
                # The quoted line, without the record's own "USER:" label in front of it.
                hits[m.key] = (re.sub(r"^(?:Turn \d+: *)?USER: *", "", " ".join(str(entry.get("evidence") or "").split()))[:240],
                               int(turn) if isinstance(turn, int) and not isinstance(turn, bool) and turn > 0 else 0)
    return hits


# --------------------------------------------------------------------------- the run
def waiting(store: Store, monitors: list[Monitor], days: int | None = None) -> list[str]:
    """Sessions with something to read, newest first: not read yet, grown since, or a new monitor."""
    wanted = ",".join(sorted(m.key for m in monitors))
    clause, args = "", []
    if days:
        clause, args = " HAVING MAX(t.ts) >= ?", [time.time() - days * 86400.0]
    rows = store.rows(
        "SELECT t.session, COUNT(*) AS turns, MAX(t.ts) AS last, n.turns AS read_turns, n.version, n.monitors FROM turn t"
        f" LEFT JOIN session_note n ON n.session = t.session GROUP BY t.session{clause} ORDER BY last DESC", tuple(args))
    return [r["session"] for r in rows if r["version"] != VERSION or r["read_turns"] != r["turns"] or (r["monitors"] or "") != wanted]


def analyse(store: Store, settings: ai.Settings, days: int | None = None, limit: int | None = None,
            minutes: float | None = None, progress: Callable[[int, int, str], None] | None = None,
            ask: Callable[..., str] = ai.chat, stop: Callable[[], bool] | None = None) -> Report:
    """Read the sessions that are waiting. Each one is saved as it is finished, so a run can be stopped."""
    monitors = load_monitors()
    todo = waiting(store, monitors, days)
    report = Report(waiting=len(todo))
    todo = todo[:limit] if limit else todo
    started = time.time()
    wanted = ",".join(sorted(m.key for m in monitors))
    names = {m.key: m for m in monitors}
    empty = 0
    for number, session in enumerate(todo, 1):
        if minutes and time.time() - started > minutes * 60:
            report.stopped = f"the {minutes:g} minutes were used up"
            break
        if stop and stop():
            report.stopped = "it was stopped"
            break
        blocks = session_blocks(store, session)
        if progress:
            progress(number, len(todo), session)
        try:
            note = read_session(settings, blocks, ask)
            if not note["summary"]:
                # Nothing usable came back. A model too small for the task does this every
                # time; do not store empty notes or spend an hour finding out.
                empty += 1
                if empty >= 3:
                    report.stopped = ("the model is not answering in the form asked (three sessions in a row gave nothing usable). "
                                      "A larger or newer model usually does; see: driftogram ai")
                    break
                continue
            empty = 0
            hits = check_session(settings, blocks, monitors, ask)
        except ai.AIError as error:
            report.stopped = str(error)
            break
        turns = [r["id"] for r in store.rows("SELECT id FROM turn WHERE session=? ORDER BY ts, id", (session,))]
        store.db.execute("INSERT OR REPLACE INTO session_note VALUES (?,?,?,?,?,?,?)",
                         (session, settings.label, VERSION, len(turns), time.time(), wanted, json.dumps(note)))
        store.db.execute("DELETE FROM monitor_hit WHERE session=?", (session,))
        for key, (evidence, turn) in hits.items():
            turn_id = turns[turn - 1] if 0 < turn <= len(turns) else None
            store.db.execute("INSERT OR REPLACE INTO monitor_hit VALUES (?,?,?,?,?,?,?)",
                             (key, session, names[key].name, names[key].level, turn_id, evidence, time.time()))
            report.hits.append((names[key].level, names[key].name, session, evidence))
        store.db.commit()
        report.read += 1
    report.waiting -= report.read
    report.seconds = time.time() - started
    return report


# --------------------------------------------------------------------------- for the page
@dataclass
class Answer:
    text: str = ""
    sessions: list[str] = field(default_factory=list)  # the sessions the answer rests on
    read: int = 0  # how many sessions' notes it was answered from
    prompts: list[dict] = field(default_factory=list)  # the developer's own prompts it rests on
    pulled: int = 0  # how many prompts, the closest to the question, the model was given


def _without_numbers(text: str) -> str:
    """An answer without the notes' own numbering, which a smaller model quotes although asked not to."""
    text = re.sub(r"\s*[\[(]\s*(?:sessions?\s*)?#?\d+(?:\s*(?:,\s*and|,|and|&)\s*#?\d+)*\s*[\])]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(sessions?)\s+#?\d+(?:\s*(?:,\s*and|,|and|&)\s*#?\d+)*", lambda m: "Some sessions" if m.group(1)[0].isupper() else "some sessions", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*[\[(]\s*(?:prompts?\s*)?P\d+(?:\s*(?:,\s*and|,|and|&)\s*P\d+)*\s*[\])]", "", text)
    text = re.sub(r"\b(prompts?)\s+P\d+(?:\s*(?:,\s*and|,|and|&)\s*P\d+)*", lambda m: "One prompt" if m.group(1)[0].isupper() else "one prompt", text, flags=re.IGNORECASE)
    return " ".join(text.split())


def note_lines(store: Store, since: float = 0.0) -> list[tuple[str, str]]:
    """Every note as one line a model can read, newest session first: (session, line)."""
    rows = store.rows("SELECT n.session, n.note, MAX(t.ts) AS last, MAX(t.project) AS project FROM session_note n"
                      " JOIN turn t ON t.session = n.session GROUP BY n.session HAVING last >= ? ORDER BY last DESC", (since,))
    out = []
    for number, r in enumerate(rows, 1):
        n = json.loads(r["note"])
        where = Path(r["project"] or "").name
        line = f"[{number}] {time.strftime('%Y-%m-%d', time.localtime(r['last']))}{' ' + where if where else ''}: {n['summary']} (ended: {n['outcome']})"
        for label, items in (("went wrong", [f["what"] for f in n["friction"]]), ("told the assistant", n["corrections"]),
                             ("decided", n["decisions"]), ("left unfinished", n["open_items"])):
            if items:
                line += f"; {label}: " + " | ".join(items)
        out.append((r["session"], line))
    return out


def passages(store: Store, hits: list[tuple[str, float]] | list[list] | None) -> list[dict]:
    """The turns a search by meaning found for a question, as what a model can be shown: the
    developer's own words and the start of the reply. The same prompt typed again is given once,
    and no session gives more than three, so one long session does not crowd out the rest."""
    out: list[dict] = []
    seen: set[str] = set()
    per_session: dict[str, int] = {}
    for hit in hits or []:
        if len(out) >= LIMITS.ask_prompts:
            break
        rows = store.rows("SELECT id, ts, project, session, prompt, reply_excerpt FROM turn WHERE id=?", (str(hit[0]),))
        if not rows:
            continue
        r = rows[0]
        prompt = " ".join((r["prompt"] or "").split())
        key = prompt.lower()[:200]
        if not prompt or key in seen or per_session.get(r["session"], 0) >= 3:
            continue
        seen.add(key)
        per_session[r["session"]] = per_session.get(r["session"], 0) + 1
        out.append({"id": r["id"], "session": r["session"], "ts": float(r["ts"] or 0), "project": Path(r["project"] or "").name,
                    "prompt": _clip(prompt, LIMITS.ask_prompt_chars), "reply": _clip(" ".join((r["reply_excerpt"] or "").split()), LIMITS.ask_reply_chars)})
    return out


def _passage_line(number: int, p: dict) -> str:
    where = f" {p['project']}" if p["project"] else ""
    return (f"[P{number}] {time.strftime('%Y-%m-%d', time.localtime(p['ts']))}{where}: DEVELOPER: {p['prompt']}"
            + (f" | ASSISTANT: {p['reply']}" if p["reply"] else ""))


@dataclass(frozen=True)
class Claude:
    """Claude, through the person's own Claude Code login, for the few requests that answer a
    question, write up a week or draft a policy. Reading every session is not done this way."""

    model: str = config.ANSWER_MODEL
    context: int = 48_000  # tokens of history given to one request

    @property
    def label(self) -> str:
        return f"Claude ({self.model})"


def claude_chat(settings: Any, system: str, user: str, max_tokens: int = 700, timeout: float = 180.0) -> str:
    """One question to Claude, in the shape ``ai.chat`` has."""
    from . import naming

    text, error, _cost = naming.ask_claude(f"{config.NAMING_MARKER}\n{user}", settings.model, timeout=int(timeout),
                                           system=system + " Reply with one JSON object and nothing else.")
    if error:
        raise ai.AIError(f"Claude did not answer ({error}). Check that `claude` works in a terminal and is signed in. "
                         "A local model can answer instead: driftogram ai answers local")
    return text


def answerer(store: Store, chosen: ai.Settings | None = None) -> tuple[Any, Callable[..., str]] | None:
    """Who answers a question, writes up a week or drafts a policy, with the function that asks it.

    It is Claude, through the person's own Claude Code login: one request, and a better
    answer than a small model gives. A local model does it instead when the person said so
    (``driftogram ai answers local``), when they switched Claude off for naming topics
    (``--names keywords``: that choice means nothing leaves), or when there is no ``claude``.
    """
    import shutil

    chosen = ai.load() if chosen is None else chosen
    claude_ok = store.get("names") != "keywords" and bool(shutil.which("claude"))
    if chosen is not None and (chosen.answers == "local" or not claude_ok):
        return chosen, ai.chat
    if claude_ok:
        return Claude(), claude_chat
    return None


def answers_state(store: Store) -> dict[str, Any]:
    """Who answers questions, for the page and the terminal to say so."""
    import shutil

    chosen = ai.load()
    who = answerer(store, chosen)
    return {"by": "" if who is None else "claude" if isinstance(who[0], Claude) else "local",
            "label": "" if who is None else who[0].label.split(" at ")[0], "local": chosen is not None,
            "claude": store.get("names") != "keywords" and bool(shutil.which("claude"))}


def answer(store: Store, settings: Any, question: str, ask: Callable[..., str] = ai.chat, room: int | None = None,
           hits: list[tuple[str, float]] | list[list] | None = None) -> Answer:
    """Answer a question about the whole history from the notes on its sessions, and from the
    developer's own prompts closest to the question when ``hits`` (a search by meaning) is given.

    The notes say what each session came to; the prompts bring the detail a note left out.
    """
    lines = note_lines(store)
    question = " ".join(question.split())[:500]
    size = room or ai.room(settings, reserve=900 + len(question) // 3)
    given: list[dict] = []
    quoted: list[str] = []
    for p in passages(store, hits):  # as many as fit in their share of the model's room, closest first
        line = _passage_line(len(given) + 1, p)
        if given and sum(len(q) + 1 for q in quoted) + len(line) > size * LIMITS.ask_prompts_share:
            break
        given.append(p)
        quoted.append(line)
    if not lines and not given:
        return Answer()
    prompts_text = "\n".join(quoted)
    texts = pieces([line for _, line in lines], max(120, size - len(prompts_text))) if lines else ["(no session has been read yet)"]
    said: list[str] = []
    cited: list[str] = []
    used: list[dict] = []
    for text in texts:
        if given and not lines:
            found = _json(ask(settings, _ANSWER_SYSTEM_ONLY_PROMPTS, _ANSWER_ASK_ONLY_PROMPTS.format(question=question, prompts=prompts_text), max_tokens=500))
        elif given:
            found = _json(ask(settings, _ANSWER_SYSTEM_PROMPTS, _ANSWER_ASK_PROMPTS.format(question=question, text=text, prompts=prompts_text), max_tokens=500))
        else:
            found = _json(ask(settings, _ANSWER_SYSTEM, _ANSWER_ASK.format(question=question, text=text), max_tokens=500))
        reply = " ".join(str(found.get("answer") or "").split())
        if reply:
            said.append(reply)
        numbers = found.get("sessions")
        for number in numbers if isinstance(numbers, list) else []:
            if isinstance(number, int) and not isinstance(number, bool) and 1 <= number <= len(lines) and f"[{number}] " in text:
                if lines[number - 1][0] not in cited:
                    cited.append(lines[number - 1][0])
        numbers = found.get("prompts")
        for number in numbers if isinstance(numbers, list) else []:
            if isinstance(number, str) and number.strip().lstrip("[Pp").rstrip("]").isdigit():
                number = int(number.strip().lstrip("[Pp").rstrip("]"))  # a model may write "P2" for 2
            if isinstance(number, int) and not isinstance(number, bool) and 1 <= number <= len(given) and given[number - 1] not in used:
                used.append(given[number - 1])
    text = said[0] if said else ""
    if len(said) > 1:
        parts = "\n".join(f"Part {k}: {reply}" for k, reply in enumerate(said, 1))
        joined = _json(ask(settings, _ANSWER_SYSTEM, _ANSWER_JOIN.format(question=question, parts=parts), max_tokens=500))
        text = " ".join(str(joined.get("answer") or "").split()) or " ".join(said)
    used = used[:6]
    for p in used:  # a session known only through a prompt is one the answer rests on too
        if p["session"] not in cited:
            cited.append(p["session"])
    return Answer(text=_without_numbers(text), sessions=cited[:8], read=len(lines), pulled=len(given),
                  prompts=[{"id": p["id"], "session": p["session"], "ts": p["ts"], "text": _clip(p["prompt"], 160)} for p in used])


BRIEF_PARTS = (("done", "Got done", 5), ("open", "Still open", 5), ("trouble", "Kept going wrong", 3), ("change", "Worth changing", 3))


@dataclass
class Brief:
    parts: dict[str, list[str]] = field(default_factory=dict)  # done, open, trouble, change
    read: int = 0  # how many sessions' notes it was written from
    days: int = 7

    source: str = "notes"  # or "prompts", when no session of the period has a note

    def markdown(self, model: str = "") -> str:
        out = [f"# The last {self.days} days in brief", ""]
        for key, title, _ in BRIEF_PARTS:
            if self.parts.get(key):
                out += [f"## {title}", ""] + [f"- {line}" for line in self.parts[key]] + [""]
        what = "its notes on" if self.source == "notes" else "what you typed in"
        out.append(f"_Written by {model or 'a local model'} from {what} {self.read} session{'s' if self.read != 1 else ''}. It is a reading, not a count._")
        return "\n".join(out) + "\n"


def prompt_lines(store: Store, since: float = 0.0, each: int = 6) -> list[tuple[str, str]]:
    """One line for each session since ``since``, made of what the developer typed in it: used
    when no model has written a note on those sessions."""
    by: dict[str, list[Any]] = {}
    for row in store.rows("SELECT session, ts, prompt FROM turn WHERE ts >= ? AND prompt != '' ORDER BY ts", (since,)):
        by.setdefault(row["session"], []).append(row)
    out = []
    for number, (session, rows) in enumerate(by.items(), 1):
        said = "; ".join(_clip(" ".join((r["prompt"] or "").split()), 180) for r in rows[:each])
        more = f"; and {len(rows) - each} more requests" if len(rows) > each else ""
        out.append((session, f"[{number}] {time.strftime('%Y-%m-%d', time.localtime(rows[0]['ts']))} the developer asked: {said}{more}"))
    return out


def brief(store: Store, settings: Any, days: int = 7, ask: Callable[..., str] = ai.chat,
          room: int | None = None, now: float | None = None) -> Brief:
    """The last few days written up by the model, from its notes on the sessions of those days,
    or from what was typed in them when none has a note."""
    since = (time.time() if now is None else now) - days * 86400.0
    lines = note_lines(store, since=since)
    source = "notes"
    if not lines:
        lines, source = prompt_lines(store, since=since), "prompts"
    found = Brief(read=len(lines), days=days, parts={key: [] for key, _, _ in BRIEF_PARTS}, source=source)
    for text in pieces([line for _, line in lines], room or ai.room(settings, reserve=1100)) if lines else []:
        reply = _json(ask(settings, _BRIEF_SYSTEM, _BRIEF_ASK.format(days=days, text=text), max_tokens=700))
        for key, _, most in BRIEF_PARTS:
            for line in _lines(reply.get(key), limit=most, chars=220):
                line = _without_numbers(line)
                if line and line.lower() not in {x.lower() for x in found.parts[key]} and len(found.parts[key]) < most:
                    found.parts[key].append(line)
    return found


def regroup(store: Store, embed: Callable[[list[str]], Any]) -> int:
    """Find what the developer told the assistant in more than one session, and keep the list."""
    said = []
    for r in store.rows("SELECT session, note FROM session_note"):
        said += [(r["session"], line) for line in json.loads(r["note"]).get("corrections", [])]
    found = []
    for group in _alike([line for _, line in said], embed) if said else []:
        where = sorted({said[i][0] for i in group})
        if len(where) >= 2 and not _one_request([said[i] for i in group], store, embed):
            found.append({"text": min((said[i][1] for i in group), key=len), "sessions": where})
    found.sort(key=lambda g: -len(g["sessions"]))
    store.set("note_instructions", json.dumps(found[:12]))
    # The same trouble, noted in several sessions under slightly different words.
    went = []
    for r in store.rows("SELECT session, note FROM session_note"):
        went += [(r["session"], f["what"]) for f in json.loads(r["note"]).get("friction", []) if f.get("what")]
    again = []
    for group in _alike([line for _, line in went], embed) if went else []:
        where = sorted({went[i][0] for i in group})
        if len(where) >= 2:
            again.append({"text": min((went[i][1] for i in group), key=len), "sessions": where})
    again.sort(key=lambda g: -len(g["sessions"]))
    store.set("note_troubles", json.dumps(again[:12]))
    store.db.commit()
    return len(found)


def _one_request(said: list[tuple[str, str]], store: Store, embed: Callable[[list[str]], Any], alike: float = 0.75) -> bool:
    """Whether these were all part of one larger request that was simply made again.

    "Reserve the space without adding a dependency", noted in two sessions that both asked for
    the same fix, is a request typed twice, which the page already lists as asked again and
    again. An instruction is something said across different work, or said on its own. So find
    the prompt each one came from: when those prompts are all alike and each is a good deal
    longer than what was noted, it is one request, not an instruction.
    """
    sources = []
    for session, line in said[:12]:
        prompts = [r["prompt"] for r in store.rows("SELECT prompt FROM turn WHERE session=? AND prompt != ''", (session,))][:200]
        if not prompts:
            return False
        X = embed([line] + prompts)
        source = prompts[max(range(len(prompts)), key=lambda k: float(X[0] @ X[k + 1]))]
        if len(_words(line).split()) > 0.7 * len(_words(source).split()):
            return False  # said more or less on its own
        sources.append(source)
    S = embed(sources)
    return all(float(S[0] @ S[k]) >= alike for k in range(1, len(sources)))


def _alike(texts: list[str], embed: Callable[[list[str]], Any], close: float = 0.78) -> list[list[int]]:
    """Group short texts that say the same thing, by their embeddings."""
    if not texts:
        return []
    X = embed(texts)
    groups: list[list[int]] = []
    for i in range(len(texts)):
        for group in groups:
            if float(X[i] @ X[group[0]]) >= close:
                group.append(i)
                break
        else:
            groups.append([i])
    return groups


def page_data(store: Store, embed: Callable[[list[str]], Any] | None = None, now: float | None = None) -> dict[str, Any]:
    """Everything the Insights view shows. Empty lists when no session has been read."""
    now = time.time() if now is None else now
    rows = store.rows("SELECT n.session, n.model, n.made_at, n.note, MAX(t.ts) AS last FROM session_note n"
                      " JOIN turn t ON t.session = n.session GROUP BY n.session ORDER BY last DESC")
    notes = {r["session"]: json.loads(r["note"]) for r in rows}
    last = {r["session"]: r["last"] for r in rows}
    total = store.db.execute("SELECT COUNT(DISTINCT session) FROM turn").fetchone()[0]
    out: dict[str, Any] = {
        "read": len(notes), "sessions": int(total), "model": rows[0]["model"] if rows else "",
        "notes": {s: {"summary": n["summary"], "outcome": n["outcome"], "last": last[s]} for s, n in notes.items()},
        "outcomes": {o: [s for s, n in notes.items() if n["outcome"] == o] for o in OUTCOMES},
        "friction": [], "instructions": [], "open": [], "decisions": [], "monitors": [],
    }
    by_kind: dict[str, list[dict]] = {}
    for s, n in notes.items():
        for f in n["friction"]:
            by_kind.setdefault(f["kind"], []).append({"session": s, "what": f["what"]})
    out["friction"] = sorted(({"kind": k, "sessions": sorted({i["session"] for i in v}), "examples": [i["what"] for i in v[:4]]}
                              for k, v in by_kind.items()), key=lambda r: -len(r["sessions"]))
    # What the developer had to say more than once belongs in CLAUDE.md. Grouping what means the
    # same needs the embedding model, so it is done once after analysing and kept (see regroup).
    if embed is not None:
        regroup(store, embed)
    try:
        # Only what the notes still held say: a group loses the sessions whose notes are gone
        # (forgotten, or aged out), and goes when fewer than two are left.
        out["instructions"] = []
        for g in json.loads(store.get("note_instructions", "[]") or "[]"):
            if isinstance(g, dict):
                left = [s for s in g.get("sessions") or [] if s in notes]
                if len(left) >= 2:
                    out["instructions"].append({"text": str(g.get("text") or ""), "sessions": left})
    except ValueError:
        out["instructions"] = []
    try:
        out["troubles"] = [{"text": str(g.get("text") or ""), "sessions": [s for s in g.get("sessions") or [] if s in notes]}
                           for g in json.loads(store.get("note_troubles", "[]") or "[]") if isinstance(g, dict)]
        out["troubles"] = [g for g in out["troubles"] if len(g["sessions"]) >= 2]
    except ValueError:
        out["troubles"] = []
    recent = [s for s in notes if last[s] >= now - 30 * 86400.0]
    out["open"] = [{"session": s, "text": line} for s in recent for line in notes[s]["open_items"]][:20]
    out["decisions"] = [{"session": s, "text": line} for s in recent for line in notes[s]["decisions"]][:20]
    hits = store.rows("SELECT h.monitor, h.level, h.session, h.turn_id, h.evidence FROM monitor_hit h ORDER BY h.level, h.made_at DESC")
    grouped: dict[tuple[str, str], list[dict]] = {}
    for h in hits:
        grouped.setdefault((h["level"], h["monitor"]), []).append({"session": h["session"], "turn": h["turn_id"], "evidence": h["evidence"]})
    out["monitors"] = [{"name": name, "level": level, "hits": found} for (level, name), found in sorted(grouped.items())]
    return out
