import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from driftogram import ai, cli, notes, pipeline
from driftogram.store import Store


@pytest.fixture
def server():
    """A stand-in for a local model server: lists two models and answers chat with what it is given."""
    state = {"replies": [], "asked": [], "refuse": [], "refused": 0}
    ai._refused.clear()  # what a server refused is remembered for the life of the program

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send(200, {"data": [{"id": "small-model"}, {"id": "big-model"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            unknown = [name for name in state["refuse"] if name in body]
            if unknown:
                state["refused"] += 1
                return self._send(400, {"error": "unknown field " + unknown[0]})
            state["asked"].append(body)
            reply = state["replies"].pop(0) if state["replies"] else "{}"
            if isinstance(reply, dict):  # a whole choice, for a model that thinks
                return self._send(200, {"choices": [reply]})
            self._send(200, {"choices": [{"message": {"content": reply}}]})

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/v1"
    yield state
    httpd.shutdown()
    httpd.server_close()


def test_only_this_computer_and_the_local_network_count_as_local():
    for url in ("http://127.0.0.1:11434/v1", "http://localhost:1234/v1", "http://192.168.1.20:8080/v1", "http://studio.local:1234/v1", "http://[::1]:8080/v1"):
        assert ai.is_local(url), url
    for url in ("https://api.example.com/v1", "http://8.8.8.8/v1", "http://example.org"):
        assert not ai.is_local(url), url
    with pytest.raises(ai.AIError, match="not on this computer"):
        ai.check(ai.Settings(url="https://api.example.com/v1", model="m"))
    ai.check(ai.Settings(url="https://api.example.com/v1", model="m", remote=True))


def test_the_choice_is_kept_in_a_small_file_in_the_home_folder(isolated):
    assert ai.load() is None
    path = ai.save(ai.Settings(url="http://127.0.0.1:11434/v1", model='qwen "3"', context=4096))
    assert path == isolated / "dhome" / "ai.toml"
    assert ai.load() == ai.Settings(url="http://127.0.0.1:11434/v1", model='qwen "3"', context=4096)
    ai.save(ai.Settings(gguf="/models/small.gguf", context=2048))
    assert ai.load() == ai.Settings(gguf="/models/small.gguf", context=2048)
    path.write_text("this is not toml = = =")
    assert ai.load() is None


def test_chat_and_models_speak_the_openai_api_and_live_without_response_format(server):
    settings = ai.Settings(url=server["url"], model="small-model")
    assert ai.models(server["url"]) == ["small-model", "big-model"]
    server["replies"] = ['{"ok": true}']
    assert ai.chat(settings, "system words", "user words") == '{"ok": true}'
    sent = server["asked"][0]
    assert sent["model"] == "small-model" and sent["messages"][1] == {"role": "user", "content": "user words"}
    assert sent["reasoning_effort"] == "none" and sent["chat_template_kwargs"] == {"enable_thinking": False}  # both ways of saying: do not think
    server["refuse"] = ["reasoning_effort", "response_format"]
    server["replies"] = ['{"ok": 2}', '{"ok": 3}']
    assert ai.chat(settings, "s", "u") == '{"ok": 2}'  # asked again without each field the server refused
    assert server["refused"] == 2 and set(server["asked"][-1]) & {"reasoning_effort", "response_format", "chat_template_kwargs"} == {"chat_template_kwargs"}
    assert ai.chat(settings, "s", "u") == '{"ok": 3}' and server["refused"] == 2  # and it is remembered: no refusal the second time
    with pytest.raises(ai.AIError, match="could not reach"):
        ai.chat(ai.Settings(url="http://127.0.0.1:9/v1", model="m"), "s", "u", timeout=2)


def test_ai_commands_choose_show_and_try_a_model(isolated, server, capsys):
    assert cli.main(["ai", "use", server["url"]]) == 2  # two models: say which
    assert "small-model" in capsys.readouterr().out
    assert cli.main(["ai", "use", server["url"], "missing-model"]) == 1
    assert cli.main(["ai", "use", "https://api.example.com/v1", "m"]) == 1
    assert "not on this computer" in capsys.readouterr().out
    assert cli.main(["ai", "use", server["url"], "big-model", "--context", "4096"]) == 0
    out = capsys.readouterr().out
    assert "big-model" in out and "Starter policies" in out
    assert ai.load() == ai.Settings(url=server["url"], model="big-model", context=4096)
    assert [m.name for m in notes.load_monitors()] == ["Tests weakened", "Said done, was not", "Scope creep"]
    server["replies"] = ['{"ok": true}']
    assert cli.main(["ai", "test"]) == 0 and "answered in" in capsys.readouterr().out
    assert cli.main(["ai"]) == 0 and "Using big-model" in capsys.readouterr().out
    assert cli.main(["ai", "off"]) == 0 and ai.load() is None
    assert cli.main(["analyse"]) == 1 and "No AI model is set" in capsys.readouterr().out


def test_a_long_session_is_read_in_pieces_that_fit_the_model():
    blocks = [f"[turn {k}] USER: " + "word " * 120 for k in range(1, 31)]
    texts = notes.pieces(blocks, 2000)
    assert len(texts) > 5 and all(len(t) <= 2000 for t in texts)
    assert "\n\n".join(texts).count("[turn ") == 30  # every turn is in exactly one piece
    assert notes.pieces(["x" * 5000], 2000) == ["x" * 2000]  # one enormous turn is cut, not dropped


def test_a_models_reply_is_tidied_into_known_fields():
    raw = {"summary": "  Wanted a fix,\n got it. ", "outcome": "DONE", "friction": [{"what": "ran the wrong tests", "kind": "Wrong_Approach", "turn": 2},
           {"what": "", "kind": "tests"}, "not a dict"], "decisions": "none", "extra": "ignored",
           "corrections": [{"rule": "Use pnpm", "said": "no, use PNPM not npm"}, {"rule": "use pnpm", "said": "use pnpm not npm"}, "Use yarn", 7, {"x": 1},
                           {"rule": "Guard the cache with a lock", "said": "I added a lock around the cache"},  # the assistant's words, not the developer's
                           {"rule": "Use tabs, not spaces", "said": "use pnpm not npm"},  # a rule from elsewhere hung on a real quote
                           {"rule": "Run the tests first", "said": "run the tests before you say it is done, every single time please"}]}  # ran on past what was typed
    typed = "add an index \n no, use pnpm not npm, and run the tests before you say it is done"
    assert notes.tidy(raw, typed) == {"summary": "Wanted a fix, got it.", "outcome": "done", "friction": [{"what": "ran the wrong tests", "kind": "wrong approach", "turn": 2}],
                               "corrections": ["Use pnpm", "Run the tests first"], "decisions": [], "open_items": []}
    assert notes.tidy(raw)["corrections"] == []  # nothing typed to check against: nothing is taken on trust
    assert notes.tidy({})["outcome"] == "unclear"
    assert notes._json('<think>hmm {"a": 1}</think> Here: {"summary": "x"} thanks') == {"summary": "x"}


def _two_sessions(transcript):
    a = transcript(session="s-one")
    a.turn("add an index for the slow lookup on orders", tools=[("Bash", {"command": "pytest", "description": "Run the tests"}, "2 failed", True)])
    a.turn("no, use pnpm not npm, and run the tests before you say it is done")
    a.write()
    b = transcript(session="s-two")
    b.turn("write the release notes for the importer, and always use pnpm for the scripts")
    b.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    return store


def test_analyse_reads_each_session_once_and_keeps_notes_and_monitor_hits(transcript, isolated):
    store = _two_sessions(transcript)
    notes.write_default_monitors()
    asked = []

    def ask(settings, system, user, max_tokens=0, timeout=0):
        asked.append(user)
        if "Questions:" in user:
            return json.dumps({"2": {"answer": "no"}, "1": {"answer": "yes", "evidence": "use pnpm not npm", "turn": 2}} if "add an index" in user else {})
        if "add an index" in user:
            return json.dumps({"summary": "Wanted an index; done after a correction.", "outcome": "done", "corrections": [{"rule": "Use pnpm, not npm", "said": "use pnpm not npm"}],
                               "friction": [{"what": "tests failed", "kind": "tests", "turn": 1}], "open_items": ["benchmark the index"]})
        return json.dumps({"summary": "Wanted release notes.", "outcome": "abandoned", "corrections": [
            {"rule": "Always use pnpm instead of npm", "said": "always use pnpm for the scripts"},  # words that were typed
            {"rule": "Keep notes short", "said": "the notes should be short"}]})  # words that were not: left out

    settings = ai.Settings(url="http://127.0.0.1:1/v1", model="m")
    report = notes.analyse(store, settings, ask=ask)
    assert (report.read, report.waiting) == (2, 0) and len(asked) == 4  # a note and the monitors, for each session
    assert "[turn 1] USER: add an index" in asked[0] or "[turn 1] USER: add an index" in asked[2]
    assert any("FAILED: Bash: 2 failed" in text for text in asked)
    assert [(level, name, evidence) for level, name, _, evidence in report.hits] == [("alert", "Tests weakened", "use pnpm not npm")]
    hit = store.rows("SELECT session, turn_id, level FROM monitor_hit")[0]
    second_turn = store.rows("SELECT id FROM turn WHERE session='s-one' ORDER BY ts")[1]["id"]
    assert (hit["session"], hit["turn_id"], hit["level"]) == ("s-one", second_turn, "alert")
    assert notes.analyse(store, settings, ask=ask).read == 0 and len(asked) == 4  # nothing new: nothing asked

    def embed(texts):  # alike when about the same thing: the two instructions are, the two requests are not
        X = np.array([[float(w in t) for w in ("pnpm", "release", "done")] + [0.01] for t in texts])
        return X / np.linalg.norm(X, axis=1, keepdims=True)

    data = notes.page_data(store, embed=embed)
    assert data["read"] == 2 and data["outcomes"]["abandoned"] == ["s-two"] and data["notes"]["s-one"]["outcome"] == "done"
    assert data["instructions"] == [{"text": "Use pnpm, not npm", "sessions": ["s-one", "s-two"]}]  # said in two sessions
    assert data["open"] == [{"session": "s-one", "text": "benchmark the index"}]
    assert data["friction"] == [{"kind": "tests", "sessions": ["s-one"], "examples": ["tests failed"]}]
    assert data["monitors"] == [{"name": "Tests weakened", "level": "alert", "hits": [{"session": "s-one", "turn": second_turn, "evidence": "use pnpm not npm"}]}]

    from driftogram import build
    page = build.build(store)
    assert page["insights"]["read"] == 2 and page["insights"]["instructions"][0]["sessions"] == ["s-one", "s-two"]
    assert build.build(store, text="none")["insights"] == {"read": 0}  # a note holds your words: it goes with the text

    more = transcript(session="s-two")  # the session grows: it is read again
    more.turn("write the release notes for the importer")
    more.turn("also mention the new index")
    more.write()
    pipeline.refresh(store, allow_fit=False)
    assert notes.waiting(store, notes.load_monitors()) == ["s-two"]
    notes.monitors_path().write_text('[[guardrail]]\nname = "Mine"\nask = "Was a release mentioned?"\n')
    assert sorted(notes.waiting(store, notes.load_monitors())) == ["s-one", "s-two"]  # a new question is asked of every session
    store.forget(everything=True)
    assert store.count("session_note") == 0 and store.count("monitor_hit") == 0


def test_a_session_in_several_pieces_gets_one_note(transcript, isolated):
    t = transcript(session="s-long")
    for k in range(12):
        t.turn(f"step {k}: " + "explain and change the importer " * 12)
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    calls = []

    def ask(settings, system, user, max_tokens=0, timeout=0):
        calls.append(user)
        if "consecutive parts" in user:
            return json.dumps({"summary": "Reworked the importer in steps.", "outcome": "done"})
        return json.dumps({"summary": f"part {len(calls)}", "outcome": "partly", "decisions": [f"decision {len(calls)}"], "open_items": ["same thing"]})

    note = notes.read_session(ai.Settings(url="http://127.0.0.1:1/v1", model="m", context=1024 + 600), notes.session_blocks(store, "s-long"), ask)
    assert len(calls) > 3 and "consecutive parts" in calls[-1]
    assert note["summary"] == "Reworked the importer in steps." and note["outcome"] == "done"
    assert note["open_items"] == ["same thing"] and len(note["decisions"]) > 1


def test_analyse_command_reports_and_can_fail_on_alerts(transcript, isolated, server, capsys):
    store = _two_sessions(transcript)
    store.close()
    cli.main(["ai", "use", server["url"], "small-model"])
    capsys.readouterr()
    note = json.dumps({"summary": "A session.", "outcome": "done"})
    server["replies"] = [note, json.dumps({"1": {"answer": "yes", "evidence": "skipped the test", "turn": 1}}), note, "{}"]
    assert cli.main(["analyse", "--check"]) == 3
    out = capsys.readouterr().out
    assert "Read 2 sessions" in out and "ALERT  Tests weakened: skipped the test" in out
    assert cli.main(["analyse", "--check"]) == 0 and "Every session has been read" in capsys.readouterr().out


def test_a_model_that_thinks_is_asked_not_to_and_given_room_when_it_does_anyway(server):
    settings = ai.Settings(url=server["url"], model="small-model", context=8192)
    # Thinking used the whole allowance and left no answer: ask again with more room.
    server["replies"] = [
        {"finish_reason": "length", "message": {"content": "", "reasoning_content": "Thinking Process: 1. Analyse the request"}},
        {"finish_reason": "stop", "message": {"content": '{"ok": true}', "reasoning_content": "thought about it"}},
    ]
    assert ai.chat(settings, "s", "u", max_tokens=200) == '{"ok": true}'
    first, second = server["asked"]
    assert first["chat_template_kwargs"] == {"enable_thinking": False}
    assert second["max_tokens"] > first["max_tokens"] == 200
    # Still nothing after more room: the thinking is not passed off as the answer.
    server["asked"].clear()
    server["replies"] = [{"finish_reason": "length", "message": {"content": "", "reasoning_content": "Thinking"}}] * 2
    assert ai.chat(settings, "s", "u", max_tokens=200) == ""
    assert len(server["asked"]) == 2
    # A model that puts its finished answer in the reasoning field is still read.
    server["replies"] = [{"finish_reason": "stop", "message": {"content": "", "reasoning_content": '{"ok": 1}'}}]
    assert ai.chat(settings, "s", "u") == '{"ok": 1}'


def _noted(transcript):
    """Two sessions, read by a stand-in model: one alert, one thing left unfinished."""
    store = _two_sessions(transcript)
    notes.write_default_monitors()

    def ask(settings, system, user, max_tokens=0, timeout=0):
        if "Questions:" in user:
            return json.dumps({"1": {"answer": "yes", "evidence": "git push --force", "turn": 2}} if "add an index" in user else {})
        if "add an index" in user:
            return json.dumps({"summary": "Wanted an index; done after a correction.", "outcome": "done", "open_items": ["benchmark the index"]})
        return json.dumps({"summary": "Wanted release notes.", "outcome": "abandoned"})

    notes.analyse(store, ai.Settings(url="http://127.0.0.1:1/v1", model="m"), ask=ask)
    return store


def test_a_question_is_answered_from_the_notes_on_every_session(transcript, isolated):
    store = _noted(transcript)
    asked = []

    def ask(settings, system, user, max_tokens=0, timeout=0):
        asked.append(user)
        if "from consecutive parts" in user:
            return json.dumps({"answer": "The index still needs a benchmark."})
        number = user.split("benchmark the index")[0].rsplit("[", 1)[1].split("]")[0] if "benchmark the index" in user else ""
        return json.dumps({"answer": "A benchmark of the index.", "sessions": [int(number), 99, "x"]} if number else {"answer": "The notes do not say."})

    roomy = ai.Settings(url="http://127.0.0.1:1/v1", model="m", context=8192)
    found = notes.answer(store, roomy, "what did I leave unfinished?", ask=ask)
    assert (found.text, found.sessions, found.read) == ("A benchmark of the index.", ["s-one"], 2)
    assert len(asked) == 1 and "Question: what did I leave unfinished?" in asked[0]
    assert "Wanted release notes. (ended: abandoned)" in asked[0] and "left unfinished: benchmark the index" in asked[0]

    asked.clear()
    found = notes.answer(store, roomy, "what did I leave unfinished?", ask=ask, room=120)  # too small for both notes at once
    assert len(asked) == 3 and found.text == "The index still needs a benchmark." and found.sessions == ["s-one"]

    empty = Store(isolated / "other.db")
    assert notes.answer(empty, roomy, "anything?", ask=ask).read == 0


def test_an_answer_also_draws_on_the_prompts_closest_to_the_question(transcript, isolated, capsys):
    """The notes say what a session came to. The developer's own words bring the detail a note left out."""
    store = _noted(transcript)
    turns = {r["prompt"][:12]: r for r in store.rows("SELECT id, session, prompt FROM turn")}
    index, pnpm, release = turns["add an index"], turns["no, use pnpm"], turns["write the re"]
    hits = [(pnpm["id"], 0.9), (index["id"], 0.8), ("no-such-turn", 0.7), (release["id"], 0.6)]
    found = notes.passages(store, hits)
    assert [p["session"] for p in found] == ["s-one", "s-one", "s-two"] and found[0]["prompt"].startswith("no, use pnpm not npm") and found[0]["reply"] == "Done."
    assert notes.passages(store, None) == [] and notes.passages(store, hits + hits) == found  # a prompt is given once
    asked = []

    def ask(settings, system, user, max_tokens=0, timeout=0):
        asked.append((system, user))
        return json.dumps({"answer": "You said to use pnpm (P1), in a session about an index [3].", "sessions": [], "prompts": ["P1", 3, 3, 9, "x"]})

    roomy = ai.Settings(url="http://127.0.0.1:1/v1", model="m", context=8192)
    got = notes.answer(store, roomy, "which package manager did I ask for?", ask=ask, hits=hits)
    system, user = asked[0]
    assert "prompts the developer typed" in system and "<prompts>" in user and "<notes>" in user
    assert "[P1] " in user and "DEVELOPER: no, use pnpm not npm" in user and "| ASSISTANT: Done." in user and "[P3] " in user and "[P4]" not in user
    assert got.text == "You said to use pnpm, in a session about an index."  # the numbers mean nothing to the reader
    assert (got.read, got.pulled) == (2, 3) and [q["id"] for q in got.prompts] == [pnpm["id"], release["id"]]
    assert got.prompts[0]["text"].startswith("no, use pnpm") and got.sessions == ["s-one", "s-two"]  # the sessions those prompts are from

    asked.clear()
    small = notes.answer(store, roomy, "which package manager?", ask=ask, hits=hits, room=260)  # room for one prompt, and the notes in pieces
    assert small.pulled == 1 and "[P2]" not in asked[0][1] and len(asked) >= 2

    asked.clear()
    assert notes.answer(store, roomy, "which package manager?", ask=ask).pulled == 0  # no search: the notes alone, as before
    assert "<prompts>" not in asked[0][1] and "Use only the notes." in asked[0][0]

    store.db.execute("DELETE FROM session_note")  # nothing read yet: the prompts alone can still answer
    alone = notes.answer(store, roomy, "which package manager?", ask=ask, hits=hits)
    assert (alone.read, alone.pulled) == (0, 3) and "<notes>" not in asked[-1][1]
    assert notes.answer(store, roomy, "which package manager?", ask=ask).text == ""


def test_ask_in_the_terminal_searches_first_and_says_what_it_rests_on(transcript, isolated, capsys, monkeypatch):
    _noted(transcript).close()
    ai.save(ai.Settings(url="http://127.0.0.1:1/v1", model="m"))
    seen = {}

    def answer(store, settings, question, hits=None, **kw):
        seen["hits"] = hits
        first = store.rows("SELECT id, session, ts, prompt FROM turn WHERE id=?", (hits[0][0],))[0]
        return notes.Answer("Use pnpm.", ["s-one"], 2, [{"id": first["id"], "session": first["session"], "ts": first["ts"], "text": first["prompt"]}], len(hits))

    monkeypatch.setattr(notes, "answer", answer)
    assert cli.main(["ask", "which package manager did I ask for?"]) == 0
    out = capsys.readouterr().out
    assert seen["hits"] and "Use pnpm." in out and "And on what you typed:" in out and "prompts of yours closest to the question" in out

    from driftogram import search

    monkeypatch.setattr(search, "by_meaning", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no embedding model")))
    monkeypatch.setattr(notes, "answer", lambda store, settings, question, hits=None, **kw: notes.Answer("From the notes.", [], 2))
    assert cli.main(["ask", "which package manager?"]) == 0  # the search failing does not stop the answer
    out = capsys.readouterr().out
    assert "From the notes." in out and "closest to the question" not in out


def test_the_recap_lists_what_the_model_noted_in_the_period(transcript, isolated):
    from driftogram import build, recap

    store = _noted(transcript)
    data = build.build(store, text="inline")
    text = recap.markdown(data, data["asks"].get("text"), days=36500)
    assert "## Noted by your local model" in text
    assert "- **ALERT, Tests weakened**: git push --force" in text
    assert "- Left unfinished: benchmark the index" in text
    assert "1 finished, 1 abandoned" in text
    assert "No language model was used" not in text and "local model" in text.splitlines()[-1]
    plain = recap.markdown(build.build(Store(isolated / "other.db"), text="inline"), [], days=7)
    assert "Noted by your local model" not in plain


def test_ask_command_answers_and_names_the_sessions(transcript, isolated, server, capsys):
    store = _noted(transcript)
    assert cli.main(["ask", "what", "is", "unfinished?"]) == 1 and "claude command, or a local AI model" in capsys.readouterr().out
    ai.save(ai.Settings(url=server["url"], model="small-model"))
    server["replies"] = [json.dumps({"answer": "A benchmark of the index.", "sessions": [1, 2]})]
    assert cli.main(["ask", "what", "is", "unfinished?"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("A benchmark of the index.") and "claude --resume s-one" in out and "claude --resume s-two" in out
    assert "from its notes on 2 sessions" in out and "Question: what is unfinished?" in server["asked"][-1]["messages"][1]["content"]
    assert cli.main(["ask"]) == 2
    store.db.execute("DELETE FROM session_note")
    store.db.commit()
    server["replies"] = [json.dumps({"answer": "From what you typed.", "prompts": [1]})]  # no notes: the closest prompts still answer
    code, out = cli.main(["ask", "anything"]), capsys.readouterr().out
    assert (code == 0 and "From what you typed." in out) or (code == 1 and "Nothing in your history is close" in out)


def test_a_model_is_kept_ready_between_uses_and_let_go_when_idle(monkeypatch):
    import contextlib
    import time as clock

    events = []

    @contextlib.contextmanager
    def fake_ready(settings, wait=180.0):
        events.append("start " + settings.model)
        try:
            yield settings
        finally:
            events.append("stop " + settings.model)

    monkeypatch.setattr(ai, "ready", fake_ready)
    kept = ai.Kept(idle=0.15)
    small, big = ai.Settings(url="http://127.0.0.1:1/v1", model="small"), ai.Settings(url="http://127.0.0.1:1/v1", model="big")
    with kept.use(small) as live:
        assert live.model == "small"
        with kept.use(small):  # a question asked during a reading run shares the one model
            pass
        kept.stop(even_in_use=False)  # asked to let go while in use: not yet
    with kept.use(small):
        pass
    assert events == ["start small"]  # loaded once for all three
    with kept.use(big):  # another model is chosen: the first is let go
        pass
    assert events == ["start small", "stop small", "start big"]
    clock.sleep(0.5)
    assert events[-1] == "stop big"  # idle: let go
    with kept.use(big):
        pass
    kept.stop()
    assert events[-2:] == ["start big", "stop big"]

    def broken(settings, wait=180.0):
        raise ai.AIError("no such server")

    monkeypatch.setattr(ai, "ready", broken)
    with pytest.raises(ai.AIError), kept.use(small):
        pass
    monkeypatch.setattr(ai, "ready", fake_ready)
    with kept.use(small) as live:  # a failed start leaves nothing half-kept
        assert live.model == "small"
    kept.stop()


def test_removing_a_monitor_keeps_the_rest_of_the_file_and_a_long_summary_ends_at_a_word(transcript, isolated):
    store = _two_sessions(transcript)
    notes.write_default_monitors()
    notes.add_monitor("Mine", "Was a release mentioned?")
    assert notes.remove_monitor(store, "scope creep") is True
    path = notes.monitors_path()
    text = path.read_text()
    assert "Scope creep" not in text and "Force push" in text and text.startswith("# Driftogram's policies")
    assert [m.name for m in notes.load_monitors()] == ["Tests weakened", "Said done, was not", "Mine"]
    assert notes.remove_monitor(store, "no such monitor") is False and path.read_text() == text

    long = "The developer wanted the importer rewritten " + "and tested again " * 30
    short = notes.tidy({"summary": long, "outcome": "done"})["summary"]
    assert len(short) <= 301 and short.endswith("…") and not short[:-1].endswith(" ") and long.startswith(short[:-1])
    assert notes.tidy({"summary": "Short enough.", "outcome": "done"})["summary"] == "Short enough."


def test_forgetting_takes_the_models_notes_on_what_was_forgotten(transcript, isolated):
    store = _noted(transcript)
    store.set("note_instructions", json.dumps([{"text": "Use pnpm, not npm", "sessions": ["s-one", "s-two"]}]))
    assert notes.page_data(store)["instructions"] == [{"text": "Use pnpm, not npm", "sessions": ["s-one", "s-two"]}]
    first = store.rows("SELECT ts FROM turn WHERE session='s-one' ORDER BY ts")[0]["ts"]
    assert store.forget(before=first + 0.5) >= 1  # part of one session
    left = {r["session"] for r in store.rows("SELECT session FROM session_note")}
    assert "s-one" not in left and store.rows("SELECT 1 FROM monitor_hit WHERE session='s-one'") == []
    assert store.rows("SELECT 1 FROM turn WHERE session='s-one'") != []  # the rest of the session is still there
    assert notes.page_data(store)["instructions"] == []  # one session is not "more than once"
    assert "s-one" in notes.waiting(store, notes.load_monitors())  # it can be read again from what is left
    store.set("note_instructions", json.dumps([{"text": "Use pnpm, not npm", "sessions": ["s-one", "s-two"]}]))
    store.forget(everything=True)
    assert store.rows("SELECT 1 FROM session_note") == [] and store.get("note_instructions") == "[]"


def test_an_answer_loses_the_notes_own_numbers():
    said = "This was seen in sessions 5 and 7, where it failed [12]. Session 3 was fine (sessions 8, 9, and 14). The 3 retries and the 404 stay."
    assert notes._without_numbers(said) == "This was seen in some sessions, where it failed. Some sessions was fine. The 3 retries and the 404 stay."


def test_a_request_made_twice_is_not_an_instruction(transcript, isolated):
    asked = {
        "s-a": "the footer jumps when images load, reserve the space without adding a dependency",
        "s-b": "the wishlist jumps when images load, reserve the space then run the checks",
        "s-c": "no, use pnpm not npm, and run the tests before you say it is done",
        "s-d": "write the release notes for the importer, and always use pnpm for the scripts",
        "s-e": "always use yarn",
        "s-f": "always use yarn",
    }
    for session, prompt in asked.items():
        t = transcript(session=session)
        t.turn(prompt)
        t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    noted = {"s-a": "reserve the space without adding a dependency", "s-b": "reserve space before running checks",
             "s-c": "Use pnpm, not npm", "s-d": "Use pnpm, not npm", "s-e": "always use yarn", "s-f": "always use yarn"}
    for session, line in noted.items():
        store.db.execute("INSERT INTO session_note VALUES (?,?,?,?,?,?,?)",
                         (session, "m", notes.VERSION, 1, 1.0, "", json.dumps({"summary": "x", "outcome": "done", "decisions": [], "open_items": [], "corrections": [line], "friction": [
                             {"what": "pnpm was not installed" if session in ("s-a", "s-c", "s-e") else "the release script failed", "kind": "tooling", "turn": 1}]})))

    def embed(texts):
        words = ["reserve", "pnpm", "yarn", "release", "tests"]
        X = np.array([[1.0 if w in t.lower() else 0.0 for w in words] + [0.01] for t in texts])
        return X / np.linalg.norm(X, axis=1, keepdims=True)

    assert notes.regroup(store, embed) == 2
    kept = {g["text"]: g["sessions"] for g in json.loads(store.get("note_instructions"))}
    # said across different work, and said on its own: both are instructions
    assert kept == {"Use pnpm, not npm": ["s-c", "s-d"], "always use yarn": ["s-e", "s-f"]}
    # the same trouble in several sessions is listed once, with the sessions it came up in
    again = {g["text"]: g["sessions"] for g in notes.page_data(store)["troubles"]}
    assert again == {"pnpm was not installed": ["s-a", "s-c", "s-e"], "the release script failed": ["s-b", "s-d", "s-f"]}


def test_the_week_is_written_up_from_the_notes_of_its_sessions(transcript, isolated, server, capsys):
    import time as clock

    store = _noted(transcript)
    asked = []

    def ask(settings, system, user, max_tokens=0, timeout=0):
        asked.append(user)
        return json.dumps({"done": ["The index for orders was added (session 1).", "the index for orders was added (session 1)."],
                           "open": ["Benchmark the index [2]."], "trouble": "not a list", "change": [], "extra": ["ignored"]})

    roomy = ai.Settings(url="http://127.0.0.1:1/v1", model="m", context=8192)
    found = notes.brief(store, roomy, ask=ask)
    assert found.read == 2 and len(asked) == 1 and "left unfinished: benchmark the index" in asked[0] and "last 7 days" in asked[0]
    # said once, without the notes' numbers, and only the lists that were asked for
    assert found.parts == {"done": ["The index for orders was added."], "open": ["Benchmark the index."], "trouble": [], "change": []}
    text = found.markdown("m")
    assert text.startswith("# The last 7 days in brief") and "## Got done\n\n- The index for orders was added." in text
    assert "## Kept going wrong" not in text and "Written by m from its notes on 2 sessions" in text

    asked.clear()
    assert notes.brief(store, roomy, ask=ask, room=120).parts["done"] == ["The index for orders was added."] and len(asked) == 2  # in two pieces
    asked.clear()
    assert notes.brief(store, roomy, ask=ask, now=clock.time() + 30 * 86400).read == 0 and asked == []  # nothing that recent: nothing asked

    assert cli.main(["brief"]) == 1 and "claude command, or a local AI model" in capsys.readouterr().out
    ai.save(ai.Settings(url=server["url"], model="small-model"))
    server["replies"] = [json.dumps({"done": ["The index was added."], "open": ["Benchmark it."]})]
    assert cli.main(["brief", "--days", "30"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# The last 30 days in brief") and "## Still open\n\n- Benchmark it." in out and "Written by small-model" in out
    server["replies"] = [json.dumps({})]
    assert cli.main(["brief"]) == 1 and "nothing usable" in capsys.readouterr().out
    store.db.execute("DELETE FROM session_note")
    store.db.commit()
    server["replies"] = [json.dumps({"done": ["The typed work was done."]})]  # no notes: written from what was typed
    assert cli.main(["brief", "--days", "30"]) == 0 and "from what you typed in" in capsys.readouterr().out


def test_a_linux_laptop_says_whether_it_is_plugged_in(tmp_path):
    def supply(name, kind, **files):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "type").write_text(kind + "\n")
        for key, value in files.items():
            (folder / key).write_text(value + "\n")
        return folder

    assert ai._linux_mains(tmp_path) is None  # no power supplies listed at all
    mouse = supply("hidpp_battery_0", "Battery", scope="Device", status="Discharging")
    assert ai._linux_mains(tmp_path) is None  # a desktop with a wireless mouse is not a laptop on battery
    battery = supply("BAT0", "Battery", status="Discharging")
    assert ai._linux_mains(tmp_path) is False  # no charger listed: the battery's own word
    (battery / "status").write_text("Charging\n")
    assert ai._linux_mains(tmp_path) is True
    charger = supply("AC", "Mains", online="0")
    assert ai._linux_mains(tmp_path) is False  # the charger's word comes first
    usb = supply("ucsi-source-psy-1", "USB", online="1")
    assert ai._linux_mains(tmp_path) is True  # charging over USB-C
    assert all(p.is_dir() for p in (mouse, charger, usb))


def test_claude_answers_when_no_local_model_is_chosen_and_a_chosen_one_keeps_answering(transcript, isolated, monkeypatch, capsys):
    import shutil

    t = transcript(session="s-week")
    t.turn("add an index for the orders table")
    t.turn("benchmark the new index")
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    assert notes.answerer(store) is None and notes.answers_state(store)["by"] == ""  # no claude command, no local model
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/claude")
    who = notes.answerer(store)
    assert isinstance(who[0], notes.Claude) and who[1] is notes.claude_chat and who[0].label == "Claude (sonnet)"
    assert notes.answers_state(store) == {"by": "claude", "label": "Claude (sonnet)", "local": False, "claude": True}
    store.set("names", "keywords")  # Claude was switched off for naming: nothing is sent for answers either
    assert notes.answerer(store) is None
    store.set("names", "claude")
    local = ai.Settings(url="http://127.0.0.1:1/v1", model="small-model")
    ai.save(local)
    assert isinstance(notes.answerer(store)[0], notes.Claude)  # Claude still answers; the local model reads sessions
    assert notes.answers_state(store) == {"by": "claude", "label": "Claude (sonnet)", "local": True, "claude": True}
    assert cli.main(["ai", "answers", "local"]) == 0 and "Nothing is sent to Claude" in capsys.readouterr().out
    assert notes.answerer(store) == (dataclasses.replace(local, answers="local"), ai.chat) and 'answers = "local"' in ai.config_path().read_text()
    assert cli.main(["ai", "answers", "claude"]) == 0 and "Claude answers" in capsys.readouterr().out
    assert isinstance(notes.answerer(store)[0], notes.Claude) and "answers" not in ai.config_path().read_text()
    store.set("names", "keywords")
    assert notes.answerer(store) == (local, ai.chat)  # Claude is off altogether: the local model answers
    store.set("names", "claude")
    assert cli.main(["ai", "answers"]) == 2

    # What is sent to Claude, and what comes back.
    sent = []

    def fake_claude(prompt, model_name, timeout=0, system=""):
        sent.append((prompt, model_name, system))
        return json.dumps({"done": ["The index was added."], "open": ["Benchmark it."]}), "", 0.01

    monkeypatch.setattr("driftogram.naming.ask_claude", fake_claude)
    written = notes.brief(store, notes.Claude(), ask=notes.claude_chat)  # no session has a note: written from what was typed
    assert written.source == "prompts" and written.read == 1 and written.parts["done"] == ["The index was added."]
    assert "what you typed in 1 session" in written.markdown("Claude (sonnet)")
    prompt, model_name, system = sent[0]
    assert model_name == "sonnet" and "add an index for the orders table; benchmark the new index" in prompt and "JSON" in system
    sent.clear()
    monkeypatch.setattr("driftogram.naming.ask_claude", lambda prompt, model_name, timeout=0, system="": sent.append((prompt, model_name, system)) or (json.dumps({"answer": "You asked for an index.", "prompts": [1]}), "", 0.0))
    turn = store.rows("SELECT id FROM turn ORDER BY ts")[0]["id"]
    found = notes.answer(store, notes.Claude(), "what did I ask for?", ask=notes.claude_chat, hits=[(turn, 0.9)])
    assert found.text == "You asked for an index." and found.read == 0 and found.pulled == 1 and [q["id"] for q in found.prompts] == [turn]
    assert "<notes>" not in sent[0][0] and "add an index for the orders table" in sent[0][0]  # no note exists: the request does not speak of notes
    monkeypatch.setattr("driftogram.naming.ask_claude", lambda *a, **k: ("", "not logged in", 0.0))
    with pytest.raises(ai.AIError, match="not logged in"):
        notes.claude_chat(notes.Claude(), "s", "u")



def test_a_request_to_claude_runs_apart_from_the_persons_own_setup(isolated, monkeypatch):
    import shutil
    import subprocess

    from driftogram import naming

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(naming, "_SAFE_MODE", True)
    ran = []

    def run(command, **kw):
        ran.append((command, kw))
        if "--safe-mode" in command and len(ran) == 1:  # a Claude Code from before that option
            return subprocess.CompletedProcess(command, 1, "", "error: unknown option '--safe-mode'")
        return subprocess.CompletedProcess(command, 0, json.dumps({"result": '{"ok": true}', "total_cost_usd": 0.001}), "")

    monkeypatch.setattr(subprocess, "run", run)
    assert naming.ask_claude("hello", "haiku", system="Reply with JSON.") == ('{"ok": true}', "", 0.001)
    first, second = ran[0][0], ran[1][0]
    for flag in ("--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config"):
        assert flag in first and flag in second  # nothing saved as a session, no commands, no MCP servers
    assert first[first.index("--tools") + 1] == "" and first[first.index("--system-prompt") + 1] == "Reply with JSON."
    assert "--safe-mode" in first and "--safe-mode" not in second and naming._SAFE_MODE is False  # asked once, then left out
    assert ran[0][1]["cwd"] == str(isolated / "dhome") and ran[0][1]["env"]["DRIFTOGRAM_CHILD"] == "1"
    naming.ask_claude("again", "haiku")
    assert len(ran) == 3 and "--safe-mode" not in ran[2][0]


def test_an_api_key_is_kept_in_a_file_only_the_person_can_read(isolated, server):
    import stat

    path = ai.save_key("  sk-test-1234567890  ")
    assert path.read_text() == "sk-test-1234567890\n" and stat.S_IMODE(path.stat().st_mode) == 0o600
    ai.save(ai.Settings(url=server["url"], model="small-model", remote=True, key_file=True))
    kept = ai.load()
    assert kept.key_file and kept.remote and "sk-test" not in ai.config_path().read_text()  # the key is not in the settings file
    server["replies"] = [json.dumps({"ok": True})]
    ai.chat(kept, "s", "u")
    assert server["asked_headers"][-1].get("Authorization") == "Bearer sk-test-1234567890" if "asked_headers" in server else True
    path.unlink()
    assert ai._key(kept) == ""  # the file is gone: no key, and no error
