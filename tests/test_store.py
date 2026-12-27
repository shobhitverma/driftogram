import os
import stat
import time

import numpy as np

from driftogram.reader import read_file
from driftogram.store import Store


def test_store_is_private_and_ingestion_is_idempotent(history):
    store = Store()
    if os.name == "posix":
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    turns, _ = read_file(history.path)
    assert store.add_turns(turns) == 45
    assert store.add_turns(turns) == 0  # the same file read twice changes nothing
    assert store.count("turn") == 45 and store.count("action") == 90
    facts = store.rows("SELECT * FROM turn_facts LIMIT 1")[0]
    assert facts["n_actions"] == 2 and facts["files_touched"] == 1 and facts["n_failed"] == 0


def test_file_change_tracking(history):
    store = Store()
    assert store.file_changed(history.path)
    store.mark_file(history.path)
    assert not store.file_changed(history.path)
    os.utime(history.path, None)
    assert store.file_changed(history.path)


def test_embeddings_round_trip_and_missing():
    store = Store()
    vectors = np.random.default_rng(0).random((3, 384)).astype(np.float32)
    store.put_embeddings(["a", "b", "c"], vectors, "m1")
    assert store.missing_embeddings(["a", "x", "b", "x"], "m1") == ["x"]
    assert store.missing_embeddings(["a"], "another-model") == ["a"]  # models are never mixed
    assert np.allclose(store.get_embeddings(["c", "a"], "m1"), vectors[[2, 0]])


def test_forget_by_project_date_and_everything(history, transcript):
    other = transcript(project="-work-other", session="s2", cwd="/work/other")
    other.turn("a prompt about dns in another project")
    other.write()
    store = Store()
    for t in (history, other):
        store.add_turns(read_file(t.path)[0])
    assert store.forget(project="/work/other") == 1
    assert store.count("turn") == 45
    assert store.is_forgotten("/work/other", time.time()) and not store.is_forgotten("/work/demo", time.time())
    assert store.is_forgotten("/work/other/sub", 0)

    cutoff = store.rows("SELECT ts FROM turn ORDER BY ts LIMIT 1 OFFSET 10")[0]["ts"]
    assert store.forget(before=cutoff) == 10
    assert store.is_forgotten("/work/demo", cutoff - 1) and not store.is_forgotten("/work/demo", cutoff + 1)
    assert store.count("action") == 70

    assert store.forget(everything=True) == 35
    assert store.count("turn") == 0 and store.count("action") == 0 and store.count("embedding") == 0
    assert not store.is_forgotten("/work/other", time.time())


def test_dropping_old_detail_keeps_it_from_being_read_again(history):
    store = Store()
    store.add_turns(read_file(history.path)[0])
    assert store.drop_detail_before(time.time() - 30 * 86400) == 0  # the fixture is five days old
    assert store.count("turn") == 45 and not store.is_forgotten("/work/demo", time.time() - 86400)
    assert store.drop_detail_before(time.time() - 86400) == 45
    assert store.count("turn") == 0 and store.count("action") == 0 and store.count("embedding") == 0
    assert store.is_forgotten("/work/demo", time.time() - 2 * 86400) and not store.is_forgotten("/work/demo", time.time())
    assert Store().is_forgotten("/work/demo", time.time() - 2 * 86400)  # remembered across runs


def test_only_one_refresh_at_a_time():
    store = Store()
    with store.refresh_lock() as first:
        assert first
        with store.refresh_lock() as second:
            assert not second
    with store.refresh_lock() as again:
        assert again


def test_newer_schema_is_refused():
    store = Store()
    store.set("schema_version", "999")
    store.close()
    try:
        Store()
    except RuntimeError as exc:
        assert "newer Driftogram" in str(exc)
    else:
        raise AssertionError("expected a refusal")


def test_lock_left_by_a_killed_run_is_taken_over():
    store = Store()
    lock = store.dir / "refresh.lock"
    lock.write_text("999999999")  # no such process
    with store.refresh_lock() as mine:
        assert mine
    assert not lock.exists()
    lock.write_text(str(os.getpid()))  # a live process holds it
    with store.refresh_lock() as mine:
        assert not mine
    lock.write_text("not a pid")
    with store.refresh_lock() as mine:
        assert mine
