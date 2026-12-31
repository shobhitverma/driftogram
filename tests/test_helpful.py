"""Repeated asks, finding and resuming, the recap, and tokens by topic."""

import json

from driftogram import build, cli, pipeline, recap, search
from driftogram.flags import ASK_BITS
from driftogram.store import Store

SAME = "please update the changelog and bump the version number"
TWICE = "rotate the api keys in the vault and tell me when done"


def sessions_with_a_repeated_ask(transcript):
    for k, name in enumerate(("a", "b", "c", "d")):
        t = transcript(session=name)
        t.turn(SAME, tokens=1000)
        t.turn(f"something quite different number {k} about billing reports", tools=[
            ("Read", {"file_path": "/work/demo/src/app.py"})] * 4)
        if k < 2:
            t.turn(TWICE)
        t.write()


def test_an_ask_that_comes_back_in_several_sessions_is_grouped_and_flagged(transcript):
    sessions_with_a_repeated_ask(transcript)
    store = Store()
    pipeline.refresh(store, quiet=True)
    grouped = store.rows("SELECT prompt, session, repeat_id FROM turn WHERE repeat_id IS NOT NULL")
    assert {r["prompt"] for r in grouped} == {SAME} and len({r["session"] for r in grouped}) == 4
    assert len({r["repeat_id"] for r in grouped}) == 1  # two sessions is not enough for the other one

    data = build.build(store)
    again = [f for f in data["asks"]["flagList"] if f["type"] == "repeat"]
    assert len(again) == 1 and again[0]["label"].startswith("Asked again and again: “") and again[0]["label"].endswith("” (4 times in 4 sessions)")
    assert len(again[0]["items"]) == 4
    assert all(data["asks"]["flags"][i] & ASK_BITS["repeat"] for i in again[0]["items"])
    assert sum(1 for bits in data["asks"]["flags"] if bits & ASK_BITS["repeat"]) == 4

    # Running again changes nothing; forgetting the sessions clears the group.
    pipeline.refresh(store, quiet=True)
    assert len(store.rows("SELECT 1 FROM turn WHERE repeat_id IS NOT NULL")) == 4
    store.db.execute("DELETE FROM turn WHERE session IN ('c', 'd')")
    assert pipeline.update_repeats(store) == 0
    assert store.rows("SELECT 1 FROM turn WHERE repeat_id IS NOT NULL") == []


def test_recap_says_what_was_worked_on_and_what_is_worth_a_look(transcript):
    sessions_with_a_repeated_ask(transcript)
    store = Store()
    pipeline.refresh(store, quiet=True)
    data = build.build(store)
    text = data["recap"]
    assert text.startswith("# Claude Code recap: ")
    assert "**10 turns** in 4 sessions across 1 project" in text and "16 actions" in text
    assert "## Sessions" in text and "cd /work/demo && claude --resume a" in text
    assert "Asked again and again: " in text and "(4 times in 4 sessions)" in text and SAME in text
    assert 'driftogram ignore "how it starts"' in text  # for a repeat that a program sent
    assert "app.py (4 times)" in text  # the same file read four times in one session
    assert "No language model was used" in text
    assert recap.markdown(data, None, days=1).count("\n") < 6  # everything is five days old
    # Without text there are no paths and no recap: both come from prompts and folders.
    bare = build.build(store, text="none")
    assert bare["recap"] == "" and bare["meta"]["projectPaths"] == []
    assert data["meta"]["projectPaths"] == ["/work/demo"]


def test_recap_lists_topics_and_their_tokens(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    text = recap.markdown(build.build(store), None, days=7)
    assert "## What you worked on" in text and "| Topic | Turns | Share | Tokens |" in text
    rows = [line for line in text.splitlines() if line.startswith("| ") and "%" in line]
    assert 3 <= len(rows) <= 6 and sum(int(r.split("|")[2].replace(",", "")) for r in rows) == 45
    assert recap.short(12_345_678) == "12.3M" and recap.short(45_000) == "45k" and recap.short(999) == "999"


def test_similar_turns_and_search_by_meaning(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    video = store.rows("SELECT id FROM turn WHERE prompt LIKE '%video%' ORDER BY ts LIMIT 1")[0]["id"]
    hits = search.similar(store, video, limit=10)
    assert len(hits) == 10 and video not in [h[0] for h in hits]
    assert all("video" in d["prompt"] for d in search.describe(store, hits))
    assert search.similar(store, "no-such-turn") == []

    found = search.describe(store, search.by_meaning(store, "the video render", limit=5))
    assert len(found) == 5 and all("video" in d["prompt"] for d in found)
    assert found[0]["resume"] == "cd /work/demo && claude --resume s1" and found[0]["sessionName"]
    assert search.by_meaning(store, "   ") == []
    assert search.resume_command("/Users/me/My Project", "abc") == "cd '/Users/me/My Project' && claude --resume abc"
    assert search.resume_command("", "abc") == "claude --resume abc"


def test_find_and_recap_commands(history, tmp_path, capsys):
    assert cli.main(["find"]) == 2
    assert "Say what to look for" in capsys.readouterr().err
    assert cli.main(["find", "dns", "records", "for", "the", "domain", "--json"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert hits and all("dns" in h["prompt"] or "domain" in h["prompt"] for h in hits[:5])
    assert cli.main(["find", "video subtitles"]) == 0
    printed = capsys.readouterr().out
    assert "claude --resume s1" in printed and "video" in printed

    assert cli.main(["recap"]) == 0
    assert capsys.readouterr().out.startswith("# Claude Code recap: ")
    out = tmp_path / "week.md"
    assert cli.main(["recap", "--days", "30", "-o", str(out)]) == 0
    assert "**45 turns** in 1 session" in out.read_text()
    assert cli.main(["recap", "--days", "1"]) == 0
    assert "No finished turns in the last 1 days" in capsys.readouterr().out


def test_long_term_summary_carries_tokens_by_topic(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    weeks = build.build(store)["history"]["weeks"]
    assert sum(sum(w["topicTokens"].values()) for w in weeks) == sum(w["tokens"] for w in weeks) > 0
    assert all(set(w["topicTokens"]) == set(w["topics"]) for w in weeks)


def test_a_repeated_ask_is_a_group_of_prompts_that_are_all_alike_not_a_chain(transcript, monkeypatch):
    """A is like B and B is like C does not make A and C the same ask."""
    import math

    import numpy as np

    angles = {"verify the signature on the payment webhook please": 0, "handle the payment webhook from the provider now": 20,
              "notify support when a payment succeeded happens": 40}

    def by_angle(texts, model_name="x", progress=None, batch=64):
        out = np.zeros((len(texts), 384), dtype=np.float32)
        for row, text in enumerate(texts):
            deg = next((a for words, a in angles.items() if text.startswith(words)), None)
            if deg is None:
                out[row, 2 + row % 300] = 1.0  # unrelated to everything
            else:
                out[row, 0], out[row, 1] = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        return out

    monkeypatch.setattr("driftogram.pipeline.embed_texts", by_angle)
    verify, handle, notify = angles
    for k, name in enumerate(("a", "b", "c")):
        t = transcript(session=name)
        t.turn(verify)
        t.turn(notify)
        if k == 0:
            t.turn(handle)  # close to both, the link that used to chain them into one group of seven
        t.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    groups: dict[int, set[str]] = {}
    for r in store.rows("SELECT prompt, repeat_id FROM turn WHERE repeat_id IS NOT NULL"):
        groups.setdefault(r["repeat_id"], set()).add(r["prompt"])
    assert sorted(len(g) for g in groups.values()) == [1, 2]  # two asks, and neither holds both ends
    assert not any({verify, notify} <= g for g in groups.values())
    assert sum(1 for g in groups.values() if handle in g) == 1  # the one in between joins one of them


def test_groups_of_alike_prompts_are_found_quickly_in_a_long_chain():
    import time as clock

    import numpy as np

    rng = np.random.default_rng(3)
    centres = rng.normal(size=(300, 64))
    V = np.repeat(centres, 6, axis=0) + rng.normal(scale=0.02, size=(1800, 64))  # 300 asks, six close variants each
    V = (V / np.linalg.norm(V, axis=1, keepdims=True)).astype(np.float32)
    started = clock.time()
    groups = pipeline._alike_groups(V, 0.9, 3)
    assert clock.time() - started < 5
    assert len(groups) == 300 and all(len(g) == 6 and len({k // 6 for k in g}) == 1 for g in groups)
    huge = np.tile(V[:1], (2500, 1))  # thousands of identical prompts, as a tool sends: one group
    assert [len(g) for g in pipeline._alike_groups(huge, 0.9, 3)] == [2500]
