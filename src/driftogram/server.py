"""Serve the page from this computer only, for as long as the command runs."""

from __future__ import annotations

import gc
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import build, config, naming, pipeline, render
from .config import LIMITS
from .store import Store, jdump

MAX_BODY = 2_000_000
_ROUGH = re.compile(r"\b(f+u+c+k\w*|s+h+i+t+\w*|damn\w*|wtf|bullshit|crap\w*|bitch\w*|ass(hole)?|idiot\w*|stupid)\b", re.IGNORECASE)


def build_page(store: Store, project: str | None, names: str, name_model: str,
               sessions: list[str] | None = None) -> tuple[bytes, dict[str, int]]:
    """Build the live page and its headline numbers."""
    data = build.build(store, project, sessions=sessions)
    data["meta"]["naming"] = names
    data["meta"]["nameModel"] = name_model
    from . import notes

    data["meta"]["answers"] = notes.answers_state(store)
    from . import ai

    chosen = ai.load()
    data["meta"]["ai"] = {"set": chosen is not None, "label": chosen.label.split(" at ")[0] if chosen else "",
                          "remote": bool(chosen and chosen.url and not ai.is_local(chosen.url)), "providers": ai.PROVIDERS}
    if project is None and not sessions:  # skills that fit are about the whole history
        from . import suggest

        data["skills"] = suggest.state(store)
    stats = {
        "turns": data["asks"]["n"], "actions": data["actions"]["n"],
        "topics": sum(1 for t in data["asks"]["topics"] if t["parent"] == -1 and not t["provisional"]),
        "flags": len(data["asks"]["flagList"]) + len(data["actions"]["flagList"]),
        "flags_asks": len(data["asks"]["flagList"]), "flags_actions": len(data["actions"]["flagList"]),
    }
    return render.render_page(data, live=True).encode("utf-8"), stats


# The share of a first run that each step takes, as measured on real histories: embedding
# what Claude did is most of it. Steps that do the same job for a later run share a place.
_STEPS: dict[str, tuple[float, float]] = {}
_at = 0.0
for _names, _share in ((("Reading",), 0.10), (("Downloading",), 0.02), (("Embedding turns",), 0.12),
                       (("Embedding actions",), 0.50), (("Finding topics", "Placing new turns"), 0.08),
                       (("Finding action groups", "Placing new actions"), 0.08), (("Naming",), 0.05), (("Building",), 0.05)):
    for _name in _names:
        _STEPS[_name] = (_at, _share)
    _at += _share


class Progress:
    """What the command is doing, for the page to show while it waits."""

    def __init__(self, ready: bool = False, clock: Callable[[], float] = time.time) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._started = clock()
        self._step_started = (self._started, 0)  # when the current step began, and how far along it was
        self._overall = 0.0  # how far the whole run is; it only goes forward
        self._plan: list[tuple[str, float]] = []  # the steps still to come and the seconds each should take, once that is known
        self._rate = 1.0  # how this computer compares with the plan, measured on a counted step
        self._state: dict[str, Any] = {"phase": "Starting", "done": 0, "total": 0, "ready": ready, "error": "",
                                       "steps": []}

    def update(self, phase: str, done: int = 0, total: int = 0) -> None:
        with self._lock:
            if phase != self._state["phase"]:
                if self._state["phase"] != "Starting":
                    self._state["steps"].append(self._state["phase"])
                self._step_started = (self._clock(), int(done))
            self._state.update(phase=phase, done=int(done), total=int(total))

    def plan(self, turns: int, actions: int) -> None:
        """Say how much there is to do, once the sessions are read: the estimate is then made from the
        work itself, not from fixed shares of the bar, so a long history is not promised a short wait."""
        t = config.TIMING
        with self._lock:
            self._plan = [("Embedding turns", turns * t.per_turn), ("Embedding actions", actions * t.per_action),
                          ("Finding topics", t.fit + turns * t.fit_per_turn), ("Placing new turns", 0.0),
                          ("Finding action groups", (t.fit + actions * t.fit_per_action) if actions else 0.0),
                          ("Naming", t.naming), ("Looking for skills", t.skills), ("Building", t.build + turns * t.build_per_turn)]

    def _left(self, now: float, began: float, part: float | None) -> float | None:
        """Seconds left by the plan: the rest of this step, and the steps after it at this computer's measured pace."""
        phase = self._state["phase"]
        at = next((k for k, (name, _) in enumerate(self._plan) if phase.startswith(name)), None)
        if at is None:
            return None
        spent, planned = now - began, self._plan[at][1]
        if part is not None and part >= 0.1 and spent >= 2 and planned > 0 and self._plan[at][0].startswith("Embedding"):
            self._rate = min(4.0, max(0.25, (spent / part) / planned))
        this = (spent / part - spent) if part is not None and part >= 0.1 else max(planned * (self._rate if self._plan[at][0].startswith("Finding") else 1.0) - spent, min(planned, 3.0))
        scaled = sum(seconds * (self._rate if name.startswith(("Embedding", "Finding")) else 1.0) for name, seconds in self._plan[at + 1:])
        return this + scaled

    def finish(self) -> None:
        with self._lock:
            self._state["ready"] = True

    def fail(self, message: str) -> None:
        with self._lock:
            self._state["error"] = message

    @property
    def ready(self) -> bool:
        with self._lock:
            return bool(self._state["ready"])

    def snapshot(self) -> dict[str, Any]:
        """The state, with the seconds so far and, for a counted step, an estimate of what is left."""
        with self._lock:
            now, (began, first) = self._clock(), self._step_started
            done, total = self._state["done"], self._state["total"]
            left = None
            if total > 0 and done - first >= 0.1 * (total - first) and done > first and now > began:
                left = int(round((now - began) * (total - done) / (done - first)))
            # One figure for the whole run. A step that cannot be counted creeps forward with time.
            place = next((v for k, v in _STEPS.items() if self._state["phase"].startswith(k)), None)
            if place is not None:
                part = done / total if total > 0 else min(0.9, 1.0 - math.exp(-(now - began) / 15.0))
                self._overall = max(self._overall, min(0.99, place[0] + place[1] * part))
            elapsed = now - self._started
            left_all = None
            planned = self._left(now, began, done / total if total > 0 else None) if self._plan else None
            if planned is not None:  # by the work that is left
                left_all = int(round(planned))
                self._overall = max(self._overall, min(0.99, elapsed / (elapsed + planned))) if elapsed > 0 else self._overall
            elif not self._plan and self._overall >= 0.25 and elapsed >= 5:  # nothing is known of the size yet: only once well in
                left_all = int(round(elapsed * (1.0 - self._overall) / self._overall))
            return dict(self._state, steps=list(self._state["steps"]), elapsed=int(elapsed), left=left,
                        overall=round(self._overall, 4), left_all=left_all)


class App:
    """What the page can ask the local command to do."""

    def __init__(self, open_store: Callable[[], Store], project: str | None, names: str, name_model: str,
                 progress: Progress | None = None, sessions: list[str] | None = None) -> None:
        self.sessions = sessions
        self.progress = progress or Progress(ready=True)
        self.open_store = open_store
        self.project = project
        self.names = names  # "claude" or "keywords"
        self.name_model = name_model
        self.lock = threading.Lock()
        self._page: tuple[tuple, bytes] | None = None
        self._page_lock = threading.Lock()
        self.stats: dict[str, int] = {}
        self.model: Any = None  # the local AI model, kept ready between questions (made on first use)
        self.kept_auto = False  # the choice to read by itself, carried over a change of model
        self.news: Any = None  # the reading of the announcements file that this run started, if it did
        self.actions_pending = False  # the page opened on the prompts; what Claude did is still being embedded
        self.auto_tried = 0.0  # when a read last started by itself; a user's Stop sets it far ahead
        self.reading: dict[str, Any] = {"running": False, "done": 0, "total": 0, "stopped": "", "read": 0, "stop": False, "started": 0.0}
        self._samples: list[str] = []
        self._samples_at = 0.0
        self._facts: dict[str, int] = {}
        self._facts_at = 0.0

    def facts(self) -> dict[str, int]:
        """What has been read so far, for the waiting page: counts, and the date of the first turn.

        Best effort, like ``samples``, and nothing when the command was limited to a project or
        a session.
        """
        if self.project or self.sessions:
            return {}
        now = time.time()
        if now - self._facts_at < 2.0:
            return self._facts
        self._facts_at = now
        path = config.home() / "driftogram.db"
        if not path.exists():
            return self._facts
        try:
            db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)
            try:
                turns, sessions, since = db.execute("SELECT COUNT(*), COUNT(DISTINCT session), MIN(ts) FROM turn").fetchone()
                actions = db.execute("SELECT COUNT(*) FROM action").fetchone()[0]
            finally:
                db.close()
            if turns:
                self._facts = {"turns": int(turns), "sessions": int(sessions), "actions": int(actions), "since": int(since or 0)}
        except sqlite3.Error:
            pass
        return self._facts

    def samples(self) -> list[str]:
        """The openings of a few recent prompts, for the waiting page to animate.

        Best effort. The store is read with its own read-only connection while the workers
        write to it; if that fails, or nothing has been read yet, the list stays as it was.
        Nothing is returned when the command was limited to a project or a session, so the
        waiting page never shows text from outside what was asked for.
        """
        if self.project or self.sessions:
            return []
        now = time.time()
        if len(self._samples) >= 40 or now - self._samples_at < 2.0:
            return self._samples
        self._samples_at = now
        path = config.home() / "driftogram.db"
        if not path.exists():
            return self._samples
        try:
            db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)
            try:
                rows = db.execute(
                    "SELECT prompt FROM turn WHERE length(prompt) >= 12 ORDER BY ts DESC LIMIT 120").fetchall()
            finally:
                db.close()
            # Shown large on a screen others may see: nothing sworn, nothing that is a notice or a paste.
            calm = [" ".join(str(r[0]).split()) for r in rows if r[0] and not _ROUGH.search(str(r[0])) and not str(r[0]).lstrip().startswith(("<", "[", "/"))]
            self._samples = [text[:64] for text in calm][:60]
        except sqlite3.Error:
            pass
        return self._samples

    def _stamp(self, store: Store) -> tuple:
        """Changes whenever anything the page shows has changed."""
        row = store.db.execute(
            "SELECT (SELECT COUNT(*) FROM turn), (SELECT COUNT(*) FROM action), (SELECT COUNT(*) FROM assignment),"
            " (SELECT COALESCE(SUM(id), 0) FROM topic_model WHERE active=1), (SELECT COUNT(*) FROM topic),"
            " (SELECT COALESCE(MAX(id), 0) FROM saved_view), (SELECT COUNT(*) FROM saved_view),"
            " (SELECT COALESCE(SUM(length(title)), 0) FROM session)").fetchone()
        return tuple(row)

    def invalidate(self) -> None:
        with self._page_lock:
            self._page = None

    def page(self, force: bool = False) -> bytes:
        """The page as bytes. Built once and kept until the store changes, so reloading is cheap."""
        if not self.progress.ready and not force:
            return render.render_progress(self.theme()).encode("utf-8")
        with self._page_lock:
            store = self.open_store()
            try:
                stamp = self._stamp(store)
                if self._page is not None and self._page[0] == stamp:
                    return self._page[1]
                if os.environ.get("DRIFTOGRAM_INPROCESS"):
                    body, self.stats = build_page(store, self.project, self.names, self.name_model, self.sessions)
                else:  # in a worker, so this long-lived process only ever holds the finished page
                    from .worker import build_page_in_worker

                    store.db.commit()
                    body, self.stats = build_page_in_worker(self.project, self.names, self.name_model, self.sessions)
                self._page = (stamp, body)
            finally:
                store.close()
            gc.collect()  # the build makes a lot of short-lived objects; give them back now
            return body

    def text(self, page: str, ids: list[str]) -> dict:
        store = self.open_store()
        try:
            return build.texts_for(store, "asks" if page == "asks" else "actions", ids[:500])
        finally:
            store.close()

    def theme(self) -> str:
        """The colour mode chosen on any page: auto, light or dark. Best effort while workers write."""
        try:
            store = self.open_store()
            try:
                value = store.get("theme", "auto")
            finally:
                store.close()
        except Exception:
            return "auto"
        return value if value in ("light", "dark") else "auto"

    def set_pays(self, body: dict) -> dict:
        """Keep how the person pays: a flat monthly fee, or for what they use. It changes only how cost is worded."""
        how = body.get("pays")
        if how not in ("flat", "usage"):
            raise ValueError("pays must be flat or usage")
        store = self.open_store()
        try:
            store.set("pays", how)
        finally:
            store.close()
        self.invalidate()
        return {"pays": how}

    def set_theme(self, body: dict) -> dict:
        """Keep the colour mode, so the waiting page and the next run open in it."""
        mode = body.get("theme")
        if mode not in ("auto", "light", "dark"):
            raise ValueError("theme must be auto, light or dark")
        store = self.open_store()
        try:
            store.set("theme", mode)
        finally:
            store.close()
        self.invalidate()
        return {"theme": mode}

    def choose_naming(self, body: dict) -> dict:
        """The answer to the page's offer: have Claude name the topics, or keep keyword names."""
        mode = "claude" if body.get("mode") == "claude" else "keywords"
        with self.lock:
            store = self.open_store()
            try:
                store.set("names", mode)
                store.set("name_model", self.name_model)
                self.names = mode
                named, error = 0, ""
                if mode == "claude":
                    for kind in pipeline.KINDS:
                        result = naming.name_topics(store, kind, None, self.name_model)
                        named += len(result.names)
                        error = error or result.error
                self._page = None
                return {"mode": mode, "named": named, "error": error}
            finally:
                store.close()

    def similar(self, body: dict) -> dict:
        """Turns most like one the page names. Uses stored vectors only."""
        from . import search

        store = self.open_store()
        try:
            return {"hits": search.similar(store, str(body.get("id", "")))}
        finally:
            store.close()

    def search(self, body: dict) -> dict:
        """Turns closest in meaning to what was typed. The model is loaded in a worker and let go."""
        from . import search

        query = str(body.get("q", ""))[:500]
        if not query.strip():
            raise ValueError("nothing to search for")
        if os.environ.get("DRIFTOGRAM_INPROCESS"):
            store = self.open_store()
            try:
                return {"hits": search.by_meaning(store, query, **({"limit": LIMITS.ask_hits} if body.get("wide") else {}))}
            finally:
                store.close()
        from .worker import search_in_worker

        return {"hits": search_in_worker(query, wide=bool(body.get("wide")))}

    def ask(self, body: dict) -> dict:
        """A question about the whole history, answered by the local model from its notes and from
        the prompts closest to the question."""
        from . import ai, notes

        question = str(body.get("q", ""))[:500]
        if not question.strip():
            raise ValueError("nothing was asked")
        try:  # your own prompts closest to the question, found the way the search box finds them
            hits = self.search({"q": question, "wide": True})["hits"]
        except Exception:  # noqa: BLE001 - without them the answer still comes from the notes
            hits = []
        store = self.open_store()
        try:
            with self._answering(store) as (live, chat, label):
                found = notes.answer(store, live, question, ask=chat, hits=hits)
        except ai.AIError as error:
            raise ValueError(str(error)) from error
        finally:
            store.close()
        if not found.read and not found.pulled:
            raise ValueError("Nothing in your history is close to that question")
        return {"answer": found.text, "sessions": found.sessions, "read": found.read, "model": label,
                "prompts": found.prompts, "pulled": found.pulled}

    def announcements(self) -> dict:
        """What the announcements file holds for this version. The page asks this server; the
        page itself never asks anything of the outside."""
        from . import announce

        store = self.open_store()
        try:
            if self.news is not None:
                self.news.collect(store)
            return announce.current(store)
        finally:
            store.close()

    def announcement_dismiss(self, body: dict) -> dict:
        from . import announce

        store = self.open_store()
        try:
            return {"dismissed": announce.dismiss(store, str(body.get("id") or "")), "state": announce.current(store)}
        finally:
            store.close()

    def skills_update(self) -> dict:
        """Read the lists of skills again and match them. In a process of its own, so the
        embedding model is let go afterwards."""
        from . import suggest

        if os.environ.get("DRIFTOGRAM_INPROCESS"):
            store = self.open_store()
            try:
                suggest.update(store)
                found = suggest.state(store)
            finally:
                store.close()
        else:
            import subprocess
            import sys

            done = subprocess.run([sys.executable, "-c", "import sys; from driftogram import suggest; sys.exit(suggest.main_update())"],
                                  capture_output=True, text=True, check=False, timeout=300)
            try:
                found = json.loads(done.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError) as error:
                raise ValueError("The lists of skills could not be read: " + ((done.stderr or "").strip().splitlines() or ["no output"])[-1][:200]) from error
        self.invalidate()
        return found

    def _answering(self, store: Any) -> Any:
        """Who answers, as a context: (settings, the function that asks, a name to show).
        Claude needs nothing started; a local model is the page's one, kept warm."""
        import contextlib

        from . import notes

        who = notes.answerer(store)
        if who is None:
            raise ValueError("This needs Claude Code's claude command, or a local AI model: driftogram ai")
        settings, chat = who

        @contextlib.contextmanager
        def use() -> Any:
            if isinstance(settings, notes.Claude):
                yield settings, chat, settings.label
            else:
                with self._model().use(settings) as live:
                    yield live, chat, settings.label.split(" at ")[0]
        return use()

    def choose_answers(self, body: dict) -> dict:
        """With a local model chosen, say whether it or Claude answers questions."""
        import dataclasses

        from . import ai

        chosen = ai.load()
        if chosen is None:
            raise ValueError("No local AI model is set")
        ai.save(dataclasses.replace(chosen, answers="local" if body.get("by") == "local" else ""))
        self.invalidate()
        store = self.open_store()
        try:
            from . import notes

            return notes.answers_state(store)
        finally:
            store.close()

    def brief(self, body: dict) -> dict:
        """The last seven days, written up by the local model from its notes."""
        from . import ai, notes

        store = self.open_store()
        try:
            with self._answering(store) as (live, chat, model):
                found = notes.brief(store, live, days=7, ask=chat)
        except ai.AIError as error:
            raise ValueError(str(error)) from error
        finally:
            store.close()
        if not found.read:
            raise ValueError("There is no session in the last 7 days")
        return {"parts": [{"title": title, "lines": found.parts[key]} for key, title, _ in notes.BRIEF_PARTS if found.parts[key]],
                "read": found.read, "model": model, "source": found.source, "markdown": found.markdown(model)}

    # ---- the local AI model, from the page
    def _model(self) -> Any:
        """One model for the whole server: a question asked during a reading run shares it."""
        import atexit

        from . import ai

        with self.lock:
            if self.model is None:
                self.model = ai.Kept()
                atexit.register(self.model.stop)  # a model file's server must not outlive the page
        return self.model

    def ai_state(self) -> dict:
        """What the Insights view needs to offer a model, monitors and a run."""
        from . import ai, notes

        self.auto_read()
        # The run's state is taken first. Taken after the counts, a run that ended in between
        # would be reported as ended beside counts from before its last session was saved.
        run = {k: v for k, v in self.reading.items() if k != "stop"}
        chosen = ai.load()
        store = self.open_store()
        try:
            monitors = notes.load_monitors()
            waiting = len(notes.waiting(store, monitors)) if chosen else 0
            read = store.db.execute("SELECT COUNT(*) FROM session_note").fetchone()[0]
        finally:
            store.close()
        return {
            "chosen": chosen.label.split(" at ")[0] if chosen else "", "context": chosen.context if chosen else 0,
            "servers": [] if chosen else [{"id": name, "name": ai.NAMES[name], "url": url, "models": models[:30]} for name, url, models in ai.detect()],
            "monitors": [{"name": m.name, "ask": m.ask, "level": m.level} for m in monitors],
            "waiting": waiting, "read": int(read), "folder": str(config.home()),
            "auto": bool(chosen and chosen.auto), "mains": ai.on_mains() if chosen and chosen.auto else None,
            "remote": bool(chosen and chosen.url and not ai.is_local(chosen.url)), "providers": ai.PROVIDERS,
            "run": run,
        }

    def ai_key(self, body: dict) -> dict:
        """Choose a hosted model by its address and an API key. The person types the key into
        the page; it is kept in a file only they can read. One small request checks it works."""
        from dataclasses import replace

        from . import ai, notes

        url = str(body.get("url") or "").strip().rstrip("/")
        model, key = str(body.get("model") or "").strip()[:200], str(body.get("key") or "").strip()
        if not url.startswith("https://") and not ai.is_local(url):
            raise ValueError("Give the provider's address, starting with https://")
        if not model:
            raise ValueError("Say which model, by the name the provider gives it")
        if len(key) < 8:
            raise ValueError("Paste the API key the provider gave you")
        ai.save_key(key)
        chosen = ai.Settings(url=url, model=model, context=32_000, remote=True, key_file=True)
        try:
            ai.chat(chosen, "Reply with one JSON object and nothing else.", 'Reply with {"ok": true}', max_tokens=30, timeout=30)
        except ai.AIError as error:
            ai.key_path().unlink(missing_ok=True)
            raise ValueError(f"That did not work, so nothing was saved: {error}") from error
        ai.save(replace(chosen, auto=self.kept_auto))
        notes.write_default_monitors()
        self.invalidate()
        return self.ai_state()

    def ai_use(self, body: dict) -> dict:
        """Choose the model. From the page, only one on this computer or the local network."""
        from pathlib import Path

        from . import ai, notes

        if self.model is not None:
            self.model.stop(even_in_use=False)  # another model is about to be chosen: do not keep the old one loaded
        if "auto" in body:  # read new sessions without being asked, or stop doing so
            saved = ai.load()
            if saved is None:
                raise ValueError("No AI model is set")
            ai.save(replace(saved, auto=bool(body["auto"])))
            self.auto_tried = 0.0
            return self.ai_state()
        was = ai.load()
        self.kept_auto = was.auto if was is not None else self.kept_auto
        if body.get("off"):
            ai.config_path().unlink(missing_ok=True)
            return self.ai_state()
        context = body.get("context")
        context = context if isinstance(context, int) and 1024 <= context <= 1_000_000 else 8192
        target, model = str(body.get("target") or "").strip(), str(body.get("model") or "").strip()[:200]
        if target.lower().endswith(".gguf"):
            chosen = ai.Settings(gguf=str(Path(target).expanduser().resolve()), context=context)
            if not Path(chosen.gguf).is_file():
                raise ValueError(f"No file at {chosen.gguf}")
        else:
            url = ai.PRESETS.get(target.lower(), target).rstrip("/")
            if not url.startswith(("http://", "https://")):
                raise ValueError("Give a server's address (http://…/v1) or the path to a .gguf file")
            if not ai.is_local(url):
                raise ValueError("From the page, only a model on this computer or your local network can be chosen. For another address, use the terminal: driftogram ai use URL MODEL --remote")
            try:
                offered = ai.models(url)
            except ai.AIError as error:
                raise ValueError(str(error)) from error
            if not model and len(offered) == 1:
                model = offered[0]
            if not model or (offered and model not in offered):
                raise ValueError("Say which model. The server has: " + ", ".join(offered[:12]))
            chosen = ai.Settings(url=url, model=model, context=context)
        ai.save(replace(chosen, auto=self.kept_auto))  # changing the model keeps the choice to read by itself
        notes.write_default_monitors()
        return self.ai_state()

    def monitor(self, body: dict, remove: bool = False) -> dict:
        from . import notes

        if remove:
            store = self.open_store()
            try:
                notes.remove_monitor(store, str(body.get("name") or ""))
            finally:
                store.close()
            self.invalidate()
        else:
            notes.add_monitor(str(body.get("name") or ""), str(body.get("ask") or ""), str(body.get("level") or "note"))
        return self.ai_state()

    def guard_report(self) -> str:
        from . import guard

        store = self.open_store()
        try:
            guard.scan(store.db)
            return guard.report_csv(store.db)
        finally:
            store.close()

    def guard(self, body: dict, action: str) -> dict:
        """The Audit view: save, remove, switch, try or draft a policy, add a ready-made set, mark a finding reviewed, or switch real-time checking."""
        from . import guard

        name = str(body.get("name") or "")
        if action == "draft":
            store = self.open_store()
            try:
                with self._answering(store) as (live, chat, _label):
                    import contextlib

                    return guard.draft(str(body.get("text") or ""), ask=chat, ready=lambda s: contextlib.nullcontext(s), settings=live)
            finally:
                store.close()
        store = self.open_store()
        try:
            if action == "try":
                return guard.preview(store.db, body)
            if action == "live":
                said = guard.set_live(bool(body.get("on")) or bool(body.get("watch")))
                guard.set_watch(bool(body.get("watch")))
                if body.get("watch"):
                    said = "Watch only: nothing is asked or stopped. What would have been is written down here."
            elif action == "allow":
                guard.allow(name, str(body.get("text") or ""))
                said = ""
            elif action == "save":
                guard.put(body, was=str(body.get("was") or ""))
                said = ""
            elif action == "told":
                guard.page_told_flag().parent.mkdir(parents=True, exist_ok=True)
                guard.page_told_flag().write_text("seen\n", encoding="utf-8")
                said = ""
            elif action == "pack":
                added = guard.add_pack(str(body.get("pack") or ""))
                said = f"Added {added} policies." if added else "They were all there already."
            elif action == "review":
                if body.get("all"):
                    guard.review_all(store.db, name)
                else:
                    guard.review(store.db, str(body.get("key") or ""), str(body.get("ref") or ""), bool(body.get("on")))
                said = ""
            elif action == "switch":
                if not guard.switch(name, bool(body.get("on"))):
                    raise ValueError(f"There is no policy called {name}")
                said = ""
            else:
                if not guard.remove(name):
                    raise ValueError(f"There is no policy called {name}")
                store.db.execute("DELETE FROM monitor_hit WHERE monitor=? COLLATE NOCASE", (name.strip(),))
                store.db.execute(guard.TABLE)
                store.db.execute("DELETE FROM guard_hit WHERE guardrail=? COLLATE NOCASE", (name.strip(),))
                said = ""
            guard.scan(store.db)
            state = guard.state(store.db)
        finally:
            store.close()
        self.invalidate()
        return {**state, "said": said}

    def auto_read(self) -> bool:
        """Start a read by itself when that was asked for, sessions wait and the computer is plugged in.

        At most once every ten minutes, so a model that cannot start is not tried over and over,
        and not again in this run of the page once the user has pressed Stop.
        """
        from . import ai, notes

        chosen = ai.load()
        with self.lock:  # the page and its Insights view may both ask at once: one of them starts it
            if chosen is None or not chosen.auto or self.reading["running"] or time.time() - self.auto_tried < 600:
                return False
            if ai.on_mains() is False:
                return False  # on battery: a model can drain a laptop. Not counted as a try, so it starts when plugged in.
            self.auto_tried = time.time()
        store = self.open_store()
        try:
            waiting = len(notes.waiting(store, notes.load_monitors()))
        finally:
            store.close()
        if not waiting:
            return False
        self.read_sessions({}, by_itself=True)
        return True

    def read_sessions(self, body: dict, by_itself: bool = False) -> dict:
        """Have the model read the sessions it has not read, in the background. One run at a time."""
        from . import ai, notes

        run = self.reading
        if body.get("stop"):
            run["stop"] = True
            self.auto_tried = time.time() + 10 * 365 * 86400.0  # stopped by hand: do not start again by itself
            return self.ai_state()
        chosen = ai.load()
        if chosen is None:
            raise ValueError("No AI model is set")
        with self.lock:
            if run["running"]:
                return self.ai_state()
            run.update(running=True, done=0, total=0, stopped="", read=0, stop=False, started=time.time())

        def work() -> None:
            store = self.open_store()
            try:
                with self._model().use(chosen) as live:
                    report = notes.analyse(store, live, progress=lambda number, total, _session: run.update(done=number - 1, total=total),
                                           stop=lambda: bool(run["stop"]) or (by_itself and ai.on_mains() is False))
                unplugged = by_itself and not run["stop"] and report.stopped == "it was stopped"
                run.update(read=report.read, stopped="the computer was unplugged; it carries on when plugged in" if unplugged else report.stopped)
                if unplugged:
                    self.auto_tried = 0.0  # not a failed try: start again as soon as it is plugged in
                if report.read:
                    try:
                        from .embed import embed_texts

                        notes.regroup(store, embed_texts)
                    except Exception:  # noqa: S110 - grouping repeated instructions is an extra; the notes stand without it
                        pass
            except ai.AIError as error:
                run.update(stopped=str(error))
            except Exception as error:  # the run is in the background: say what happened on the page
                run.update(stopped=f"{type(error).__name__}: {error}")
            finally:
                store.close()
                self.invalidate()
                run.update(running=False)

        threading.Thread(target=work, daemon=True).start()
        return {} if by_itself else self.ai_state()

    def rename(self, body: dict) -> dict:
        from .naming import clean_name

        name = clean_name(body.get("name"))
        kind = "asks" if body.get("page") == "asks" else "actions"
        if not name:
            raise ValueError("empty name")
        store = self.open_store()
        try:
            active = store.active_model(kind)
            if active is None:
                raise ValueError("no topics yet")
            store.db.execute("UPDATE topic SET name=?, name_source='user' WHERE model_id=? AND topic_id=?",
                             (name, active["id"], int(body.get("topic", -99))))
            store.db.commit()
            self._page = None
            return {"name": name}
        finally:
            store.close()

    def save_view(self, body: dict, ask: bool) -> dict:
        from .naming import clean_name

        page = "asks" if body.get("page") == "asks" else "actions"
        filters = body.get("filters") if isinstance(body.get("filters"), dict) else {}
        keywords = [str(k)[:40] for k in (body.get("keywords") or [])][:8]
        name, source = clean_name(body.get("name")), "user"
        store = self.open_store()
        try:
            if ask:
                if self.names != "claude":
                    raise ValueError("naming with Claude is switched off")
                ids = [str(i) for i in (body.get("examples") or [])][:3]
                texts = build.texts_for(store, page, ids)
                examples = [texts[i]["text"] for i in ids if i in texts and texts[i].get("text")]
                result = naming.name_groups([{"key": "selection", "keywords": keywords, "examples": examples}],
                                            "requests" if page == "asks" else "tool actions", self.name_model)
                name, source = result.names.get("selection", ""), "claude"
                if not name:
                    raise ValueError(result.error or "no name came back")
            if not name:
                raise ValueError("empty name")
            cur = store.db.execute(
                "INSERT INTO saved_view (page, name, filters, keywords, created_at, name_source) VALUES (?,?,?,?,?,?)",
                (page, name, jdump(filters), jdump(keywords), time.time(), source))
            store.db.commit()
            self._page = None
            return {"id": cur.lastrowid, "page": page, "name": name, "filters": filters, "keywords": keywords,
                    "name_source": source}
        finally:
            store.close()

    def delete_view(self, body: dict) -> dict:
        store = self.open_store()
        try:
            store.db.execute("DELETE FROM saved_view WHERE id=?", (int(body.get("id", -1)),))
            store.db.commit()
            self._page = None
            return {"ok": True}
        finally:
            store.close()

    def refit(self) -> dict:
        with self.lock:
            store = self.open_store()
            try:
                store.db.commit()
                if os.environ.get("DRIFTOGRAM_INPROCESS"):
                    summary = pipeline.refresh(store, quiet=True, force_refit=True)
                else:
                    from .worker import refresh_in_workers

                    summary = refresh_in_workers(True, True, None)
                if self.names == "claude":
                    for kind, ids in summary.new_topics.items():
                        naming.name_topics(store, kind, ids, self.name_model)
                self._page = None
                return {"ok": True, "fitted": summary.fitted}
            finally:
                store.close()


def make_handler(app: App, token: str, port_holder: list[int]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "driftogram"

        def log_message(self, *args: Any) -> None:  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value: Any, status: int = 200) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _allowed(self, query_token: str | None) -> bool:
            # Another website open in the browser must not be able to read this page or make
            # it do anything: require the local address as Host, and the per-run token.
            host = (self.headers.get("Host") or "").lower()
            if host not in (f"127.0.0.1:{port_holder[0]}", f"localhost:{port_holder[0]}"):
                return False
            origin = self.headers.get("Origin")
            if origin and origin.lower() not in (f"http://127.0.0.1:{port_holder[0]}", f"http://localhost:{port_holder[0]}"):
                return False
            given = self.headers.get("X-Driftogram-Token") or query_token or ""
            return secrets.compare_digest(given, token)

        def do_GET(self) -> None:
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == "/":
                if not self._allowed(query.get("t", [""])[0] or None):
                    return self._send(403, b"Forbidden", "text/plain")
                self._send(200, app.page(), "text/html; charset=utf-8")
                if app.progress.ready:  # the page is open: read new sessions now, if that was asked for
                    threading.Thread(target=app.auto_read, daemon=True).start()
                return None
            if url.path == "/api/progress":
                if not self._allowed(None):
                    return self._send(403, b"Forbidden", "text/plain")
                return self._json(dict(app.progress.snapshot(), samples=app.samples(), facts=app.facts(), actions=app.actions_pending))
            if url.path == "/api/announcements":
                if not self._allowed(None):
                    return self._send(403, b"Forbidden", "text/plain")
                return self._json(app.announcements())
            if url.path == "/api/ai":
                if not self._allowed(None):
                    return self._send(403, b"Forbidden", "text/plain")
                return self._json(app.ai_state())
            if url.path == "/api/guard/report.csv":
                if not self._allowed(None):
                    return self._send(403, b"Forbidden", "text/plain")
                return self._send(200, app.guard_report().encode("utf-8"), "text/csv; charset=utf-8")
            if url.path == "/api/text":
                if not self._allowed(None):
                    return self._send(403, b"Forbidden", "text/plain")
                ids = [i for i in (query.get("ids") or [""])[0].split(",") if i]
                return self._json(app.text((query.get("page") or ["asks"])[0], ids))
            self._send(404, b"Not found", "text/plain")

        def do_POST(self) -> None:
            if not self._allowed(None):
                return self._send(403, b"Forbidden", "text/plain")
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    return self._send(413, b"Too large", "text/plain")
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("expected an object")
                path = urlparse(self.path).path
                if path == "/api/rename":
                    return self._json(app.rename(body))
                if path == "/api/view":
                    return self._json(app.save_view(body, ask=False))
                if path == "/api/name":
                    return self._json(app.save_view(body, ask=True))
                if path == "/api/view/delete":
                    return self._json(app.delete_view(body))
                if path == "/api/refit":
                    return self._json(app.refit())
                if path == "/api/pays":
                    return self._json(app.set_pays(body))
                if path == "/api/theme":
                    return self._json(app.set_theme(body))
                if path == "/api/naming":
                    return self._json(app.choose_naming(body))
                if path == "/api/similar":
                    return self._json(app.similar(body))
                if path == "/api/search":
                    return self._json(app.search(body))
                if path == "/api/ask":
                    return self._json(app.ask(body))
                if path == "/api/announcements/dismiss":
                    return self._json(app.announcement_dismiss(body))
                if path == "/api/skills/update":
                    return self._json(app.skills_update())
                if path == "/api/ai/key":
                    return self._json(app.ai_key(body))
                if path == "/api/ai/answers":
                    return self._json(app.choose_answers(body))
                if path == "/api/brief":
                    return self._json(app.brief(body))
                if path == "/api/ai/use":
                    return self._json(app.ai_use(body))
                if path == "/api/monitor":
                    return self._json(app.monitor(body))
                if path == "/api/monitor/delete":
                    return self._json(app.monitor(body, remove=True))
                if path.startswith("/api/guard/") and path.rsplit("/", 1)[1] in ("save", "delete", "switch", "try", "draft", "live", "pack", "review", "told", "allow"):
                    return self._json(app.guard(body, path.rsplit("/", 1)[1]))
                if path == "/api/analyse":
                    return self._json(app.read_sessions(body))
                self._send(404, b"Not found", "text/plain")
            except (ValueError, TypeError, KeyError) as exc:
                self._send(400, str(exc).encode("utf-8", "replace")[:300], "text/plain; charset=utf-8")

    return Handler


def serve(app: App) -> tuple[ThreadingHTTPServer, str]:
    """Start the local server on a random port. Returns the server and the page address."""
    token = secrets.token_urlsafe(24)
    port_holder = [0]
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, token, port_holder))
    port_holder[0] = server.server_address[1]
    server.daemon_threads = True
    return server, f"http://127.0.0.1:{port_holder[0]}/?t={token}"
