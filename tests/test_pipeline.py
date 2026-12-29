import json

import numpy as np

from driftogram import build, pipeline
from driftogram.store import Store

from .conftest import Transcript, fake_vector


def test_first_refresh_fits_both_kinds_and_second_changes_nothing(history):
    store = Store()
    first = pipeline.refresh(store, quiet=True)
    assert first.new_turns == 45 and first.new_actions == 90
    assert sorted(first.fitted) == ["actions", "asks"]
    assert first.new_topics["asks"]  # every topic of a first fit still needs a name
    topics = store.rows("SELECT * FROM topic WHERE model_id=? AND parent_id=-1", (store.active_model("asks")["id"],))
    assert 3 <= len(topics) <= 6
    assert all(0 <= t["colour"] < 8 for t in topics)

    before = [tuple(r) for r in store.rows("SELECT item_id, topic_id, x, y FROM assignment ORDER BY model_id, item_id")]
    names = [tuple(r) for r in store.rows("SELECT topic_id, name, colour FROM topic ORDER BY model_id, topic_id")]
    second = pipeline.refresh(store, quiet=True)
    assert second.new_turns == 0 and second.fitted == []
    assert before == [tuple(r) for r in store.rows("SELECT item_id, topic_id, x, y FROM assignment ORDER BY model_id, item_id")]
    assert names == [tuple(r) for r in store.rows("SELECT topic_id, name, colour FROM topic ORDER BY model_id, topic_id")]


def test_new_turns_are_assigned_without_refitting(history, isolated):
    store = Store()
    pipeline.refresh(store, quiet=True)
    model_id = store.active_model("asks")["id"]
    more = Transcript(isolated, session="s2")
    more.turn("render one more video clip please", reply="Rendered.")
    more.write()
    summary = pipeline.refresh(store, quiet=True)
    assert summary.new_turns == 1 and summary.fitted == []
    assert store.active_model("asks")["id"] == model_id
    row = store.rows("SELECT a.topic_id, a.fitted FROM assignment a JOIN turn t ON t.id=a.item_id"
                     " WHERE t.session='s2' AND a.model_id=?", (model_id,))[0]
    assert row["fitted"] == 0 and row["topic_id"] >= 0


def test_new_kind_of_work_becomes_a_provisional_topic(history, isolated, monkeypatch):
    store = Store()
    pipeline.refresh(store, quiet=True)

    def embed(texts, model_name="x", progress=None, batch=64):
        out = []
        for t in texts:
            if "kubernetes" in t:
                v = np.zeros(384)
                v[300:340] = 1
                v += np.random.default_rng(abs(hash(t)) % 2**32).normal(0, 0.02, 384)
                out.append((v / np.linalg.norm(v)).astype(np.float32))
            else:
                out.append(fake_vector(t))
        return np.vstack(out)

    monkeypatch.setattr("driftogram.pipeline.embed_texts", embed)
    more = Transcript(isolated, session="s3")
    for i in range(10):
        more.turn(f"debug the kubernetes cluster ingress issue number {i}", reply="Looked at the cluster.")
    more.write()
    summary = pipeline.refresh(store, quiet=True)
    assert summary.fitted == []  # 55 turns is not double 45
    model_id = store.active_model("asks")["id"]
    provisional = store.rows("SELECT * FROM topic WHERE model_id=? AND provisional=1", (model_id,))
    assert len(provisional) == 1 and provisional[0]["size"] == 10
    assert "kubernetes" in provisional[0]["name"] or "cluster" in provisional[0]["name"]
    data = build.build(store)
    assert any(f["type"] == "new_topic" for f in data["asks"]["flagList"])

    # A refit turns it into a real topic and keeps the old topics' names and colours.
    store.db.execute("UPDATE topic SET name='My video work', name_source='user' WHERE model_id=? AND topic_id=0", (model_id,))
    store.db.commit()
    pipeline.refresh(store, quiet=True, force_refit=True)
    new_id = store.active_model("asks")["id"]
    assert new_id != model_id
    rows = store.rows("SELECT name, name_source, colour, provisional FROM topic WHERE model_id=? AND parent_id=-1", (new_id,))
    assert not any(r["provisional"] for r in rows) and len(rows) >= 4
    assert any(r["name"] == "My video work" and r["name_source"] == "user" for r in rows)  # user names survive
    assert len({r["colour"] for r in rows if r["colour"] >= 0}) == len([r for r in rows if r["colour"] >= 0])

    assert pipeline.undo_refit(store) and store.active_model("asks")["id"] == model_id


def test_refit_happens_when_history_doubles(history, isolated):
    store = Store()
    pipeline.refresh(store, quiet=True)
    more = Transcript(isolated, session="s4")
    for i in range(50):
        more.turn(f"write another test for the parser case {i}", reply="Added.")
    more.write()
    assert "asks" in pipeline.refresh(store, quiet=True).fitted


def test_hook_mode_never_fits(history):
    store = Store()
    summary = pipeline.refresh(store, quiet=True, allow_fit=False)
    assert summary.new_turns == 45 and summary.fitted == []
    assert store.active_model("asks") is None


def test_short_history_has_dots_but_no_topics(transcript):
    t = transcript()
    for text in ("render the video", "fix dns for the domain", "write a test", "trim the video intro",
                 "check the domain record", "why does this test fail"):
        t.turn(text)
    t.turn("ok")
    t.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    data = build.build(store)
    assert data["asks"]["n"] == 7 and not data["asks"]["hasTopics"]
    assert sum(data["asks"]["placed"]) == 7  # the short reply sits beside the turn before it
    assert data["asks"]["flagList"] == []  # no flags without enough history


def test_forgotten_history_is_not_read_back(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.forget(project="/work/demo")
    store.db.execute("DELETE FROM source_file")
    assert pipeline.refresh(store, quiet=True).new_turns == 0 and store.count("turn") == 0


def test_time_budget_stops_early(history):
    store = Store()
    summary = pipeline.refresh(store, quiet=True, allow_fit=False, budget_seconds=1e-9)
    assert summary.fitted == []


def test_build_shapes_and_project_filter(history, transcript):
    other = transcript(project="-work-other", session="o1", cwd="/work/other")
    other.turn("check dns for the other domain", tools=[("Bash", {"command": "FOO=1 dig example.com", "description": "Look up"})])
    other.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    data = build.build(store)
    a, c = data["asks"], data["actions"]
    assert a["n"] == 46 and c["n"] == 91
    for key in ("x", "y", "topic", "sub", "ts", "project", "tokens", "flags", "short", "nActions", "text", "reply"):
        assert len(a[key]) == a["n"], key
    for key in ("x", "y", "topic", "tool", "ok", "size", "turn", "flags", "cmd", "ext", "file", "text"):
        assert len(c[key]) == c["n"], key
    assert set(data["meta"]["projects"]) == {"demo", "other"}
    assert "dig" in c["cmdNames"] and "make" in c["cmdNames"] and ".py" in c["extNames"]
    assert all(0 <= t < a["n"] for t in c["turn"])
    only = build.build(store, project="/work/other")
    assert only["asks"]["n"] == 1 and only["actions"]["n"] == 1
    assert build.build(store, text="none")["asks"].get("text") is None
    ids = a["id"][:2]
    assert set(build.texts_for(store, "asks", ids)) == set(ids)


def test_same_folder_name_in_two_places():
    assert build.project_labels(["/a/app", "/b/app", "/c/site"]) == ["a/app", "b/app", "site"]
    assert build.command_word("FOO=1 BAR=2 /usr/bin/git status") == "git"
    assert build.command_word("cd /tmp && npm test") == "npm"


def test_action_groups_are_not_named_after_the_project_folder_or_home(isolated):
    t = Transcript(isolated)
    for k in range(45):
        theme = ("video", "dns", "tests")[k % 3]
        t.turn(f"work on the {theme} part, step {k}", tools=[("Read", {"file_path": f"/work/demo/{theme}/part{k}.py"})])
    t.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    assert "/work/demo" in pipeline.path_roots(store)
    active = store.active_model("actions")
    words = {w for r in store.rows("SELECT keywords FROM topic WHERE model_id=?", (active["id"],))
             for term in json.loads(r["keywords"]) for w in term.split()}
    assert words & {"video", "dns", "tests"} and not words & {"work", "demo"}


def test_only_the_front_of_a_path_is_taken_off():
    roots = ["/home/sam/work/api", "/home/sam"]
    text = "Read · the api client · /home/sam/work/api/src/pages/home/login.test.ts"
    assert pipeline.without_roots(text, roots) == "Read · the api client · src/pages/home/login.test.ts"
    assert pipeline.without_roots("Bash · ls /home/sam/notes", roots) == "Bash · ls notes"


def test_a_first_run_says_when_the_model_is_being_downloaded(history):
    said = []
    store = Store()
    pipeline.refresh(store, quiet=True, report=lambda phase, done, total: said.append(phase))
    assert "Downloading the embedding model" in said
    assert said.index("Downloading the embedding model") < said.index("Embedding turns")
    (store.dir / "models" / "some-model").mkdir(parents=True)
    said.clear()
    t = Transcript(store.dir.parent, session="s2")
    t.turn("one more prompt about the dns records")
    t.write()
    pipeline.refresh(store, quiet=True, report=lambda phase, done, total: said.append(phase))
    assert "Embedding turns" in said and "Downloading the embedding model" not in said


def test_topics_found_by_an_earlier_version_are_found_again_once(history):
    store = Store()
    assert sorted(pipeline.refresh(store, quiet=True).fitted) == ["actions", "asks"]
    assert pipeline.refresh(store, quiet=True).fitted == []
    store.db.execute("DELETE FROM meta WHERE key LIKE 'fit_version%'")  # as a store written by an earlier version
    store.db.commit()
    assert pipeline.refresh(store, quiet=True, allow_fit=False).fitted == []  # the background refresh never fits
    assert sorted(pipeline.refresh(store, quiet=True).fitted) == ["actions", "asks"]
    assert pipeline.refresh(store, quiet=True).fitted == []


def test_texts_are_embedded_shortest_first_so_batches_hold_alike_lengths(transcript, monkeypatch):
    """A batch is padded to its longest text, so mixed lengths waste most of the work."""
    t = transcript()
    for words in (40, 3, 25, 8, 60, 12):
        t.turn("please look at this part of the importer " + "again " * words)
    t.write()
    seen = []

    def embed(texts, model_name=None, progress=None, batch=None):
        seen.append([len(x) for x in texts])
        return np.tile(np.eye(384, dtype=np.float32)[0], (len(texts), 1))
    monkeypatch.setattr("driftogram.pipeline.embed_texts", embed)
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    assert seen and all(lengths == sorted(lengths) for lengths in seen)
    assert store.count("embedding") >= 6


def test_a_newer_reader_reads_everything_again_and_tidies_what_was_stored(transcript):
    """What an earlier version stored differently is brought in line with the transcript:
    a prompt's text is replaced, and a turn the transcript no longer gives is removed."""
    t = transcript()
    t.prompt("<system_instruction>The app's standing instructions.</system_instruction> Fix the failing checkout test")
    t.reply("Fixed.")
    t.turn("add an index for the slow lookup")
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    first = store.rows("SELECT id, session FROM turn ORDER BY ts")[0]
    # as an earlier version left it: the instruction block as the prompt, and a turn that is not one
    store.db.execute("UPDATE turn SET prompt='<system_instruction>The app''s standing instructions.</system_instruction> Fix' WHERE id=?", (first["id"],))
    store.db.execute("INSERT INTO turn (id, ts, project, session, prompt, reply_excerpt, tokens, kind) SELECT 'not-a-turn', ts + 1, project, session,"
                     " 'something a program wrote', '', 0, 'normal' FROM turn WHERE id=?", (first["id"],))
    store.db.execute("INSERT INTO turn (id, ts, project, session, prompt, reply_excerpt, tokens, kind) SELECT 'file-gone', ts - 100, '/work/old', 'old-session',"
                     " 'from a transcript that Claude Code has deleted', '', 0, 'normal' FROM turn WHERE id=?", (first["id"],))
    store.set("reader_version", "0")
    store.db.commit()
    pipeline.refresh(store, allow_fit=False)
    prompts = {r["id"]: r["prompt"] for r in store.rows("SELECT id, prompt FROM turn")}
    assert prompts[first["id"]] == "Fix the failing checkout test"
    assert "not-a-turn" not in prompts and "file-gone" in prompts  # only what can be checked against a transcript goes
    assert store.get("reader_version") == pipeline.READER_VERSION
    assert not store.missing_embeddings([first["id"]], store.get("embed_model") or pipeline.config.EMBED_MODEL)


def test_a_possible_new_topic_is_named_by_claude_from_its_first_three_asks(history, isolated, monkeypatch):
    """Turns that fit no topic yet gather into a possible new topic. It gets a name like the
    others, from the first three things asked in it, not a row of keywords."""
    import json

    from driftogram import naming

    store = Store()
    pipeline.refresh(store, quiet=True)

    def embed(texts, model_name=None, progress=None, batch=None):
        out = []
        for text in texts:
            if "kubernetes" in text:
                v = np.zeros(384)
                v[300:340] = 1
                v += np.random.default_rng(abs(hash(text)) % 2**32).normal(0, 0.02, 384)
                out.append((v / np.linalg.norm(v)).astype(np.float32))
            else:
                out.append(fake_vector(text))
        return np.vstack(out)
    monkeypatch.setattr("driftogram.pipeline.embed_texts", embed)
    more = Transcript(isolated, session="s3")
    for i in range(10):
        more.turn(f"debug the kubernetes cluster ingress issue number {i}", reply="Looked at the cluster.")
    more.write()
    summary = pipeline.refresh(store, quiet=True)
    model_id = store.active_model("asks")["id"]
    group = store.rows("SELECT topic_id FROM topic WHERE model_id=? AND provisional=1", (model_id,))[0]["topic_id"]
    assert summary.new_topics["asks"] == [group]  # the command is told there is something to name

    sent = []

    def claude(prompt, model, timeout=60):
        sent.append(prompt)
        return json.dumps({str(group): "Cluster ingress debugging"}), "", 0.0
    monkeypatch.setattr(naming, "ask_claude", claude)
    result = naming.name_topics(store, "asks", summary.new_topics["asks"], "haiku")
    assert result.names == {str(group): "Cluster ingress debugging"}
    for i in (0, 1, 2):
        assert f"ingress issue number {i}</example>" in sent[0]
    assert "issue number 3" not in sent[0]
    row = store.rows("SELECT name, name_source FROM topic WHERE model_id=? AND topic_id=?", (model_id, group))[0]
    assert (row["name"], row["name_source"]) == ("Cluster ingress debugging", "claude")
    pipeline.refresh(store, quiet=True)  # the group is found again on every run and keeps its name
    assert store.rows("SELECT name FROM topic WHERE model_id=? AND provisional=1", (model_id,))[0]["name"] == "Cluster ingress debugging"
    assert pipeline.refresh(store, quiet=True).new_topics.get("asks", []) == []
