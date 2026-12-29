"""The paths that keep memory flat: sampled fitting, sliced placing, worker processes."""

import dataclasses
import io
import json
import re
import sqlite3
import subprocess
import sys

import numpy as np
import pytest

from driftogram import build, cli, config, model, pipeline, worker
from driftogram.embed import ModelUnavailable
from driftogram.store import SCHEMA_VERSION, Store

from .conftest import Transcript, fake_vector


@pytest.fixture
def small_limits(monkeypatch):
    limits = dataclasses.replace(config.LIMITS, fit_sample=30, chunk=7)
    monkeypatch.setattr(pipeline, "LIMITS", limits)
    return limits


def test_topics_are_fitted_on_a_sample_and_everything_is_still_placed(history, small_limits):
    store = Store()
    pipeline.refresh(store, quiet=True)
    active = store.active_model("asks")
    assert active["n_items"] == 45
    rows = store.rows("SELECT topic_id, x, y, fitted FROM assignment WHERE model_id=?", (active["id"],))
    assert len(rows) == 45  # all turns have a place, not only the 30 that were sampled
    assert all(-1.06 <= r["x"] <= 1.06 and -1.06 <= r["y"] <= 1.06 for r in rows)
    assert sum(r["topic_id"] >= 0 for r in rows) >= 40
    sizes = store.rows("SELECT SUM(size) s FROM topic WHERE model_id=? AND parent_id=-1", (active["id"],))[0]["s"]
    assert sizes == sum(r["topic_id"] >= 0 for r in rows)  # sizes count everything, not the sample
    again = Store()
    assert pipeline.refresh(again, quiet=True, force_refit=True).fitted
    after = again.rows("SELECT x, y FROM assignment WHERE model_id=? ORDER BY item_id", (again.active_model("asks")["id"],))
    before = store.rows("SELECT x, y FROM assignment WHERE model_id=? ORDER BY item_id", (active["id"],))
    assert [tuple(r) for r in after] == [tuple(r) for r in before]  # the sample is chosen by the stored seed


def test_new_turns_are_placed_in_slices(history, isolated, small_limits):
    store = Store()
    pipeline.refresh(store, quiet=True)
    more = Transcript(isolated, session="s9")
    for i in range(20):
        more.turn(f"render the video clip variant {i}", reply="Rendered.")
    more.write()
    assert pipeline.refresh(store, quiet=True).fitted == []
    active = store.active_model("asks")
    placed = store.rows("SELECT COUNT(*) c FROM assignment WHERE model_id=? AND fitted=0", (active["id"],))[0]["c"]
    assert placed == 20


def test_assign_gives_the_same_answer_whatever_the_slice_size():
    rng = np.random.default_rng(0)
    placed = np.vstack([fake_vector(f"video clip {i}") for i in range(40)])
    xy = rng.random((40, 2)).astype(np.float32)
    new = np.vstack([fake_vector(f"dns for the domain {i}") for i in range(25)])
    whole = model.assign(new, [], placed, xy)
    parts = [model.assign(new[s : s + 6], [], placed, xy, offset=s) for s in range(0, 25, 6)]
    assert np.allclose(whole[2], np.vstack([p[2] for p in parts]))


def test_similarity_to_the_previous_turn_is_stored_and_flags_circles(transcript):
    t = transcript()
    for _ in range(6):
        t.turn("why is the video render failing again")
    t.turn("point the domain at cloudflare dns")
    other = transcript(session="s2")
    other.turn("why is the video render failing again")
    t.write()
    other.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    values = [r["sim_prev"] for r in store.rows("SELECT sim_prev FROM turn WHERE session='s1' ORDER BY ts")]
    assert values[0] == 0.0 and all(v > 0.99 for v in values[1:6]) and values[6] < 0.5
    assert store.rows("SELECT sim_prev FROM turn WHERE session='s2'")[0]["sim_prev"] == 0.0  # never across sessions
    circles = [f for f in build.build(store)["asks"]["flagList"] if f["type"] == "circles"]
    assert len(circles) == 1 and len(circles[0]["items"]) == 6


def test_version_one_store_is_migrated(isolated):
    store = Store()
    path = store.path
    store.close()
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE turn DROP COLUMN sim_prev")
    db.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    db.commit()
    db.close()
    store = Store()
    assert "sim_prev" in {r["name"] for r in store.db.execute("PRAGMA table_info(turn)")}
    assert store.get("schema_version") == str(SCHEMA_VERSION)


def test_fit_stage_runs_in_a_worker_process(history, monkeypatch):
    store = Store()
    summary = pipeline.refresh(store, quiet=True, stages=("ingest", "embed"))
    assert summary.new_turns == 45 and store.active_model("asks") is None  # reading and embedding only
    store.close()
    seen = []
    result = worker.run_stage(("fit",), False, True, lambda phase, done, total: seen.append(phase))
    assert "asks" in result.fitted and result.new_topics["asks"]
    assert "Finding topics" in seen
    store = Store()
    assert store.active_model("asks") is not None and store.count("topic") > 0
    assert not (store.dir / "refresh.lock").exists()


def test_worker_reports_a_missing_model_and_other_failures(monkeypatch):
    from driftogram import resources

    monkeypatch.setattr(resources, "machine", lambda: resources.Machine(4, 8000, 4000))
    class Child:
        def __init__(self, lines, code):
            self.stdout, self.code = io.StringIO("".join(lines)), code

        def wait(self):
            return self.code

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Child(['{"error": "offline"}\n'], worker.MODEL_UNAVAILABLE))
    with pytest.raises(ModelUnavailable, match="offline"):
        worker.run_stage(("embed",), False, True, None)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Child(["some library noise\n", "[1, 2]\n"], 1))
    with pytest.raises(RuntimeError, match="stopped unexpectedly"):
        worker.run_stage(("fit",), False, True, None)
    lines = ['{"p": ["Reading sessions", 1, 2]}\n', json.dumps({"summary": dataclasses.asdict(pipeline.Summary(turns=5))}) + "\n"]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Child(lines, 0))
    seen = []
    assert worker.run_stage(("ingest",), False, True, lambda *p: seen.append(p)).turns == 5
    assert seen == [("Reading sessions", 1, 2)]


def test_command_uses_workers_unless_told_otherwise(history, monkeypatch):
    calls = []

    def fake(refit, quiet, report, tier="auto"):
        calls.append((refit, quiet))
        assert tier in ("low", "standard", "high")
        return pipeline.refresh(Store(), quiet=True, force_refit=refit)

    monkeypatch.delenv("DRIFTOGRAM_INPROCESS")
    monkeypatch.setattr(worker, "refresh_in_workers", fake)
    monkeypatch.setattr(cli, "_open_page", lambda *a: None)
    assert cli.main(["--json", "--refit"]) == 0
    assert calls == [(True, True)]


def test_worker_main_prints_progress_and_a_summary(history, capsys):
    assert worker.main(["--stages", "ingest,embed,fit", "--quiet"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[-1]["summary"]["turns"] == 45 and any("p" in line for line in lines[:-1])
    assert sys.executable


def test_page_is_built_in_a_worker_and_leaves_no_file_behind(history, monkeypatch):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    body, stats = worker.build_page_in_worker(None, "keywords", "haiku")
    assert b'id="data"' in body and b'"live":true' in body and stats["turns"] == 45 and stats["topics"] >= 3
    assert list((config.home() / "tmp").iterdir()) == []

    from driftogram.server import App

    monkeypatch.delenv("DRIFTOGRAM_INPROCESS")
    app = App(Store, None, "keywords", "haiku")
    # The two builds are a moment apart, so the clock values in them can differ. Nothing else may.
    clock = re.compile(rb'"(generated|now|spanDays)":[0-9.]+')
    assert clock.sub(b"", app.page()) == clock.sub(b"", body) and app.stats == stats

    def broken(*a, **k):
        return subprocess.CompletedProcess(a, 1, "", "boom")

    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(RuntimeError, match="could not build the page"):
        worker.build_page_in_worker(None, "keywords", "haiku")
    assert list((config.home() / "tmp").iterdir()) == []
