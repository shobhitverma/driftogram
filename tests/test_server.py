import json
import threading
import urllib.error
import urllib.request

import pytest

from driftogram import naming, pipeline, render
from driftogram.server import App, serve
from driftogram.store import Store

NASTY = 'close it </script><script>window.__pwned=1</script> <img src=x onerror=alert(1)> <!-- \u2028 & "quotes"'


def test_prompt_text_can_never_break_out_of_the_page():
    data = {"meta": {}, "asks": {"text": [NASTY]}, "actions": {}, "views": []}
    html = render.render_page(data, live=False)
    payload = html.split('<script type="application/json" id="data">')[1].split("</script>")[0]
    assert "<" not in payload and ">" not in payload and "&" not in payload and "\u2028" not in payload
    assert json.loads(payload)["asks"]["text"][0] == NASTY  # nothing is lost, only escaped
    assert html.count("window.__pwned") == 1 and "<script>window.__pwned" not in html
    assert "default-src 'none'" in html


def test_placeholder_text_inside_data_is_not_expanded():
    html = render.render_page({"meta": {}, "asks": {"text": ["/*__JS__*/ __DATA__ /*__CSS__*/"]}, "actions": {}, "views": []}, live=False)
    payload = html.split('id="data">')[1].split("</script>")[0]
    assert json.loads(payload)["asks"]["text"] == ["/*__JS__*/ __DATA__ /*__CSS__*/"]


@pytest.fixture
def running(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    server, address = serve(App(Store, None, "claude", "haiku"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base, token = address.split("/?t=")
    yield base, token
    server.shutdown()
    server.server_close()


def call(base, path, token=None, body=None, headers=None):
    request = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    if token:
        request.add_header("X-Driftogram-Token", token)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        with error:  # a refusal holds its connection until it is closed
            return error.code, error.read().decode()


def test_page_needs_the_token(running):
    base, token = running
    status, html = call(base, f"/?t={token}")
    assert status == 200 and "Driftogram" in html and '"live":true' in html
    assert call(base, "/")[0] == 403
    assert call(base, "/?t=wrong")[0] == 403
    assert call(base, "/api/text?page=asks&ids=x")[0] == 403
    assert call(base, "/nope", token)[0] == 404


def test_requests_from_other_sites_are_refused(running):
    base, token = running
    assert call(base, f"/?t={token}", headers={"Host": "evil.example"})[0] == 403  # DNS rebinding
    assert call(base, "/api/refit", token, {}, {"Origin": "https://evil.example"})[0] == 403
    assert call(base, "/api/rename", None, {"page": "asks", "topic": 0, "name": "x"})[0] == 403


def test_rename_views_and_text(running, monkeypatch):
    base, token = running
    status, body = call(base, "/api/rename", token, {"page": "asks", "topic": 0, "name": "<b>Video</b> work"})
    assert status == 200 and json.loads(body)["name"] == "bVideo/b work"
    assert call(base, "/api/rename", token, {"page": "asks", "topic": 0, "name": "  "})[0] == 400

    filters = {"topics": [0], "facets": {"project": [0]}}
    status, body = call(base, "/api/view", token, {"page": "asks", "name": "Video this week", "filters": filters, "keywords": ["video"]})
    view = json.loads(body)
    assert status == 200 and view["name"] == "Video this week" and view["filters"] == filters
    status, html = call(base, f"/?t={token}")
    assert "Video this week" in html and "bVideo/b work" in html

    store = Store()
    ids = [r["id"] for r in store.rows("SELECT id FROM turn LIMIT 3")]
    store.close()
    monkeypatch.setattr(naming, "ask_claude", lambda prompt, model, timeout=60: ('{"selection": "Clip rendering"}', "", 0.0))
    status, body = call(base, "/api/name", token, {"page": "asks", "filters": filters, "keywords": ["video"], "examples": ids})
    assert status == 200 and json.loads(body)["name"] == "Clip rendering" and json.loads(body)["name_source"] == "claude"
    monkeypatch.setattr(naming, "ask_claude", lambda prompt, model, timeout=60: ("", "no answer within 60 seconds", 0.0))
    status, body = call(base, "/api/name", token, {"page": "asks", "filters": {}, "examples": ids})
    assert status == 400 and "no answer" in body

    assert call(base, "/api/view/delete", token, {"id": view["id"]})[0] == 200
    status, body = call(base, "/api/text?page=asks&ids=" + ",".join(ids), token)
    assert status == 200 and set(json.loads(body)) == set(ids)
    assert call(base, "/api/rename", token, ["not", "an", "object"])[0] == 400


def test_naming_can_be_switched_off(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    app = App(Store, None, "keywords", "haiku")
    with pytest.raises(ValueError, match="switched off"):
        app.save_view({"page": "asks", "filters": {}, "examples": []}, ask=True)
    assert '"naming":"keywords"' in app.page().decode()


def test_progress_page_until_ready(history):
    from driftogram.server import Progress

    progress = Progress()
    server, address = serve(App(Store, None, "keywords", "haiku", progress))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base, token = address.split("/?t=")
        status, html = call(base, f"/?t={token}")
        assert status == 200 and "getting ready" in html and 'id="data"' not in html
        assert call(base, "/api/progress")[0] == 403
        progress.update("Reading sessions", 3, 10)
        progress.update("Embedding turns", 128, 512)
        state = json.loads(call(base, "/api/progress", token)[1])
        assert state.pop("samples") == []  # nothing has been read into this store yet
        assert state.pop("elapsed") >= 0 and "left" in state and state.pop("left") in (None, 0)
        assert 0.1 < state.pop("overall") < 0.3 and state.pop("left_all") is None and state.pop("facts") == {} and state.pop("actions") is False
        assert state == {"phase": "Embedding turns", "done": 128, "total": 512, "ready": False, "error": "",
                         "steps": ["Reading sessions"]}
        progress.fail("offline")
        assert json.loads(call(base, "/api/progress", token)[1])["error"] == "offline"
        pipeline.refresh(Store(), quiet=True)
        progress.finish()
        status, html = call(base, f"/?t={token}")
        assert 'id="data"' in html
    finally:
        server.shutdown()
        server.server_close()


def test_page_is_built_once_and_rebuilt_only_when_the_store_changes(history, monkeypatch):
    from driftogram import build

    store = Store()
    pipeline.refresh(store, quiet=True)
    calls = []
    real = build.build
    monkeypatch.setattr(build, "build", lambda *a, **k: calls.append(1) or real(*a, **k))
    app = App(Store, None, "keywords", "haiku")
    first = app.page()
    assert app.page() is first and len(calls) == 1  # a reload costs nothing
    assert app.stats["turns"] == 45 and app.stats["topics"] >= 3
    app.rename({"page": "asks", "topic": 0, "name": "Renamed"})
    assert b"Renamed" in app.page() and len(calls) == 2
    store.db.execute("DELETE FROM turn WHERE id IN (SELECT id FROM turn LIMIT 1)")
    store.db.commit()
    app.page()
    assert len(calls) == 3  # something else changed the store, such as the background hook


def test_similar_and_search_by_meaning(running):
    base, token = running
    store = Store()
    video = store.rows("SELECT id FROM turn WHERE prompt LIKE '%video%' LIMIT 1")[0]["id"]
    store.close()
    status, body = call(base, "/api/similar", token, {"id": video})
    hits = json.loads(body)["hits"]
    assert status == 200 and len(hits) == 30 and all(len(h) == 2 for h in hits) and video not in [h[0] for h in hits]
    assert json.loads(call(base, "/api/similar", token, {"id": "nope"})[1]) == {"hits": []}
    status, body = call(base, "/api/search", token, {"q": "nameservers for the domain"})
    assert status == 200 and len(json.loads(body)["hits"]) == 30
    assert call(base, "/api/search", token, {"q": "  "})[0] == 400
    assert call(base, "/api/search", None, {"q": "dns"})[0] == 403


def test_naming_is_offered_on_the_page_and_the_answer_is_kept(history, monkeypatch):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    asked = []

    def fake(prompt, model, timeout=60):
        asked.append(model)
        keys = [line.split('"')[1] for line in prompt.splitlines() if line.startswith("<cluster")]
        return json.dumps({k: f"Named {k}" for k in keys}), "", 0.0

    monkeypatch.setattr(naming, "ask_claude", fake)
    app = App(Store, None, "ask", "haiku")
    assert '"naming":"ask"' in app.page().decode() and not asked  # offered, nothing sent

    kept = app.choose_naming({"mode": "keywords"})
    assert kept == {"mode": "keywords", "named": 0, "error": ""} and not asked
    assert '"naming":"keywords"' in app.page().decode()

    done = app.choose_naming({"mode": "claude"})
    assert done["mode"] == "claude" and done["named"] >= 3 and set(asked) == {"haiku"}
    store = Store()
    assert store.get("names") == "claude" and store.get("name_model") == "haiku"
    assert store.rows("SELECT 1 FROM topic WHERE name LIKE 'Named %'")
    store.close()
    assert '"naming":"claude"' in app.page().decode() and "Named " in app.page().decode()


def test_colour_mode_is_kept_for_the_waiting_page_and_the_next_run(history):
    from driftogram.server import Progress

    progress = Progress()
    server, address = serve(App(Store, None, "keywords", "haiku", progress))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base, token = address.split("/?t=")
        waiting = call(base, f"/?t={token}")[1]
        assert 'id="theme"' in waiting and '<html lang="en">' in waiting
        assert call(base, "/api/theme", None, {"theme": "dark"})[0] == 403
        assert call(base, "/api/theme", token, {"theme": "purple"})[0] == 400
        assert json.loads(call(base, "/api/theme", token, {"theme": "dark"})[1]) == {"theme": "dark"}
        assert call(base, "/api/pays", None, {"pays": "flat"})[0] == 403 and call(base, "/api/pays", token, {"pays": "nothing"})[0] == 400
        assert json.loads(call(base, "/api/pays", token, {"pays": "flat"})[1]) == {"pays": "flat"}
        assert '<html lang="en" data-theme="dark">' in call(base, f"/?t={token}")[1]
        pipeline.refresh(Store(), quiet=True)
        progress.finish()
        page = call(base, f"/?t={token}")[1]
        assert 'id="data"' in page and '"theme":"dark"' in page
        # Changing it again reaches a page that was already built.
        call(base, "/api/theme", token, {"theme": "auto"})
        assert '"theme":"auto"' in call(base, f"/?t={token}")[1]
    finally:
        server.shutdown()
        server.server_close()
    store = Store()
    assert store.get("theme") == "auto"
    store.close()


def test_the_repeat_panel_says_what_to_do_about_prompts_a_program_sent():
    html = render.render_page({"meta": {}, "asks": {}, "actions": {}, "views": []}, live=False)
    assert "Not typed by you?" in html and 'driftogram ignore \\"how it starts\\"' in html


def test_progress_says_how_long_it_has_been_and_how_long_is_left():
    from driftogram.server import Progress

    clock = [1000.0]
    progress = Progress(clock=lambda: clock[0])
    progress.update("Reading sessions", 1, 50)
    clock[0] += 30
    progress.update("Embedding turns", 0, 2000)
    state = progress.snapshot()
    assert state["elapsed"] == 30 and state["left"] is None  # too early in this step to say
    clock[0] += 20
    progress.update("Embedding turns", 500, 2000)
    state = progress.snapshot()
    assert state["elapsed"] == 50 and state["left"] == 60  # a quarter took 20 s, so three more take 60
    progress.update("Finding topics", 0, 0)
    assert progress.snapshot()["left"] is None  # a step that is not counted has no estimate


def test_the_waiting_page_shows_time_and_the_model_download():
    from importlib.resources import files

    page = (files("driftogram") / "web" / "progress.html").read_text(encoding="utf-8")
    assert "so far" in page and "left" in page and "Downloading" in page


def test_the_page_opens_on_highlights_and_offers_search_by_meaning_and_a_skill_request():
    html = render.render_page({"meta": {}, "asks": {}, "actions": {}, "views": []}, live=False)
    assert 'data-panel="sessions"' in html and 'id: "sessions", title: "Sessions", panels: ["sessions", "tree"]' in html
    assert 'data-panel="home"' in html and 'id: "home", title: "Highlights", panels: ["home"]' in html
    assert 'nav: { asks: "home", actions: "sessions" }' in html  # the view the page opens on
    for words in ("Find a session by what you remember", "You keep typing these", "Where the money went", "Copy for CLAUDE.md"):
        assert words in html
    assert "Find by meaning" in html and "type what you remember, then Enter" in html
    assert "Copy a skill request" in html and "D.meta.skillPrompt" in html


def test_progress_gives_one_figure_for_the_whole_run_and_time_left():
    from driftogram.server import Progress

    now = [1000.0]
    progress = Progress(clock=lambda: now[0])
    seen = [progress.snapshot()["overall"]]
    for phase, done, total, seconds in (("Reading sessions", 5, 10, 2), ("Reading sessions", 10, 10, 2), ("Embedding turns", 50, 100, 5),
                                        ("Embedding actions", 100, 1000, 10), ("Embedding actions", 500, 1000, 40),
                                        ("Finding topics", 0, 0, 8), ("Finding action groups", 0, 0, 8), ("Building the page", 0, 0, 2)):
        now[0] += seconds
        progress.update(phase, done, total)
        seen.append(progress.snapshot()["overall"])
    assert seen == sorted(seen) and seen[0] == 0 and 0.9 < seen[-1] < 1  # it only ever goes forward, and ends near the top
    assert 0.3 < seen[5] < 0.6  # half-way through the longest step
    progress.update("Embedding actions", 500, 1000)  # a step reported again never takes the figure back
    assert progress.snapshot()["overall"] >= seen[-1]
    early = Progress(clock=lambda: now[0])
    assert early.snapshot()["left_all"] is None  # nothing to go on yet
    now[0] += 30
    early.update("Embedding actions", 300, 1000)
    left = early.snapshot()["left_all"]
    assert left is not None and 20 < left < 120


def test_the_waiting_page_is_told_what_has_been_found(history):
    from driftogram import pipeline
    from driftogram.server import App, Progress

    store = Store()
    pipeline.refresh(store, allow_fit=False)
    store.close()
    facts = App(Store, None, "keywords", "haiku", Progress()).facts()
    assert facts["turns"] == 45 and facts["sessions"] == 1 and facts["actions"] == 90 and facts["since"] > 0
    assert App(Store, "/work/demo", "keywords", "haiku", Progress()).facts() == {}  # limited to a project: say nothing wider


def test_a_question_can_be_asked_from_the_page(running, monkeypatch):
    from driftogram import ai, notes

    base, token = running
    assert call(base, "/api/ask", None, {"q": "what is unfinished?"})[0] == 403
    assert call(base, "/api/ask", token, {"q": " "})[0] == 400
    status, body = call(base, "/api/ask", token, {"q": "what is unfinished?"})
    assert status == 400 and "driftogram ai" in body  # no model has been chosen
    ai.save(ai.Settings(url="http://127.0.0.1:1/v1", model="small-model"))
    asked = []
    monkeypatch.setattr(notes, "answer", lambda store, settings, question, ask=None, hits=None: asked.append((question, len(hits))) or notes.Answer())
    status, body = call(base, "/api/ask", token, {"q": "what is unfinished?"})
    assert status == 400 and "Nothing in your history is close" in body  # no note and no prompt near it
    quoted = [{"id": "t1", "session": "s1", "ts": 5.0, "text": "benchmark the index"}]
    monkeypatch.setattr(notes, "answer", lambda store, settings, question, ask=None, hits=None: notes.Answer("The benchmark.", ["s-one"], 2, quoted, 12))
    status, body = call(base, "/api/ask", token, {"q": "what is unfinished?"})
    assert status == 200 and json.loads(body) == {"answer": "The benchmark.", "sessions": ["s-one"], "read": 2, "model": "small-model", "prompts": quoted, "pulled": 12}
    assert asked[0][0] == "what is unfinished?" and asked[0][1] > 0  # the prompts closest to the question came with it


def test_a_model_monitors_and_a_reading_run_from_the_page(running, monkeypatch, tmp_path):
    import time as clock

    from driftogram import ai, notes

    base, token = running
    monkeypatch.setattr(ai, "detect", lambda timeout=0.6: [("ollama", "http://127.0.0.1:11434/v1", ["small-model"])])
    assert call(base, "/api/ai")[0] == 403
    state = json.loads(call(base, "/api/ai", token)[1])
    assert state["chosen"] == "" and state["servers"][0]["name"] == "Ollama" and state["monitors"] == []

    status, body = call(base, "/api/ai/use", token, {"target": "https://api.example.com/v1", "model": "m"})
    assert status == 400 and "local network" in body  # the page never sends prompts off this computer
    assert call(base, "/api/ai/use", token, {"target": str(tmp_path / "missing.gguf")})[0] == 400
    monkeypatch.setattr(ai, "models", lambda url, key="", timeout=3.0: ["small-model", "big-model"])
    assert call(base, "/api/ai/use", token, {"target": "ollama"})[0] == 400  # two models: say which
    state = json.loads(call(base, "/api/ai/use", token, {"target": "ollama", "model": "small-model"})[1])
    assert state["chosen"] == "small-model" and len(state["monitors"]) == 3 and state["waiting"] > 0
    assert ai.load() == ai.Settings(url="http://127.0.0.1:11434/v1", model="small-model")

    state = json.loads(call(base, "/api/monitor", token, {"name": "New dependency", "ask": "Was a dependency added without being asked?", "level": "alert"})[1])
    assert state["monitors"][-1] == {"name": "New dependency", "ask": "Was a dependency added without being asked?", "level": "alert"}
    assert call(base, "/api/monitor", token, {"name": "new dependency", "ask": "again?"})[0] == 400
    assert call(base, "/api/monitor", token, {"name": "", "ask": ""})[0] == 400
    state = json.loads(call(base, "/api/monitor/delete", token, {"name": "New dependency"})[1])
    assert len(state["monitors"]) == 3 and "Tests weakened" in notes.monitors_path().read_text()

    def reply(settings, system, user, max_tokens=0, timeout=0):
        return json.dumps({} if "Questions:" in user else {"summary": "Wanted something; got it.", "outcome": "done"})

    monkeypatch.setattr(ai, "chat", reply)
    monkeypatch.setattr(notes, "regroup", lambda store, embed: 0)
    real = notes.analyse
    monkeypatch.setattr(notes, "analyse", lambda store, live, **kw: real(store, live, ask=reply, **kw))
    waiting = state["waiting"]
    assert call(base, "/api/analyse", token, {})[0] == 200
    for _ in range(200):
        state = json.loads(call(base, "/api/ai", token)[1])
        if not state["run"]["running"]:
            break
        clock.sleep(0.05)
    assert state["run"] == {"running": False, "done": waiting - 1, "total": waiting, "stopped": "", "read": waiting, "started": state["run"]["started"]}, state
    assert state["waiting"] == 0 and state["read"] == waiting
    real_brief = notes.brief
    monkeypatch.setattr(notes, "brief", lambda store, live, **kw: real_brief(
        store, live, **{**kw, "ask": lambda settings, system, user, max_tokens=0, timeout=0: json.dumps({"done": ["Something was finished."], "open": []})}))
    assert call(base, "/api/brief", None, {})[0] == 403
    status, body = call(base, "/api/brief", token, {})
    assert status == 200, body
    written = json.loads(body)
    assert written["parts"] == [{"title": "Got done", "lines": ["Something was finished."]}] and written["read"] == waiting
    assert written["model"] == "small-model" and written["markdown"].startswith("# The last 7 days in brief")
    assert json.loads(call(base, "/api/ai/use", token, {"off": True})[1])["chosen"] == ""
    assert call(base, "/api/brief", token, {})[0] == 400


def test_the_state_of_a_run_is_never_newer_than_the_counts_beside_it(history, monkeypatch):
    """A run that ends while the counts are being read must not be reported as ended with the
    counts from before its last session was saved."""
    from driftogram import ai, notes

    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    ai.save(ai.Settings(url="http://127.0.0.1:1/v1", model="small-model"))
    app = App(Store, None, "keywords", "haiku")
    app.reading.update(running=True, done=4, total=5)
    real = notes.waiting

    def waiting_while_the_run_ends(store, monitors, days=None):
        found = real(store, monitors, days)  # counted before the last session is saved...
        app.reading.update(running=False, done=5, read=5)  # ...and the run ends before the answer is put together
        return found

    monkeypatch.setattr(notes, "waiting", waiting_while_the_run_ends)
    state = app.ai_state()
    assert state["waiting"] > 0 and state["run"]["running"] is True  # still running, as far as these counts know
    assert app.ai_state()["run"]["running"] is False  # the next look has both


NODE = __import__("shutil").which("node")  # looked up now: the tests' own PATH hides programs


def test_the_pages_script_parses(tmp_path):
    """A slip in app.js breaks the whole page and no Python test would notice. Needs node."""
    import subprocess
    from pathlib import Path

    node = NODE
    if not node:
        pytest.skip("node is not installed")
    web = Path(render.__file__).parent / "web"
    for name in ("app.js",):
        copy = tmp_path / name.replace(".js", ".mjs")
        copy.write_text((web / name).read_text(encoding="utf-8"), encoding="utf-8")
        done = subprocess.run([node, "--check", str(copy)], capture_output=True, text=True)  # noqa: S603
        assert done.returncode == 0, done.stderr[:600]


def test_new_sessions_are_read_by_themselves_when_asked_and_plugged_in(history, transcript, monkeypatch, capsys):
    import time as clock

    from driftogram import ai, cli, notes

    second = transcript(session="s-two")
    second.turn("check the dns propagation for the new domain")
    second.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    ai.save(ai.Settings(url="http://127.0.0.1:1/v1", model="small-model"))
    assert "auto" not in ai.config_path().read_text() and ai.load().auto is False

    def reply(settings, system, user, max_tokens=0, timeout=0):
        return json.dumps({} if "Questions:" in user else {"summary": "Wanted something; got it.", "outcome": "done"})

    monkeypatch.setattr(notes, "regroup", lambda store, embed: 0)
    real = notes.analyse
    monkeypatch.setattr(notes, "analyse", lambda store, live, **kw: real(store, live, ask=reply, **kw))
    plugged = [False]
    monkeypatch.setattr(ai, "on_mains", lambda: plugged[0])
    app = App(Store, None, "keywords", "haiku")

    def finish():
        for _ in range(400):
            if not app.reading["running"]:
                return
            clock.sleep(0.02)

    assert app.auto_read() is False  # not asked for
    assert cli.main(["ai", "auto", "on"]) == 0 and "plugged in" in capsys.readouterr().out and ai.load().auto is True
    state = app.ai_state()
    assert state["auto"] is True and state["mains"] is False and state["run"]["running"] is False  # on battery: it waits
    plugged[0] = True
    assert app.auto_read() is True  # plugged in: it starts, without the ten-minute wait a failed try would cost
    finish()
    assert app.reading["read"] > 0 and app.reading["stopped"] == ""
    assert app.auto_read() is False  # nothing waits, and it has just tried

    # Unplugged part-way: a read that started by itself stops, and may start again at once when plugged in.
    store = Store()
    store.db.execute("DELETE FROM session_note")
    store.db.commit()
    store.close()
    app.auto_tried = 0.0
    seen = []

    def unplug_after_one(settings, system, user, max_tokens=0, timeout=0):
        seen.append(user)
        plugged[0] = False
        return reply(settings, system, user)

    monkeypatch.setattr(notes, "analyse", lambda store, live, **kw: real(store, live, ask=unplug_after_one, **kw))
    assert app.auto_read() is True
    finish()
    assert "unplugged" in app.reading["stopped"] and app.reading["read"] == 1 and app.auto_tried == 0.0
    plugged[0] = True
    monkeypatch.setattr(notes, "analyse", lambda store, live, **kw: real(store, live, ask=reply, **kw))
    assert app.auto_read() is True
    finish()
    assert app.reading["stopped"] == ""

    # A change of model from the page keeps the choice; Stop means not again in this run of the page.
    monkeypatch.setattr(ai, "models", lambda url, key="", timeout=3.0: ["other-model"])
    app.ai_use({"off": True})
    assert app.ai_use({"target": "ollama", "model": "other-model"})["auto"] is True
    assert app.ai_use({"auto": False})["auto"] is False and ai.load().auto is False
    app.ai_use({"auto": True})  # turning it on may start a read at once
    app.read_sessions({"stop": True})
    finish()
    store = Store()
    store.db.execute("DELETE FROM session_note")  # every session waits again
    store.db.commit()
    store.close()
    assert app.auto_read() is False and app.reading["running"] is False
    assert cli.main(["ai", "auto", "off"]) == 0 and ai.load().auto is False
    assert cli.main(["ai", "auto"]) == 2


def test_guardrails_are_written_tried_and_switched_from_the_page(running):
    from driftogram import guard

    base, token = running
    assert call(base, "/api/guard/save", None, {"name": "x", "match": ["x"]})[0] == 403
    status, body = call(base, "/api/guard/try", token, {"match": "^make ", "applies": ["commands"]})
    tried = json.loads(body)
    assert status == 200 and tried["count"] > 0 and tried["looked"] >= tried["count"] and tried["examples"][0]["target"]
    assert call(base, "/api/guard/try", token, {"match": "("})[0] == 400
    state = json.loads(call(base, "/api/guard/save", token, {"name": "Tests run", "match": "^make ", "applies": ["commands"], "level": "note"})[1])
    mine = next(r for r in state["rails"] if r["name"] == "Tests run")
    assert mine["n"] == tried["count"] and mine["hits"][0]["how"] == "log" and len(state["rails"]) > 5  # the starters came with it
    assert call(base, "/api/guard/save", token, {"name": "tests run", "match": "x"})[0] == 400  # the name is taken
    state = json.loads(call(base, "/api/guard/save", token, {"was": "Tests run", "name": "Tests", "match": "^make", "level": "block"})[1])
    assert [r["level"] for r in state["rails"] if r["name"] == "Tests"] == ["block"] and all(r["name"] != "Tests run" for r in state["rails"])
    state = json.loads(call(base, "/api/guard/switch", token, {"name": "Tests", "on": False})[1])
    assert next(r for r in state["rails"] if r["name"] == "Tests")["enabled"] is False
    assert call(base, "/api/guard/switch", token, {"name": "nothing", "on": True})[0] == 400
    state = json.loads(call(base, "/api/guard/live", token, {"on": True})[1])
    assert state["live"] is True and "hook was added" in state["said"] and guard.live_is_on()
    assert json.loads(call(base, "/api/guard/live", token, {"on": False})[1])["live"] is False
    state = json.loads(call(base, "/api/guard/delete", token, {"name": "Tests"})[1])
    assert all(r["name"] != "Tests" for r in state["rails"]) and call(base, "/api/guard/delete", token, {"name": "Tests"})[0] == 400
    status, body = call(base, "/api/guard/draft", token, {"text": "never touch prod"})
    assert status == 400 and "local AI model" in body
    assert call(base, "/api/guard/nonsense", token, {})[0] == 404

    # A finding is marked reviewed, a ready-made set is added, and the findings come as a table.
    state = json.loads(call(base, "/api/guard/save", token, {"name": "Make", "match": "^make ", "applies": ["commands"]})[1])
    mine = next(r for r in state["rails"] if r["name"] == "Make")
    hit = mine["hits"][0]
    assert mine["unreviewed"] == mine["n"] and hit["reviewed"] == 0
    state = json.loads(call(base, "/api/guard/review", token, {"key": hit["key"], "ref": hit["ref"], "on": True})[1])
    mine = next(r for r in state["rails"] if r["name"] == "Make")
    assert mine["unreviewed"] == mine["n"] - 1 and mine["hits"][0]["reviewed"] > 0
    state = json.loads(call(base, "/api/guard/review", token, {"name": "Make", "all": True})[1])
    assert next(r for r in state["rails"] if r["name"] == "Make")["unreviewed"] == 0
    state = json.loads(call(base, "/api/guard/pack", token, {"pack": "finance"})[1])
    assert state["said"] == "Added 9 policies." and state["packs"][0]["missing"] == 0
    assert call(base, "/api/guard/pack", token, {"pack": "nonsense"})[0] == 400
    assert call(base, "/api/guard/report.csv", None)[0] == 403
    status, text = call(base, "/api/guard/report.csv", token)
    assert status == 200 and text.startswith("when,policy,level") and ",Make,review," in text



def test_the_page_reads_the_lists_of_skills_only_when_asked(running, monkeypatch):
    from driftogram import suggest

    base, token = running
    asked = []
    listing = b"- [make-helper](https://example.com/make) - Write and repair a Makefile and its targets for a project\n"
    monkeypatch.setattr(suggest, "_download", lambda url: asked.append(url) or listing)
    assert call(base, "/api/skills/update", None, {})[0] == 403 and asked == []
    status, body = call(base, "/api/skills/update", token, {})
    state = json.loads(body)
    assert status == 200 and asked and all(url.startswith("https://") for url in asked)
    assert state["items"] >= 1 and {"name", "home", "local"} <= set(state["listed"][0]) and isinstance(state["found"], list)


def test_a_hosted_model_is_connected_only_with_an_address_a_model_and_a_key(running):
    from driftogram import ai

    base, token = running
    assert call(base, "/api/ai/key", None, {"url": "https://api.example.com/v1", "model": "m", "key": "12345678"})[0] == 403
    for body, said in (({"url": "http://api.example.com/v1", "model": "m", "key": "12345678"}, "https://"),
                       ({"url": "https://api.example.com/v1", "model": "", "key": "12345678"}, "which model"),
                       ({"url": "https://api.example.com/v1", "model": "m", "key": "short"}, "API key")):
        status, text = call(base, "/api/ai/key", token, body)
        assert status == 400 and said in text
    status, text = call(base, "/api/ai/key", token, {"url": "https://127.0.0.1:1/v1", "model": "m", "key": "12345678"})
    assert status == 400 and "nothing was saved" in text and not ai.key_path().exists() and ai.load() is None  # it did not answer: nothing kept


def test_estimate_follows_the_work_that_is_left() -> None:
    """Once the size of the run is known, the time left comes from it, at this computer's measured pace."""
    from driftogram.server import Progress

    now = [0.0]
    progress = Progress(clock=lambda: now[0])
    progress.update("Reading sessions", 5, 10)
    now[0] = 4.0
    assert progress.snapshot()["left_all"] is None  # nothing is known of the size yet
    progress.plan(turns=4000, actions=0)
    progress.update("Embedding turns", 0, 4000)
    now[0] = 6.0
    early = progress.snapshot()["left_all"]
    assert 60 <= early <= 150  # 4,000 turns are not "under a minute"
    now[0] = 4.0 + 80.0
    progress.update("Embedding turns", 2000, 4000)  # half done in 80 s: twice as slow as planned
    slow = progress.snapshot()
    assert 80 <= slow["left_all"] <= 200 and 0.3 < slow["overall"] < 0.6
    progress.update("Building the page", 0, 0)
    now[0] += 1.0
    assert progress.snapshot()["left_all"] <= 30
