"""Read Claude Code session transcripts into turns and actions.

The transcript format is internal to Claude Code and changes between versions, so this
reader is deliberately tolerant: it uses only a handful of fields, skips anything it does
not recognise, and never raises on a malformed line.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import AUTO_OPENINGS, LIMITS, NAMING_MARKER, TRIGGER_WORD
from .redact import redact

_TAG = re.compile(r"^\s*<([\w-]+)")
# What Claude Code and its editor extensions put in front of a typed prompt. It is taken off
# and the prompt behind it is kept.
_CONTEXT = re.compile(
    r"^\s*<(ide_selection|ide_opened_file|ide_diagnostics|launch-selected-element|system-reminder)\b[^>]*>.*?</\1>\s*",
    re.DOTALL)
# Entries Claude Code writes in the user's place. Any other leading tag is the user's own
# writing: prompts that open with <role> or <task> are common.
_WRAPPING = frozenset({
    "command-name", "command-message", "command-args", "command-contents", "local-command-stdout",
    "local-command-stderr", "local-command-caveat", "bash-input", "bash-stdout", "bash-stderr",
    "task-notification", "user-prompt-submit-hook", "new-diagnostics",
})
_COMMAND_NAME = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
_BASH_INPUT = re.compile(r"<bash-input>(.*?)</bash-input>", re.DOTALL)
#: Values of ``origin.kind`` and ``turnOrigin`` that mean a program sent the entry.
_PROGRAM_ORIGINS = {"task-notification", "task_notification"}
_FILE_TOOLS = {"Read", "Edit", "Write", "NotebookEdit", "MultiEdit"}


@dataclass
class Action:
    id: str
    turn_id: str | None
    ts: float
    kind: str  # tool | subagent | command | shell | compaction
    tool: str
    description: str = ""
    target: str = ""
    ok: bool = True
    output_size: int = 0
    error_excerpt: str = ""
    tokens: int = 0
    project: str = ""
    session: str = ""
    model: str = ""  # a subagent's own model; empty means the model of the turn

    @property
    def text(self) -> str:
        """The short text that is embedded for this action."""
        parts = [self.tool, self.description, self.target[:200]]
        return " · ".join(p for p in parts if p)


@dataclass
class Turn:
    id: str
    ts: float
    project: str
    session: str
    prompt: str
    reply: str = ""
    tokens: int = 0
    tokens_cached: int = 0
    duration_ms: int = 0
    truncated: bool = False
    compacted: bool = False
    complete: bool = False
    answered: bool = False  # Claude wrote something back, even an error
    actions: list[Action] = field(default_factory=list)
    model_tokens: dict[str, int] = field(default_factory=dict)  # tokens by the model that answered

    @property
    def model(self) -> str:
        """The model that did most of this turn's work, by tokens. Empty when none is recorded."""
        return max(self.model_tokens, key=lambda name: (self.model_tokens[name], name)) if self.model_tokens else ""

    @property
    def kind(self) -> str:
        return "short" if len(self.prompt.strip()) < LIMITS.short_prompt_chars else "normal"

    @property
    def text(self) -> str:
        """The text that is embedded: the prompt plus the start of the reply."""
        return (self.prompt + "\n" + self.reply).strip()


def _parse_ts(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value) / (1000.0 if value > 1e11 else 1.0)
    if isinstance(value, str) and value:
        try:
            from datetime import datetime

            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _text_of(content: Any) -> str:
    """Plain text of a message's content, ignoring images, files and tool blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
        ).strip()
    return ""


def _result_size(content: Any) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict):
                total += len(part.get("text") or "") or len(json.dumps(part, default=str))
            else:
                total += len(str(part))
        return total
    return len(json.dumps(content, default=str)) if content is not None else 0


def _first_strings(value: Any, limit: int = 2) -> str:
    found: list[str] = []
    if isinstance(value, dict):
        for v in value.values():
            if isinstance(v, str) and v.strip():
                found.append(v.strip().splitlines()[0][:160])
                if len(found) >= limit:
                    break
    return " ".join(found)


def describe_tool(name: str, tool_input: Any) -> tuple[str, str, str, str]:
    """Return (kind, tool, description, target) for one tool call."""
    inp = tool_input if isinstance(tool_input, dict) else {}
    if name.startswith("mcp__"):
        bits = name.split("__")
        server = bits[1] if len(bits) > 1 else "mcp"
        return "tool", f"mcp:{server}", bits[-1].replace("_", " "), _first_strings(inp, 1)
    if name == "Bash":
        return "tool", name, str(inp.get("description") or ""), str(inp.get("command") or "")
    if name in _FILE_TOOLS:
        return "tool", name, "", str(inp.get("file_path") or inp.get("notebook_path") or "")
    if name in ("Grep", "Glob"):
        return "tool", name, "", str(inp.get("pattern") or "")
    if name == "WebSearch":
        return "tool", name, "", str(inp.get("query") or "")
    if name == "WebFetch":
        return "tool", name, "", str(inp.get("url") or "")
    if name in ("Agent", "Task"):
        kind = str(inp.get("subagent_type") or "general")
        return "subagent", f"Agent:{kind}", str(inp.get("description") or ""), ""
    if name == "Skill":
        return "tool", name, str(inp.get("skill") or ""), ""
    return "tool", name, "", _first_strings(inp)


class _Session:
    """State while walking one transcript file in order."""

    def __init__(self, project: str, session: str) -> None:
        self.project = project
        self.session = session
        self.turns: list[Turn] = []
        self.loose: list[Action] = []  # actions outside any stored turn
        self.current: Turn | None = None
        self.skipping = False  # inside one of Driftogram's own exchanges
        self.pending: dict[str, Action] = {}  # tool_use id -> action awaiting its result
        self.seen_messages: set[str] = set()
        self.titles: dict[str, tuple[str, str]] = {}  # session id -> (title, source)
        self.skipped: list[str] = []  # ids of entries that hold text nobody typed

    def start_turn(self, entry: dict, prompt: str) -> None:
        last = self.turns[-1] if self.turns else None
        if last is not None and not last.answered and not last.actions:
            self.turns.pop()  # sent and taken back before any reply: the next prompt replaces it
        clipped = prompt[: LIMITS.prompt_chars]
        self.current = Turn(
            id=str(entry.get("uuid") or ""),
            ts=_parse_ts(entry.get("timestamp")),
            project=str(entry.get("cwd") or self.project),
            session=str(entry.get("sessionId") or self.session),
            prompt=redact(clipped),
            truncated=len(prompt) > LIMITS.prompt_chars,
        )
        self.skipping = False
        if self.current.id:
            self.turns.append(self.current)
        else:
            self.current = None

    def add_action(self, action: Action) -> None:
        action.project = self.current.project if self.current else self.project
        action.session = self.session
        action.description = redact(action.description)[:300]
        action.target = redact(action.target)[:400]
        if self.current is not None:
            action.turn_id = self.current.id
            self.current.actions.append(action)
        else:
            self.loose.append(action)


def _not_typed(entry: dict, text: str) -> bool:
    """True when the transcript itself says a program wrote this entry, not the user.

    Only values this reader knows count. A field that is missing or in an unknown shape
    means "typed", so a new Claude Code version never makes real prompts disappear.
    """
    if any(entry.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary", "isVisibleInTranscriptOnly")):
        return True
    if entry.get("promptSource") == "system":
        return True
    origin = entry.get("origin")
    kind = origin.get("kind") if isinstance(origin, dict) else None
    for value in (kind, entry.get("turnOrigin")):
        if isinstance(value, str) and value in _PROGRAM_ORIGINS:
            return True
    return text.startswith(AUTO_OPENINGS)


def _handle_user(s: _Session, entry: dict) -> None:
    message = entry.get("message") or {}
    content = message.get("content")
    ts = _parse_ts(entry.get("timestamp"))

    if isinstance(content, list):
        results = [p for p in content if isinstance(p, dict) and p.get("type") == "tool_result"]
        for part in results:
            action = s.pending.pop(str(part.get("tool_use_id") or ""), None)
            if action is None:
                continue
            action.ok = not part.get("is_error")
            action.output_size = _result_size(part.get("content"))
            if not action.ok:
                action.error_excerpt = redact(_text_of(part.get("content")) or str(part.get("content") or ""))[:200]
            if action.kind == "subagent":
                extra = entry.get("toolUseResult")
                if isinstance(extra, dict):
                    action.tokens = int(extra.get("totalTokens") or 0)
                    resolved = extra.get("resolvedModel")
                    if isinstance(resolved, str) and resolved and not resolved.startswith("<"):
                        action.model = resolved[:80]
        if results:
            return

    text = _text_of(content).strip()
    while True:
        front = _CONTEXT.match(text)
        if not front:
            break
        text = text[front.end():]
    if _not_typed(entry, text):
        if text and entry.get("uuid"):
            s.skipped.append(str(entry["uuid"]))
        return
    if not text:
        return

    tag = _TAG.match(text)
    if tag:
        name = tag.group(1)
        if name in ("command-name", "command-message"):
            m = _COMMAND_NAME.search(text)
            if m:
                s.add_action(Action(str(entry.get("uuid")), None, ts, "command", "/" + m.group(1)))
        elif name == "bash-input":
            m = _BASH_INPUT.search(text)
            if m:
                s.add_action(Action(str(entry.get("uuid")), None, ts, "shell", "!", target=m.group(1).strip()))
        if name in _WRAPPING:
            return

    if text.startswith(NAMING_MARKER) or text.lower() == TRIGGER_WORD:
        s.current = None
        s.skipping = True
        return

    s.start_turn(entry, text)


def _handle_assistant(s: _Session, entry: dict) -> None:
    if entry.get("isSidechain") or s.skipping:
        return
    message = entry.get("message") or {}
    turn = s.current
    ts = _parse_ts(entry.get("timestamp"))
    if turn is not None:
        turn.answered = True

    usage = message.get("usage")
    message_id = str(message.get("id") or entry.get("uuid") or "")
    if turn is not None and isinstance(usage, dict) and message_id not in s.seen_messages:
        s.seen_messages.add(message_id)
        spent = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
        spent += int(usage.get("cache_creation_input_tokens") or 0)
        turn.tokens += spent
        turn.tokens_cached += int(usage.get("cache_read_input_tokens") or 0)
        name = message.get("model")
        if isinstance(name, str) and name and not name.startswith("<"):  # "<synthetic>" is not a model
            turn.model_tokens[name[:80]] = turn.model_tokens.get(name[:80], 0) + max(spent, 1)

    content = message.get("content")
    if not isinstance(content, list):
        return
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text" and turn is not None:
            text = (part.get("text") or "").strip()
            if text:
                turn.reply = redact(text[: LIMITS.reply_chars])
                turn.complete = message.get("stop_reason") == "end_turn"
        elif part.get("type") == "tool_use":
            kind, tool, description, target = describe_tool(str(part.get("name") or "?"), part.get("input"))
            action = Action(str(part.get("id") or ""), None, ts, kind, tool, description, target)
            if not action.id:
                continue
            if turn is not None:
                turn.complete = False
            s.pending[action.id] = action
            s.add_action(action)


def _handle_system(s: _Session, entry: dict) -> None:
    subtype = entry.get("subtype")
    if subtype == "compact_boundary":
        if s.current is not None:
            s.current.compacted = True
        s.add_action(Action(str(entry.get("uuid")), None, _parse_ts(entry.get("timestamp")), "compaction", "compaction"))
    elif subtype == "turn_duration" and s.current is not None:
        s.current.duration_ms = int(entry.get("durationMs") or 0)
        s.current.complete = True


_TITLE_FIELDS = {"custom-title": ("customTitle", "user"), "ai-title": ("aiTitle", "claude")}


def _handle_title(s: _Session, entry: dict) -> None:
    """Claude Code writes a generated title for each session, and a custom one if the user set it."""
    field_name, source = _TITLE_FIELDS[str(entry.get("type"))]
    title = entry.get(field_name) or entry.get("title")
    if not isinstance(title, str) or not title.strip():
        return
    session = str(entry.get("sessionId") or s.session)
    if s.titles.get(session, ("", ""))[1] == "user" and source != "user":
        return  # a title the user chose is never replaced by a generated one
    s.titles[session] = (redact(" ".join(title.split()))[:80], source)


def read_file(path: Path, now: float | None = None) -> tuple[list[Turn], list[Action]]:
    """Read one transcript. Returns the turns that are ready to store and loose actions."""
    turns, loose, _, _ = read_session(path, now)
    return turns, loose


def read_session(
    path: Path, now: float | None = None,
) -> tuple[list[Turn], list[Action], dict[str, tuple[str, str]], list[str]]:
    """Read one transcript: turns ready to store, loose actions, session titles, and the ids
    of entries whose text was written by a program, not typed."""
    now = time.time() if now is None else now
    s = _Session(project=path.parent.name, session=path.stem)
    try:
        handle = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return [], [], {}, []
    with handle:
        for line in handle:
            if not line.endswith("\n"):
                break  # a half-written last line; it is picked up on the next run
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            try:
                kind = entry.get("type")
                if kind == "user":
                    _handle_user(s, entry)
                elif kind == "assistant":
                    _handle_assistant(s, entry)
                elif kind == "system":
                    _handle_system(s, entry)
                elif kind in _TITLE_FIELDS:
                    _handle_title(s, entry)
            except (TypeError, ValueError, AttributeError, KeyError):
                continue  # an entry in a shape this version does not know

    turns = s.turns
    if turns:
        last = turns[-1]
        try:
            idle = now - path.stat().st_mtime
        except OSError:
            idle = float("inf")
        # The last turn may still be running. Keep it only when it is finished or the
        # session has been idle long enough to call it interrupted.
        if not last.complete and idle < LIMITS.idle_seconds:
            turns = turns[:-1]
    for turn in turns:
        if not turn.ts and turn.actions:
            turn.ts = turn.actions[0].ts
    return [t for t in turns if t.ts], s.loose, s.titles, s.skipped


def transcript_files(root: Path) -> Iterator[Path]:
    """Top-level session files. Nested ``subagents`` files are counted on their parent call."""
    if not root.is_dir():
        return
    for project in sorted(root.iterdir()):
        if project.is_dir():
            yield from sorted(project.glob("*.jsonl"))
