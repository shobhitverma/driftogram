"""Session titles, session filtering, and the --session option."""

import json

from driftogram import build, cli, pipeline
from driftogram.reader import read_session
from driftogram.store import SCHEMA_VERSION, Store

from .conftest import Transcript


def three_sessions(root):
    a = Transcript(root, session="aaaa1111-0000")
    a.title("Fix the video render")
    a.title("Fix the video render pipeline")  # Claude Code rewrites the title as the session goes on
    a.turn("render the vertical video cut")
    a.turn("fix the video subtitles timing")
    a.write()
    b = Transcript(root, session="bbbb2222-0000")
    b.t += 3600
    b.turn("point the domain nameservers at cloudflare, and then check that mail still arrives afterwards please")
    b.write()
    c = Transcript(root, session="cccc3333-0000", project="-work-other", cwd="/work/other")
    c.t += 7200
    c.title("Generated title")
    c.title("My own name", custom=True)
    c.title("Generated title again")
    c.turn("write unit tests for the parser", tools=[("Bash", {"command": "pytest", "description": "Run the tests"})])
    c.write()
    return a, b, c


def test_reader_takes_the_latest_title_and_a_custom_one_wins(isolated):
    a, b, c = three_sessions(isolated)
    assert read_session(a.path)[2] == {"aaaa1111-0000": ("Fix the video render pipeline", "claude")}
    assert read_session(b.path)[2] == {}
    assert read_session(c.path)[2] == {"cccc3333-0000": ("My own name", "user")}


def test_titles_are_cleaned_and_secrets_removed(transcript):
    t = transcript()
    t.title("  Deploy   with\nAPI_KEY=abcdef1234567890 " + "x" * 200)
    t.title(42)
    t.title("")
    t.turn("deploy it")
    title = read_session(t.write())[2]["s1"][0]
    assert "abcdef1234567890" not in title and "\n" not in title and len(title) <= 80


def test_every_session_gets_a_name_newest_first(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    sessions = build.session_names(store)
    assert [s["id"] for s in sessions] == ["cccc3333-0000", "bbbb2222-0000", "aaaa1111-0000"]
    names = {s["id"]: (s["name"], s["source"], s["turns"]) for s in sessions}
    assert names["aaaa1111-0000"] == ("Fix the video render pipeline", "title", 2)
    assert names["cccc3333-0000"] == ("My own name", "title", 1)
    name, source, _ = names["bbbb2222-0000"]  # no title: the first prompt, shortened
    assert source == "first prompt" and name.startswith("point the domain nameservers") and name.endswith("…") and len(name) <= 58


def test_sessions_with_the_same_name_are_told_apart(isolated):
    for sid in ("dddd0001", "dddd0002"):
        t = Transcript(isolated, session=sid)
        t.title("Same title")
        t.turn("a prompt about dns")
        t.write()
    store = Store()
    pipeline.refresh(store, quiet=True)
    names = [s["name"] for s in build.session_names(store)]
    assert len(set(names)) == 2 and all(n.startswith("Same title · dddd00") for n in names)


def test_export_without_text_does_not_leak_prompts_through_session_names(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    names = [s["name"] for s in build.build(store, text="none")["meta"]["sessions"]]
    assert len(set(names)) == 3 and all(n.startswith("Session of ") for n in names)  # by when it began: never from a prompt or an id


def test_page_data_carries_sessions_and_can_be_limited_to_some(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    data = build.build(store)
    sessions = data["meta"]["sessions"]
    assert len(data["asks"]["session"]) == data["asks"]["n"] == 4
    assert {sessions[i]["name"] for i in data["asks"]["session"]} == {s["name"] for s in sessions}
    assert sessions[data["actions"]["session"][0]]["id"] == "cccc3333-0000"
    only = build.build(store, sessions=["aaaa1111-0000"])
    assert only["asks"]["n"] == 2 and only["actions"]["n"] == 0 and only["meta"]["sessionFilter"] == 1
    both = build.build(store, project="/work/other", sessions=["cccc3333-0000", "aaaa1111-0000"])
    assert both["asks"]["n"] == 1 and both["actions"]["n"] == 1  # project and session combine


def test_finding_a_session_by_id_start_or_name(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    assert build.resolve_sessions(store, "aaaa1111-0000") == ["aaaa1111-0000"]
    assert build.resolve_sessions(store, "bbbb") == ["bbbb2222-0000"]
    assert build.resolve_sessions(store, "VIDEO render") == ["aaaa1111-0000"]
    assert build.resolve_sessions(store, "my own") == ["cccc3333-0000"]
    assert build.resolve_sessions(store, "nothing like this") == [] and build.resolve_sessions(store, "  ") == []


def test_title_set_by_the_user_is_kept_and_generated_ones_update(isolated):
    a, _, c = three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.set_titles({"cccc3333-0000": ("A later generated title", "claude"), "aaaa1111-0000": ("Newer title", "claude")})
    names = {s["id"]: s["name"] for s in build.session_names(store)}
    assert names["cccc3333-0000"] == "My own name" and names["aaaa1111-0000"] == "Newer title"


def test_session_option_on_the_command_line(isolated, capsys):
    three_sessions(isolated)
    assert cli.main(["--json", "--session", "video render"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["asks"]["count"] == 2 and len(out["sessions"]) == 3 and out["sessions"][0]["name"] == "My own name"
    assert cli.main(["--json", "--session", "no such session"]) == 2
    err = capsys.readouterr().err
    assert "No session matches" in err and "cccc3333  My own name" in err


def test_session_option_reaches_the_page(isolated):
    three_sessions(isolated)
    served = []

    def open_page(project, mode, model_name, no_open, session=None):
        from driftogram.server import App, Progress

        progress = Progress()
        s = cli.Session(None, "http://127.0.0.1:0/?t=test", progress, App(Store, project, mode, model_name, progress))
        served.append(s)
        return s

    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(cli, "_open_page", open_page)
    mp.setattr(cli, "_wait", lambda session: 0)
    try:
        assert cli.main(["--session", "bbbb"]) == 0
    finally:
        mp.undo()
    assert served[0].app.sessions == ["bbbb2222-0000"] and served[0].app.stats["turns"] == 1
    assert b'"sessionFilter":1' in served[0].app.page()


def test_forgetting_a_project_drops_its_sessions(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.forget(project="/work/other")
    assert [r["id"] for r in store.rows("SELECT id FROM session ORDER BY id")] == ["aaaa1111-0000"]
    store.forget(everything=True)
    assert store.count("session") == 0


def test_older_store_gains_titles_on_the_next_run(isolated):
    three_sessions(isolated)
    store = Store()
    pipeline.refresh(store, quiet=True)
    path = store.path
    store.db.execute("DROP TABLE session")
    store.set("schema_version", "2")
    store.close()
    store = Store()  # migrates, and marks every session file to be read again
    assert store.get("schema_version") == str(SCHEMA_VERSION) and store.count("session") == 0
    assert pipeline.refresh(store, quiet=True).new_turns == 0  # nothing is duplicated
    assert {r["title"] for r in store.rows("SELECT title FROM session")} == {"Fix the video render pipeline", "My own name"}
    assert store.count("turn") == 4 and path.exists()


def test_a_worktree_is_counted_under_its_repository_and_resumed_in_its_own_folder(isolated):
    from driftogram import build

    assert build.repository("/Users/a/src/shop/.worktrees/fix-cart") == "/Users/a/src/shop"
    assert build.repository("/Users/a/src/shop/.claude/worktrees/fix-cart") == "/Users/a/src/shop"
    assert build.repository("/Users/a/code/worktrees/shop/fix-cart") == "/Users/a/code/worktrees/shop"
    assert build.repository("/Users/a/conductor/workspaces/shop/lisbon") == "/Users/a/conductor/workspaces/shop"
    assert build.repository("/Users/a/src/shop") == "/Users/a/src/shop"
    assert build.repository("/Users/a/src/workspaces/notes.md") == "/Users/a/src/workspaces/notes.md"  # not a copy of anything
    assert build.project_labels([build.repository(p) for p in ("/Users/a/src/shop/.worktrees/x", "/Users/a/conductor/workspaces/api/rome")]) == ["shop", "api"]
