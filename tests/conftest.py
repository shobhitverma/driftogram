"""Shared fixtures: a temporary Claude Code home and fake, deterministic embeddings."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest

THEMES = {
    "video": ["render the vertical video cut", "fix the video subtitles timing", "export video frames faster",
              "video encoder settings for the render", "trim the intro of the video"],
    "dns": ["point the domain nameservers at cloudflare", "add a dns record for mail", "why is the domain not resolving",
            "set up dns forwarding for the domain", "check the dns propagation"],
    "tests": ["write unit tests for the parser", "the failing test in the store module", "add test coverage for flags",
              "make the tests run in ci", "mock the subprocess in this test"],
}


def fake_vector(text: str) -> np.ndarray:
    """A unit vector that depends on which theme word the text contains, plus small noise."""
    rng = np.random.default_rng(int(hashlib.sha1(text.encode()).hexdigest()[:8], 16))
    v = rng.normal(0, 0.05, 384)
    for k, theme in enumerate(THEMES):
        if theme in text.lower() or (theme == "tests" and "test" in text.lower()) or (theme == "dns" and "domain" in text.lower()):
            v[k * 40 : k * 40 + 40] += 1.0
    return (v / np.linalg.norm(v)).astype(np.float32)


@pytest.fixture(autouse=True)
def stores_are_closed(monkeypatch):
    """Tests open stores and rarely close them. A warning fails the run, and newer Pythons warn
    about a database left open, so every store a test opened is closed when the test ends."""
    import gc
    import sqlite3

    from driftogram.store import Store

    opened: list[Store] = []
    real = Store.__init__

    def remembered(self, *args, **kwargs):
        real(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Store, "__init__", remembered)
    yield
    for store in opened:
        try:
            store.db.close()
        except sqlite3.Error:
            pass  # the test closed it itself
    gc.collect()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own Driftogram home and Claude folder, and never loads the real model."""
    monkeypatch.setenv("DRIFTOGRAM_HOME", str(tmp_path / "dhome"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.delenv("DRIFTOGRAM_CHILD", raising=False)
    monkeypatch.setenv("DRIFTOGRAM_INPROCESS", "1")  # fake embeddings cannot follow into a worker process

    def fake_embed(texts, model_name="x", progress=None, batch=64):
        return np.vstack([fake_vector(t) for t in texts]) if texts else np.zeros((0, 384), dtype=np.float32)

    monkeypatch.setattr("driftogram.pipeline.embed_texts", fake_embed)
    # Naming is on by default. No test may reach the real `claude` command or spend tokens;
    # with this, `claude` is simply "not found". A test that wants names puts in its own stand-in.
    monkeypatch.setattr("driftogram.naming.shutil.which", lambda name: None)
    # Nor the network: a test that reads lists of skills puts in its own stand-in for the download.
    def no_network(url):
        raise OSError("no network in tests")

    monkeypatch.setattr("driftogram.suggest._download", no_network)
    # The announcements file is never fetched either; a test of it gives its own file.
    monkeypatch.delenv("DRIFTOGRAM_ANNOUNCEMENTS", raising=False)
    monkeypatch.setattr("driftogram.announce._download", no_network)
    return tmp_path


class Transcript:
    """Builds a transcript file in the shape Claude Code writes."""

    def __init__(self, root: Path, project: str = "-work-demo", session: str = "s1", cwd: str = "/work/demo"):
        self.path = root / "claude" / "projects" / project / f"{session}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.session, self.cwd, self.n, self.lines = session, cwd, 0, []
        self.t = time.time() - 5 * 86400

    def _id(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}-{self.session}-{self.n}"

    def _stamp(self, step: float = 30.0) -> str:
        self.t += step
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.t)) + ".000Z"

    def add(self, entry: dict) -> dict:
        entry.setdefault("uuid", self._id("u"))
        entry.setdefault("timestamp", self._stamp())
        entry.setdefault("sessionId", self.session)
        entry.setdefault("cwd", self.cwd)
        self.lines.append(entry)
        return entry

    def prompt(self, text, **extra):
        return self.add({"type": "user", "message": {"role": "user", "content": text}, **extra})

    def reply(self, text, stop="end_turn", tokens=100, model=None):
        return self.add({"type": "assistant", "message": {
            "id": self._id("msg"), "role": "assistant", "stop_reason": stop, **({"model": model} if model else {}),
            "usage": {"input_tokens": tokens, "output_tokens": tokens, "cache_creation_input_tokens": 0,
                      "cache_read_input_tokens": 5},
            "content": [{"type": "text", "text": text}]}})

    def tool(self, name, tool_input, result="ok", error=False, extra=None):
        tid = self._id("toolu")
        self.add({"type": "assistant", "message": {
            "id": self._id("msg"), "role": "assistant", "stop_reason": "tool_use",
            "usage": {"input_tokens": 10, "output_tokens": 10},
            "content": [{"type": "tool_use", "id": tid, "name": name, "input": tool_input}]}})
        entry = {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": error}]}}
        if extra is not None:
            entry["toolUseResult"] = extra
        self.add(entry)
        return tid

    def title(self, text, custom=False):
        """The title entry Claude Code writes for a session."""
        key, kind = ("customTitle", "custom-title") if custom else ("aiTitle", "ai-title")
        self.lines.append({"type": kind, key: text, "sessionId": self.session})

    def turn(self, text, reply="Done.", tools=(), tokens=100):
        self.prompt(text)
        for name, tool_input, *rest in tools:
            self.tool(name, tool_input, *rest)
        self.reply(reply, tokens=tokens)
        self.add({"type": "system", "subtype": "turn_duration", "durationMs": 1200, "isMeta": True})

    def write(self, age_seconds: float = 7200, trailing: str = ""):
        with self.path.open("w", encoding="utf-8") as f:
            for line in self.lines:
                f.write(json.dumps(line) + "\n")
            f.write(trailing)
        when = time.time() - age_seconds
        os.utime(self.path, (when, when))
        return self.path


@pytest.fixture
def transcript(isolated):
    return lambda **kw: Transcript(isolated, **kw)


@pytest.fixture
def history(isolated):
    """Three themes, 15 turns each, with a few tool calls."""
    t = Transcript(isolated)
    for round_ in range(3):
        for theme, prompts in THEMES.items():
            for k, text in enumerate(prompts):
                t.turn(f"{text} (round {round_})", reply=f"Worked on {theme}.", tools=[
                    ("Bash", {"command": f"make {theme}", "description": f"Build the {theme} step"}),
                    ("Read", {"file_path": f"/work/demo/{theme}/file{k}.py"}),
                ])
    t.write()
    return t
