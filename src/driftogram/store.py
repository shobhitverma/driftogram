"""The local store: one SQLite file that only the user can read."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from . import config
from .reader import Action, Turn

SCHEMA_VERSION = 9

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS source_file (
  path TEXT PRIMARY KEY, size INTEGER, mtime REAL);
CREATE TABLE IF NOT EXISTS turn (
  id TEXT PRIMARY KEY, ts REAL, project TEXT, session TEXT, prompt TEXT, reply_excerpt TEXT,
  tokens INTEGER, tokens_cached INTEGER, duration_ms INTEGER, kind TEXT, truncated INTEGER,
  flags TEXT DEFAULT '[]', sim_prev REAL, repeat_id INTEGER, model TEXT);
CREATE TABLE IF NOT EXISTS turn_facts (
  turn_id TEXT PRIMARY KEY, tools TEXT, n_actions INTEGER, n_failed INTEGER,
  files_touched INTEGER, n_subagents INTEGER, subagent_tokens INTEGER, compacted INTEGER);
CREATE TABLE IF NOT EXISTS action (
  id TEXT PRIMARY KEY, turn_id TEXT, ts REAL, project TEXT, session TEXT, kind TEXT, tool TEXT,
  description TEXT, target TEXT, ok INTEGER, output_size INTEGER, error_excerpt TEXT,
  tokens INTEGER, text_hash TEXT, flags TEXT DEFAULT '[]', model TEXT);
CREATE TABLE IF NOT EXISTS embedding (
  key TEXT, model TEXT, vector BLOB, PRIMARY KEY (key, model));
CREATE TABLE IF NOT EXISTS topic_model (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, created_at REAL, n_items INTEGER,
  params TEXT, seed INTEGER, active INTEGER DEFAULT 0, embed_model TEXT);
CREATE TABLE IF NOT EXISTS topic (
  model_id INTEGER, topic_id INTEGER, parent_id INTEGER, name TEXT, name_source TEXT,
  keywords TEXT, colour INTEGER, size INTEGER, provisional INTEGER DEFAULT 0,
  centroid BLOB, radius REAL, flags TEXT DEFAULT '[]', hidden INTEGER DEFAULT 0,
  PRIMARY KEY (model_id, topic_id));
CREATE TABLE IF NOT EXISTS assignment (
  model_id INTEGER, item_id TEXT, topic_id INTEGER, sub_id INTEGER, x REAL, y REAL,
  dist REAL, fitted INTEGER DEFAULT 0, PRIMARY KEY (model_id, item_id));
CREATE TABLE IF NOT EXISTS topic_day (
  model_id INTEGER, topic_id INTEGER, day TEXT, turns INTEGER, tokens INTEGER,
  PRIMARY KEY (model_id, topic_id, day));
CREATE TABLE IF NOT EXISTS saved_view (
  id INTEGER PRIMARY KEY AUTOINCREMENT, page TEXT, name TEXT, filters TEXT, keywords TEXT,
  created_at REAL, name_source TEXT);
CREATE TABLE IF NOT EXISTS session (id TEXT PRIMARY KEY, title TEXT, title_source TEXT);
CREATE TABLE IF NOT EXISTS turn_usage (
  turn_id TEXT, model TEXT, source TEXT, input INTEGER, output INTEGER, cache_write INTEGER,
  cache_write_1h INTEGER, cache_read INTEGER, PRIMARY KEY (turn_id, model, source));
CREATE TABLE IF NOT EXISTS history_day (
  day TEXT, project TEXT, dim TEXT, key TEXT, turns INTEGER DEFAULT 0, actions INTEGER DEFAULT 0,
  failed INTEGER DEFAULT 0, tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0, PRIMARY KEY (day, project, dim, key));
CREATE TABLE IF NOT EXISTS auto_turn (
  id TEXT PRIMARY KEY, ts REAL, project TEXT, session TEXT, prompt TEXT, reply_excerpt TEXT,
  tokens INTEGER, tokens_cached INTEGER, duration_ms INTEGER, kind TEXT, truncated INTEGER,
  model TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS session_note (
  session TEXT PRIMARY KEY, model TEXT, version INTEGER, turns INTEGER, made_at REAL, monitors TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS monitor_hit (
  key TEXT, session TEXT, monitor TEXT, level TEXT, turn_id TEXT, evidence TEXT, made_at REAL,
  PRIMARY KEY (key, session));
CREATE TABLE IF NOT EXISTS guard_hit (
  key TEXT, action_id TEXT, guardrail TEXT, level TEXT, ts REAL, session TEXT, project TEXT, tool TEXT,
  target TEXT, how TEXT, outcome TEXT, PRIMARY KEY (key, action_id));
CREATE TABLE IF NOT EXISTS auto_rule (
  id INTEGER PRIMARY KEY AUTOINCREMENT, opening TEXT UNIQUE, source TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS action_turn ON action (turn_id);
CREATE INDEX IF NOT EXISTS action_hash ON action (text_hash);
CREATE INDEX IF NOT EXISTS turn_ts ON turn (ts);
CREATE INDEX IF NOT EXISTS assignment_item ON assignment (item_id);
"""


# The columns a turn keeps when it is set aside as an automatic prompt, and gets back if restored.
_TURN_COLUMNS = "id, ts, project, session, prompt, reply_excerpt, tokens, tokens_cached, duration_ms, kind, truncated, model"


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def _restrict(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass  # not supported on every filesystem


def _lock_is_stale(lock: Path) -> bool:
    """A lock is stale when the process that wrote it is gone, or it is older than ten minutes."""
    try:
        if time.time() - lock.stat().st_mtime > 600:
            return True
        pid = int(lock.read_text().strip() or 0)
    except (OSError, ValueError):
        return True
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (PermissionError, OSError):
        return False  # it exists but belongs to someone else, or the platform cannot tell
    return False


def _subagent_tokens(t: Turn) -> int:
    """What the turn's subagents used. A run with no usage recorded counts what its result gave."""
    return t.subagent_tokens or sum(a.tokens for a in t.actions if a.kind == "subagent")


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.dir = (path.parent if path else config.home())
        self.dir.mkdir(parents=True, exist_ok=True)
        _restrict(self.dir, 0o700)
        self.path = path or self.dir / "driftogram.db"
        self._compacted: float | None = None
        fresh = not self.path.exists()
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(_SCHEMA)
        if fresh:
            _restrict(self.path, 0o600)
        self.rewritten = 0  # prompts whose text a newer reading replaced, in this run
        try:
            self._migrate()
        except BaseException:
            self.db.close()  # a store that cannot be opened must not hold the file open
            raise

    # ------------------------------------------------------------------ housekeeping
    def _migrate(self) -> None:
        version = int(self.get("schema_version", "0") or 0)
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"This store was written by a newer Driftogram (schema {version}). Upgrade Driftogram."
            )
        # 2 adds turn.sim_prev (similarity to the previous turn of the session); 5 adds
        # turn.repeat_id (the group of an ask that comes back in several sessions).
        # Columns are looked for on every open of an existing store, not only when the version
        # number is behind: a column added without a new number would otherwise never arrive.
        if version > 0:
            columns = {r["name"] for r in self.db.execute("PRAGMA table_info(turn)")}
            for name, kind in (("sim_prev", "REAL"), ("repeat_id", "INTEGER"), ("model", "TEXT")):
                if name not in columns:
                    self.db.execute(f"ALTER TABLE turn ADD COLUMN {name} {kind}")
            if "cost" not in {r["name"] for r in self.db.execute("PRAGMA table_info(history_day)")}:
                self.db.execute("ALTER TABLE history_day ADD COLUMN cost REAL DEFAULT 0")  # an estimate in dollars
            if "model" not in {r["name"] for r in self.db.execute("PRAGMA table_info(action)")}:
                self.db.execute("ALTER TABLE action ADD COLUMN model TEXT")
        # 3 adds the session table (titles). It is created above, so there is nothing to alter;
        # titles are filled in as session files are next read.
        # 6 adds turn.model (the model that answered) and 7 adds action.model (a subagent's own
        # model). Turns stored earlier get them when their session file is read again; a turn
        # whose file Claude Code has deleted stays without one.
        # 8 adds auto_turn and auto_rule: prompts a program wrote are kept apart from turns.
        # Reading every session again finds the ones the transcript itself marks.
        # 9 has no new tables. The reader changed: a prompt behind editor context, or one that
        # opens with the user's own tag, is now kept, and a prompt taken back before any reply
        # is not a turn. Reading again finds the first two; the third is removed here.
        if 0 < version < 9:
            self.db.execute("DELETE FROM source_file")  # read every session again
            gone = [r["id"] for r in self.db.execute(
                "SELECT a.id FROM turn a WHERE COALESCE(a.tokens, 0) = 0 AND COALESCE(a.reply_excerpt, '') = ''"
                " AND a.model IS NULL AND NOT EXISTS (SELECT 1 FROM action x WHERE x.turn_id = a.id)"
                " AND EXISTS (SELECT 1 FROM turn b WHERE b.session = a.session AND b.ts > a.ts)")]
            for i in range(0, len(gone), 500):
                chunk = gone[i : i + 500]
                self._delete_detail(f"id IN ({','.join('?' * len(chunk))})", chunk)
            if gone:
                self.set("refit_asks", "1")  # the topics were found with these turns in them
        # 4 adds history_day, the long-term summary. It is created above and filled on the next run.
        if version != SCHEMA_VERSION:
            self.set("schema_version", str(SCHEMA_VERSION))

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
        self.db.commit()

    @contextmanager
    def refresh_lock(self) -> Iterator[bool]:
        """Only one run refreshes at a time. Yields False when another run holds the lock."""
        lock = self.dir / "refresh.lock"
        try:
            if lock.exists() and _lock_is_stale(lock):
                lock.unlink()  # left behind by a run that was killed, such as a hook at session end
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except (FileExistsError, OSError):
            yield False
            return
        try:
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            yield True
        finally:
            try:
                lock.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------ ingestion
    def file_changed(self, path: Path) -> bool:
        try:
            stat = path.stat()
        except OSError:
            return False
        row = self.db.execute("SELECT size, mtime FROM source_file WHERE path=?", (str(path),)).fetchone()
        return row is None or row["size"] != stat.st_size or abs(row["mtime"] - stat.st_mtime) > 1e-6

    def mark_file(self, path: Path) -> None:
        try:
            stat = path.stat()
        except OSError:
            return
        self.db.execute("INSERT OR REPLACE INTO source_file VALUES (?,?,?)", (str(path), stat.st_size, stat.st_mtime))

    def add_turns(self, turns: Iterable[Turn]) -> int:
        """Store turns and their actions. Idempotent: an id already present is left alone."""
        added = 0
        for t in turns:
            if self.db.execute("SELECT 1 FROM auto_turn WHERE id=?", (t.id,)).fetchone():
                self.add_actions(t.actions)  # an automatic prompt is not a turn; what was done still counts
                continue
            cur = self.db.execute(
                "INSERT OR IGNORE INTO turn (id, ts, project, session, prompt, reply_excerpt, tokens,"
                " tokens_cached, duration_ms, kind, truncated, model) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (t.id, t.ts, t.project, t.session, t.prompt, t.reply, t.tokens, t.tokens_cached,
                 t.duration_ms, t.kind, int(t.truncated), t.model or None),
            )
            if not cur.rowcount:
                had_prompt = self.db.execute("SELECT prompt FROM turn WHERE id=?", (t.id,)).fetchone()["prompt"]
                if t.model:  # stored before models were kept: fill it in
                    self.db.execute("UPDATE turn SET model=? WHERE id=? AND model IS NULL", (t.model, t.id))
                # A prompt this version reads differently (context taken off its front): the new
                # text replaces the old, and its place among the topics is worked out again.
                if t.prompt != had_prompt:
                    self.db.execute("UPDATE turn SET prompt=?, kind=?, truncated=? WHERE id=?", (t.prompt, t.kind, int(t.truncated), t.id))
                    self.db.execute("DELETE FROM embedding WHERE key=?", (t.id,))
                    self.db.execute("DELETE FROM assignment WHERE item_id=?", (t.id,))
                    self.rewritten += 1
                # The transcript is the record: a later reading replaces what was stored, whether
                # the reply was still arriving then or an earlier version counted differently.
                # A reading with nothing in it (a copy cut short) does not wipe one that had.
                had = self.db.execute("SELECT tokens FROM turn WHERE id=?", (t.id,)).fetchone()
                if t.tokens or not (had["tokens"] or 0):
                    self.db.execute("UPDATE turn SET tokens=?, tokens_cached=? WHERE id=?", (t.tokens, t.tokens_cached, t.id))
                    self.db.execute("UPDATE turn_facts SET subagent_tokens=? WHERE turn_id=?", (_subagent_tokens(t), t.id))
                    self._set_usage(t)
                for a in t.actions:
                    if a.model:
                        self.db.execute("UPDATE action SET model=? WHERE id=? AND model IS NULL", (a.model, a.id))
                continue
            added += 1
            tools = sorted({a.tool for a in t.actions if a.kind in ("tool", "subagent")})
            files = {a.target for a in t.actions if a.tool in ("Read", "Edit", "Write", "NotebookEdit", "MultiEdit")}
            subagents = [a for a in t.actions if a.kind == "subagent"]
            self.db.execute(
                "INSERT OR REPLACE INTO turn_facts VALUES (?,?,?,?,?,?,?,?)",
                (t.id, json.dumps(tools), len([a for a in t.actions if a.kind != "compaction"]),
                 sum(1 for a in t.actions if not a.ok), len(files), len(subagents),
                 _subagent_tokens(t), int(t.compacted)),
            )
            self._set_usage(t)
            self.add_actions(t.actions)
        self.db.commit()
        return added

    def drop_unread(self, sessions: Iterable[str], given: Iterable[str]) -> int:
        """Remove stored turns of these sessions that a fresh reading of their transcripts no
        longer gives. Turns whose transcript is gone cannot be checked and are left alone."""
        read, kept = frozenset(sessions), frozenset(given)
        stale = [r["id"] for r in self.db.execute("SELECT id, session FROM turn") if r["session"] in read and r["id"] not in kept]
        for i in range(0, len(stale), 500):
            chunk = stale[i : i + 500]
            self._delete_detail(f"id IN ({','.join('?' * len(chunk))})", chunk)
        return len(stale)

    def _set_usage(self, t: Turn) -> None:
        self.db.execute("DELETE FROM turn_usage WHERE turn_id=?", (t.id,))
        for source, usage in (("turn", t.usage), ("subagent", t.sub_usage)):
            for name, row in usage.items():
                self.db.execute("INSERT OR REPLACE INTO turn_usage VALUES (?,?,?,?,?,?,?,?)", (t.id, name, source, *row))

    def set_titles(self, titles: dict[str, tuple[str, str]]) -> None:
        """Record session titles. A title the user chose is never replaced by a generated one."""
        for session, (title, source) in titles.items():
            row = self.db.execute("SELECT title_source FROM session WHERE id=?", (session,)).fetchone()
            if row is not None and row["title_source"] == "user" and source != "user":
                continue
            self.db.execute("INSERT OR REPLACE INTO session VALUES (?,?,?)", (session, title, source))

    def add_actions(self, actions: Iterable[Action]) -> int:
        added = 0
        for a in actions:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO action (id, turn_id, ts, project, session, kind, tool, description,"
                " target, ok, output_size, error_excerpt, tokens, text_hash, model) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (a.id, a.turn_id, a.ts, a.project, a.session, a.kind, a.tool, a.description, a.target,
                 int(a.ok), a.output_size, a.error_excerpt, a.tokens, text_hash(a.text), a.model or None),
            )
            added += cur.rowcount
        return added

    # ------------------------------------------------------------------ automatic prompts
    def set_aside(self, ids: Iterable[str], reason: str) -> int:
        """Move turns out of the history into ``auto_turn``. Returns how many were moved.

        A prompt a program wrote is not an ask. Its row, its facts and its actions are kept, so
        the choice can be undone even after Claude Code has deleted the transcript; its vector
        and its place in the topics go. An action whose turn is set aside shows as belonging to none.
        """
        moved = 0
        for turn_id in ids:
            cur = self.db.execute(
                f"INSERT OR IGNORE INTO auto_turn ({_TURN_COLUMNS}, reason) SELECT {_TURN_COLUMNS}, ? FROM turn WHERE id=?",
                (reason, turn_id))
            if not cur.rowcount:
                continue
            moved += 1
            session = self.db.execute("SELECT session FROM turn WHERE id=?", (turn_id,)).fetchone()["session"]
            self.db.execute("DELETE FROM turn WHERE id=?", (turn_id,))
            self.db.execute("DELETE FROM embedding WHERE key=?", (turn_id,))
            self.db.execute("DELETE FROM assignment WHERE item_id=?", (turn_id,))
            # Its neighbours in the session changed: "going in circles" is worked out again for them.
            self.db.execute("UPDATE turn SET sim_prev=NULL WHERE session=?", (session,))
        self.db.commit()
        return moved

    def restore(self, reason: str) -> int:
        """Put back the turns set aside for this reason. Returns how many came back."""
        cur = self.db.execute(
            f"INSERT OR IGNORE INTO turn ({_TURN_COLUMNS}) SELECT {_TURN_COLUMNS} FROM auto_turn WHERE reason=?", (reason,))
        self.db.execute("DELETE FROM auto_turn WHERE reason=?", (reason,))
        self.db.commit()
        return cur.rowcount

    # ------------------------------------------------------------------ embeddings
    def missing_embeddings(self, keys: list[str], model: str) -> list[str]:
        have: set[str] = set()
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.db.execute(
                f"SELECT key FROM embedding WHERE model=? AND key IN ({marks})", (model, *chunk)
            )
            have.update(r["key"] for r in rows)
        seen: set[str] = set()
        out = []
        for k in keys:
            if k not in have and k not in seen:
                seen.add(k)
                out.append(k)
        return out

    def put_embeddings(self, keys: list[str], vectors: np.ndarray, model: str) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO embedding VALUES (?,?,?)",
            [(k, model, np.asarray(v, dtype=np.float32).tobytes()) for k, v in zip(keys, vectors)],
        )
        self.db.commit()

    def get_embeddings(self, keys: list[str], model: str) -> np.ndarray:
        found: dict[str, np.ndarray] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for r in self.db.execute(
                f"SELECT key, vector FROM embedding WHERE model=? AND key IN ({marks})", (model, *chunk)
            ):
                found[r["key"]] = np.frombuffer(r["vector"], dtype=np.float32)
        if not keys:
            return np.zeros((0, 0), dtype=np.float32)
        return np.vstack([found[k] for k in keys])

    # ------------------------------------------------------------------ reads
    def rows(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def count(self, table: str) -> int:
        return int(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def active_model(self, kind: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM topic_model WHERE kind=? AND active=1 ORDER BY id DESC LIMIT 1", (kind,)
        ).fetchone()

    # ------------------------------------------------------------------ forgetting
    def forget(self, project: str | None = None, before: float | None = None, everything: bool = False) -> int:
        """Delete stored history. Returns the number of turns removed."""
        if everything:
            n = self.count("turn")
            for table in ("turn", "turn_facts", "turn_usage", "session_note", "monitor_hit", "guard_hit", "action", "embedding", "topic_model", "topic",
                          "assignment", "topic_day", "saved_view", "source_file", "session", "history_day",
                          "auto_turn", "auto_rule"):
                self.db.execute(f"DELETE FROM {table}")
            self.set("forget_rules", "[]")
            self.set("note_instructions", "[]")  # what you told Claude, grouped from the notes
            self.set("note_troubles", "[]")  # and the trouble that came back
            self.set("compacted_before", "")
            self._compacted = 0.0
            self.db.commit()
            self.db.execute("VACUUM")
            return n
        where: list[str] = []
        args: list[Any] = []
        if project:
            where.append("(project=? OR project LIKE ?)")
            args += [project, project.rstrip("/") + "/%"]
        if before is not None:
            where.append("ts<?")
            args.append(before)
        if not where:
            return 0
        clause = " AND ".join(where)
        # A model's note on a session describes all of it. When part of a session is forgotten,
        # the note goes too; the session is read again from what is left, if you ask.
        touched = [r["session"] for r in self.db.execute(f"SELECT DISTINCT session FROM turn WHERE {clause}", args)]
        ids = self._delete_detail(clause, args)
        self.db.execute(f"DELETE FROM guard_hit WHERE {clause}", args)  # what the guardrails caught in it goes too
        for i in range(0, len(touched), 500):
            chunk = touched[i : i + 500]
            marks = ",".join("?" * len(chunk))
            self.db.execute(f"DELETE FROM session_note WHERE session IN ({marks})", chunk)
            self.db.execute(f"DELETE FROM monitor_hit WHERE session IN ({marks})", chunk)
        # Forgetting also removes the long-term summary of what was forgotten.
        summary, summary_args = [], []
        if project:
            summary.append("(project=? OR project LIKE ?)")
            summary_args += [project, project.rstrip("/") + "/%"]
        if before is not None:
            summary.append("day<?")
            summary_args.append(time.strftime("%Y-%m-%d", time.localtime(before)))
        self.db.execute(f"DELETE FROM history_day WHERE {' AND '.join(summary)}", summary_args)
        # Forgotten transcripts must not be read back in on the next run.
        rules = json.loads(self.get("forget_rules", "[]") or "[]")
        rules.append({"project": project, "before": before})
        self.set("forget_rules", json.dumps(rules))
        self.db.commit()
        self.db.execute("VACUUM")
        return len(ids)

    def _delete_detail(self, clause: str, args: list[Any]) -> list[str]:
        """Delete turns and actions matching the clause, with everything that hangs off them."""
        ids = [r["id"] for r in self.db.execute(f"SELECT id FROM turn WHERE {clause}", args)]
        self.db.execute(f"DELETE FROM action WHERE {clause}", args)
        self.db.execute(f"DELETE FROM turn WHERE {clause}", args)
        self.db.execute(f"DELETE FROM auto_turn WHERE {clause}", args)  # prompts set aside go the same way
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            self.db.execute(f"DELETE FROM turn_facts WHERE turn_id IN ({marks})", chunk)
            self.db.execute(f"DELETE FROM turn_usage WHERE turn_id IN ({marks})", chunk)
            self.db.execute(f"DELETE FROM embedding WHERE key IN ({marks})", chunk)
            self.db.execute(f"DELETE FROM assignment WHERE item_id IN ({marks})", chunk)
        self.db.execute("DELETE FROM turn_facts WHERE turn_id NOT IN (SELECT id FROM turn)"
                        " AND turn_id NOT IN (SELECT id FROM auto_turn)")
        self.db.execute("DELETE FROM turn_usage WHERE turn_id NOT IN (SELECT id FROM turn)"
                        " AND turn_id NOT IN (SELECT id FROM auto_turn)")
        # A model's notes on a session go when its last turn does.
        self.db.execute("DELETE FROM session_note WHERE session NOT IN (SELECT session FROM turn)")
        self.db.execute("DELETE FROM monitor_hit WHERE session NOT IN (SELECT session FROM turn)")
        # What a guardrail caught is kept as long as the turns around it are.
        self.db.execute("DELETE FROM guard_hit WHERE action_id NOT IN (SELECT id FROM action)"
                        " AND ts < (SELECT COALESCE(MIN(ts), 0) FROM turn)")
        self.db.execute("DELETE FROM embedding WHERE length(key)=40 AND key NOT IN (SELECT text_hash FROM action)")
        self.db.execute("DELETE FROM assignment WHERE item_id NOT IN (SELECT id FROM turn) AND item_id NOT IN (SELECT text_hash FROM action)")
        self.db.execute("DELETE FROM session WHERE id NOT IN (SELECT session FROM turn) AND id NOT IN (SELECT session FROM action)")
        return ids

    def drop_detail_before(self, cutoff: float) -> int:
        """Drop turns and actions older than the cutoff, keeping their long-term summary.

        Unlike ``forget``, this leaves ``history_day`` alone. The cutoff is remembered, so
        transcripts that are still on disk are not read back in.
        """
        if not self.db.execute("SELECT 1 FROM turn WHERE ts<? UNION ALL SELECT 1 FROM action WHERE ts<?"
                               " UNION ALL SELECT 1 FROM auto_turn WHERE ts<? LIMIT 1", (cutoff, cutoff, cutoff)).fetchone():
            self._compacted = max(self.compacted_before(), cutoff)
            self.set("compacted_before", repr(self._compacted))
            return 0
        ids = self._delete_detail("ts<?", [cutoff])
        self._compacted = max(self.compacted_before(), cutoff)
        self.set("compacted_before", repr(self._compacted))
        self.db.commit()
        if len(ids) >= 500:
            self.db.execute("VACUUM")
        return len(ids)

    def reopen_detail(self, cutoff: float) -> None:
        """The person asked to keep turns for longer: read back what is still on disk from the
        new cutoff on. Their daily counts are worked out again from the turns, so nothing is
        counted twice."""
        self._compacted = min(self.compacted_before(), cutoff)
        self.set("compacted_before", repr(self._compacted))
        self.db.execute("DELETE FROM source_file")  # read every session again
        self.db.commit()

    def compacted_before(self) -> float:
        if self._compacted is None:
            self._compacted = float(self.get("compacted_before") or 0)
        return self._compacted

    def is_forgotten(self, project: str, ts: float) -> bool:
        if ts < self.compacted_before():
            return True
        for rule in json.loads(self.get("forget_rules", "[]") or "[]"):
            p, before = rule.get("project"), rule.get("before")
            in_project = p is None or project == p or project.startswith(p.rstrip("/") + "/")
            in_time = before is None or ts < before
            if in_project and in_time:
                return True
        return False


def jdump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
