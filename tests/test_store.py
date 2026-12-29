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


def _stored(history):
    store = Store()
    store.add_turns(read_file(history.path)[0])
    return store


def test_set_aside_moves_a_turn_and_everything_hung_on_it(history):
    store = _stored(history)
    turn = store.rows("SELECT id, tokens FROM turn ORDER BY ts LIMIT 1")[0]
    store.put_embeddings([turn["id"]], np.ones((1, 4), dtype=np.float32), "m")
    store.db.execute("INSERT INTO assignment (model_id, item_id, topic_id) VALUES (1, ?, 0)", (turn["id"],))
    assert store.set_aside([turn["id"], "no-such-turn"], "rule:1") == 1
    assert store.count("turn") == 44
    assert store.count("embedding") == 0 and store.count("assignment") == 0
    kept = store.rows("SELECT id, tokens, reason FROM auto_turn")
    assert [(r["id"], r["tokens"], r["reason"]) for r in kept] == [(turn["id"], turn["tokens"], "rule:1")]
    assert store.count("action") == 90  # what was done stays
    later = store.rows("SELECT sim_prev FROM turn ORDER BY ts LIMIT 1")[0]
    assert later["sim_prev"] is None  # the turn after it is compared with its new neighbour
    assert store.set_aside([turn["id"]], "rule:1") == 0


def test_a_turn_set_aside_is_not_stored_again(history):
    store = _stored(history)
    first = store.rows("SELECT id FROM turn ORDER BY ts LIMIT 1")[0]["id"]
    store.set_aside([first], "opening")
    assert store.add_turns(read_file(history.path)[0]) == 0
    assert store.count("turn") == 44 and store.count("action") == 90


def test_restore_brings_turns_back(history):
    store = _stored(history)
    ids = [r["id"] for r in store.rows("SELECT id FROM turn ORDER BY ts LIMIT 3")]
    store.set_aside(ids[:2], "rule:1")
    store.set_aside(ids[2:], "rule:2")
    history.path.unlink()  # Claude Code has deleted the transcript: nothing can be read again
    assert store.restore("rule:1") == 2
    assert store.count("turn") == 44 and store.count("auto_turn") == 1
    back = store.rows("SELECT f.n_actions, f.files_touched FROM turn t JOIN turn_facts f ON f.turn_id=t.id WHERE t.id=?", (ids[0],))
    assert [(r["n_actions"], r["files_touched"]) for r in back] == [(2, 1)]
    assert store.rows("SELECT COUNT(*) AS n FROM action WHERE turn_id=?", (ids[0],))[0]["n"] == 2


def test_forget_all_empties_automatic_prompts(history):
    store = _stored(history)
    store.set_aside([store.rows("SELECT id FROM turn LIMIT 1")[0]["id"]], "rule:1")
    store.db.execute("INSERT INTO auto_rule (opening, source, created_at) VALUES ('x', 'user', 0)")
    store.forget(everything=True)
    assert store.count("auto_turn") == 0 and store.count("auto_rule") == 0


def test_upgrade_from_schema_7_reads_every_file_again(history):
    store = _stored(history)
    store.mark_file(history.path)
    store.set("schema_version", "7")
    store.close()
    again = Store()
    assert again.count("source_file") == 0 and again.get("schema_version") == "9"
    assert again.count("turn") == 45


def test_forgetting_and_ageing_out_reach_automatic_prompts_too(history):
    store = _stored(history)
    rows = store.rows("SELECT id, ts FROM turn ORDER BY ts LIMIT 2")
    store.set_aside([r["id"] for r in rows], "rule:1")
    store.drop_detail_before(rows[0]["ts"] + 1)  # the first one's day is reduced to counts
    assert [r["id"] for r in store.rows("SELECT id FROM auto_turn")] == [rows[1]["id"]]
    store.forget(project="/work/demo")
    assert store.count("auto_turn") == 0 and store.count("turn_facts") == 0


def test_upgrade_drops_prompts_taken_back_before_a_reply_and_reads_again(transcript):
    from driftogram import pipeline
    t = transcript()
    t.turn("rename the orders table without downtime")
    t.turn("add an index for the slow lookup")
    t.write()
    store = Store()
    pipeline.refresh(store)
    first, second = [r["id"] for r in store.db.execute("SELECT id FROM turn ORDER BY ts")]
    row = "INSERT INTO turn (id, ts, project, session, prompt, reply_excerpt, tokens, kind) SELECT ?, ts + ?, project, session, ?, '', 0, 'normal' FROM turn WHERE id=?"
    store.db.execute(row, ("taken-back", 0.5, "rename the orders tabel", first))  # between the two turns
    store.db.execute(row, ("never-answered", 5.0, "the last thing asked", second))  # last of its session
    store.set("schema_version", "8")
    store.db.commit()
    store.close()
    store = Store()
    ids = {r["id"] for r in store.db.execute("SELECT id FROM turn")}
    assert "taken-back" not in ids and {"never-answered", first, second} <= ids
    assert store.get("schema_version") == "9" and store.count("source_file") == 0


def test_usage_is_stored_by_model_and_a_fuller_reading_replaces_a_thinner_one(transcript):
    t = transcript()
    t.prompt("refactor the importer")
    t.add({"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 10, "output_tokens": 1, "cache_read_input_tokens": 400},
                                            "content": [{"type": "text", "text": "Done."}]}})
    store = Store()
    store.add_turns(read_file(t.write())[0])
    assert store.rows("SELECT tokens FROM turn")[0]["tokens"] == 11
    t.add({"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 10, "output_tokens": 600, "cache_read_input_tokens": 400},
                                            "content": [{"type": "text", "text": "Done."}]}})
    store.add_turns(read_file(t.write())[0])
    row = store.rows("SELECT tokens, tokens_cached FROM turn")[0]
    assert (row["tokens"], row["tokens_cached"]) == (610, 400)
    usage = [tuple(r) for r in store.rows("SELECT model, source, input, output, cache_write, cache_write_1h, cache_read FROM turn_usage")]
    assert usage == [("claude-opus-5-5", "turn", 10, 600, 0, 0, 400)]
    store.forget(everything=True)
    assert store.count("turn_usage") == 0


def test_a_new_reading_of_the_transcript_corrects_what_was_stored(transcript):
    t = transcript()
    t.turn("rename the orders table without downtime")
    store = Store()
    store.add_turns(read_file(t.write())[0])
    store.db.execute("UPDATE turn SET tokens = tokens + 5000")  # counted too much by an earlier version
    store.db.execute("DELETE FROM turn_usage")
    store.add_turns(read_file(t.write())[0])
    assert store.rows("SELECT tokens FROM turn")[0]["tokens"] == 200
    assert store.rows("SELECT SUM(input + output) AS n FROM turn_usage")[0]["n"] == 200


def test_a_store_missing_a_column_gets_it_whatever_its_version_says(isolated):
    """A store written between two changes can carry the current number and lack a column."""
    from driftogram.store import SCHEMA_VERSION

    store = Store()
    store.set("schema_version", str(SCHEMA_VERSION))
    store.db.execute("ALTER TABLE history_day DROP COLUMN cost")
    store.db.commit()
    store.close()
    again = Store()
    assert "cost" in {r["name"] for r in again.db.execute("PRAGMA table_info(history_day)")}
