import json

import pytest

from driftogram import cli, naming
from driftogram.store import Store


@pytest.fixture(autouse=True)
def no_server(monkeypatch):
    """Record what would be served, without opening a browser or blocking."""
    served = []

    def open_page(project, mode, model_name, no_open, session=None):
        from driftogram.server import App, Progress

        progress = Progress()
        session = cli.Session(None, "http://127.0.0.1:0/?t=test", progress, App(Store, project, mode, model_name, progress))
        served.append((project, mode, model_name, session))
        return session

    monkeypatch.setattr(cli, "_open_page", open_page)
    monkeypatch.setattr(cli, "_wait", lambda session: 0)
    monkeypatch.setattr(cli, "_stop", lambda session, message, code: (session and session.progress.fail(message)) or code)
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    return served


def test_no_history_is_a_clear_message_not_a_crash(capsys):
    assert cli.main([]) == 1
    assert "No Claude Code history found" in capsys.readouterr().err


def test_default_run_builds_and_serves(history, no_server, capsys):
    assert cli.main([]) == 0
    err = capsys.readouterr().err
    assert "45 turns and 90 actions" in err and "topics at the top level." in err and "flagged" in err
    assert "readable only by you" in err  # first run says where history is kept and for how long
    assert no_server and no_server[0][1] == "claude"  # naming is on unless switched off
    state = no_server[0][3].progress.snapshot()
    assert state["ready"] and "Reading sessions" in state["steps"] and "Finding topics" in state["steps"]
    cli.main([])
    assert "readable only by you" not in capsys.readouterr().err


def test_first_run_asks_nothing_and_names_topics_with_claude(history, monkeypatch, no_server, capsys):
    asked = []

    def fake(prompt, model, timeout=60):
        asked.append(model)
        keys = [line.split('"')[1] for line in prompt.splitlines() if line.startswith("<cluster")]
        return json.dumps({k: f"Topic {k}" for k in keys}), "", 0.0

    monkeypatch.setattr(naming, "ask_claude", fake)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("the first run must not stop to ask"))
    assert cli.main([]) == 0
    err = capsys.readouterr().err
    assert "Topics get short names from Claude (haiku)" in err and "To send nothing: driftogram --names keywords" in err
    assert "Named" in err and asked and set(asked) == {"haiku"}
    store = Store()
    assert store.get("names") == "claude" and store.get("names_pending") == "0"
    assert store.rows("SELECT 1 FROM topic WHERE name LIKE 'Topic %'")
    store.close()
    assert no_server[-1][1] == "claude"
    first = len(asked)
    assert cli.main([]) == 0  # nothing new to name, nothing sent, and the note is not repeated
    assert len(asked) == first and "Topics get short names" not in capsys.readouterr().err


def test_naming_is_tried_again_after_it_failed_outright(history, monkeypatch, capsys):
    assert cli.main([]) == 0  # `claude` is not found in tests
    assert "Using keyword names; will retry on the next run" in capsys.readouterr().err
    store = Store()
    assert store.get("names_pending") == "1"
    store.close()
    monkeypatch.setattr(naming, "ask_claude", lambda prompt, model, timeout=60: (json.dumps(
        {line.split('"')[1]: "A name" for line in prompt.splitlines() if line.startswith("<cluster")}), "", 0.0))
    assert cli.main([]) == 0
    assert "Named" in capsys.readouterr().err
    store = Store()
    assert store.get("names_pending") == "0"
    store.close()


def test_keywords_and_json_send_nothing(history, monkeypatch, capsys):
    monkeypatch.setattr(naming, "ask_claude", lambda *a, **k: pytest.fail("nothing may be sent"))
    assert cli.main(["--json"]) == 0  # a script reading JSON does not switch naming on
    capsys.readouterr()
    store = Store()
    assert store.get("names") is None
    store.close()
    assert cli.main(["--names", "keywords"]) == 0
    assert "Topics get short names" not in capsys.readouterr().err
    assert cli.main([]) == 0


def test_names_flag_selects_the_model_and_names_new_topics(history, monkeypatch, no_server, capsys):
    asked = []

    def fake(prompt, model, timeout=60):
        asked.append(model)
        keys = [line.split('"')[1] for line in prompt.splitlines() if line.startswith("<cluster")]
        return json.dumps({k: f"Topic {k}" for k in keys}), "", 0.0

    monkeypatch.setattr(naming, "ask_claude", fake)
    assert cli.main(["--names", "sonnet"]) == 0
    assert asked and set(asked) == {"sonnet"}  # at most one request per page, on the chosen model
    first = len(asked)
    assert first <= 2 and "Named" in capsys.readouterr().err
    cli.main([])
    assert len(asked) == first  # an ordinary refresh makes no model call
    store = Store()
    assert store.get("name_model") == "sonnet" and store.get("names") == "claude"
    store.close()
    assert no_server[-1][1:3] == ("claude", "sonnet")
    assert no_server[-1][3].progress.ready


def test_naming_failure_never_fails_the_run(history, monkeypatch, capsys):
    monkeypatch.setattr(naming, "ask_claude", lambda *a, **k: ("", "the `claude` command was not found", 0.0))
    assert cli.main(["--names", "haiku"]) == 0
    assert "Using keyword names" in capsys.readouterr().err


def test_json_export_share_forget(history, tmp_path, capsys):
    assert cli.main(["--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["asks"]["count"] == 45 and summary["asks"]["topics"][0]["examples"]

    page = tmp_path / "page.html"
    assert cli.main(["export", "-o", str(page)]) == 0
    html = page.read_text()
    assert '"live":false' in html and "render the vertical video cut" in html
    assert "contains the text of your prompts" in capsys.readouterr().err
    assert cli.main(["export", "-o", str(page), "--no-text"]) == 0
    assert "render the vertical video cut" not in page.read_text()

    card = tmp_path / "card.png"
    assert cli.main(["share", "-o", str(card)]) == 0
    assert card.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    assert cli.main(["forget"]) == 2
    assert cli.main(["forget", "--all"]) == 2  # refuses without confirmation when it cannot ask
    assert cli.main(["forget", "--before", "not-a-date", "--yes"]) == 2
    assert cli.main(["forget", "--all", "--yes"]) == 0
    store = Store()
    assert store.count("turn") == 0
    store.close()


def test_share_card_rows_hide_topics(history):
    from driftogram.share import card_rows

    cli.main(["--json"])
    store = Store()
    _, rows = card_rows(store, 30, [])
    assert rows and all(len(r["shares"]) == 30 for r in rows)
    hidden = rows[0]["name"]
    assert hidden not in [r["name"] for r in card_rows(store, 30, [hidden.upper()])[1]]
    store.close()


def test_hook_mode_is_silent_and_does_nothing_until_set_up(history, monkeypatch, capsys):
    assert cli.main(["--quiet"]) == 0
    assert not (Store().path.parent / "nope").exists()
    store = Store()
    assert store.count("turn") == 0  # Driftogram has not been run by hand yet
    store.close()
    cli.main(["--json"])
    capsys.readouterr()
    monkeypatch.setenv("DRIFTOGRAM_CHILD", "1")
    assert cli.main(["--quiet"]) == 0
    monkeypatch.delenv("DRIFTOGRAM_CHILD")
    assert cli.main(["--quiet"]) == 0
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_hook_chooses_its_tier_automatically_and_runs_at_low_priority(history, monkeypatch):
    from driftogram import resources

    cli.main(["--json"])
    applied = []
    monkeypatch.setattr(resources, "apply", applied.append)
    for machine, expected in ((resources.Machine(16, 64000, 30000), "high"), (resources.Machine(4, 8000, 3000), "standard"),
                              (resources.Machine(2, 4000, 900), "low")):
        monkeypatch.setattr(resources, "machine", lambda m=machine: m)
        assert cli.main(["--quiet"]) == 0
        assert applied[-1].name == expected and applied[-1].polite


def test_keep_setting_and_bad_values(history, capsys):
    assert cli.main(["--keep", "soon"]) == 2
    assert cli.main(["--keep", "1", "--json"]) == 1  # everything in the fixture is older than a day
    said = capsys.readouterr().err
    assert "longer ago than the 1 days" in said and "driftogram --keep forever" in said  # it says why, and what brings them back
    assert cli.main(["--keep", "forever", "--json"]) == 0  # and that does bring them back, counted once
    assert json.loads(capsys.readouterr().out)
    store = Store()
    assert store.count("turn") == store.db.execute("SELECT SUM(turns) FROM history_day WHERE dim='total'").fetchone()[0]
    store.close()


def test_page_is_not_opened_for_json_export_or_share(history, no_server, tmp_path):
    cli.main(["--json"])
    cli.main(["export", "-o", str(tmp_path / "p.html")])
    cli.main(["share", "-o", str(tmp_path / "c.png")])
    assert no_server == []


def test_a_run_with_nothing_to_show_says_so_on_the_page(transcript, no_server, capsys):
    transcript().write()  # a Claude folder with an empty session
    assert cli.main([]) == 1
    assert "No finished turns" in no_server[0][3].progress.snapshot()["error"]


def _wrapper_sessions(transcript, n=12):
    for k in range(n):
        t = transcript(session=f"w{k:02d}")
        t.t += k * 600
        t.turn(f"Handoff summary from the previous session. Continue from where it stopped: part {k} of the video work")
        t.turn(f"render the vertical video cut, take {k}")
        t.turn(f"add a dns record for mail, host {k}")
        t.write()


def _ignored(transcript, capsys, n=12):
    """A history where the user has said how the wrapper's prompts start."""
    _wrapper_sessions(transcript, n)
    cli.main(["--json", "--names", "keywords"])
    assert cli.main(["ignore", "Handoff summary from the previous session"]) == 0
    return capsys.readouterr()


def test_nothing_is_left_out_until_the_user_says_so(transcript, capsys):
    _wrapper_sessions(transcript)
    assert cli.main(["--names", "keywords"]) == 0
    err = capsys.readouterr().err
    assert "Left out" not in err and "36 turns" in err


def test_json_counts_automatic_prompts(transcript, capsys):
    _ignored(transcript, capsys)
    assert cli.main(["--json", "--names", "keywords"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["automatic"] == 12 and data["asks"]["count"] == 24


def test_ignore_list_shows_what_was_left_out(transcript, capsys):
    assert cli.main(["ignore", "--list"]) == 0
    assert "Nothing is left out" in capsys.readouterr().err
    _ignored(transcript, capsys)
    assert cli.main(["ignore", "--list"]) == 0
    out = capsys.readouterr().out
    assert "12 prompts" in out and "handoff summary from the previous session" in out and out.lstrip().startswith("1 ")
    assert "you said so" in out


def test_ignore_adds_an_opening(transcript, capsys):
    _wrapper_sessions(transcript, n=4)
    cli.main(["--json", "--names", "keywords"])
    capsys.readouterr()
    assert cli.main(["ignore", "Handoff summary from", "the previous session"]) == 0
    assert "Left out 4 automatic prompts" in capsys.readouterr().err
    store = Store()
    assert store.count("turn") == 8 and store.count("auto_turn") == 4
    store.close()


def test_ignore_keep_brings_prompts_back(transcript, capsys):
    _ignored(transcript, capsys)
    assert cli.main(["ignore", "--mine", "1"]) == 0
    assert "12 prompts are back" in capsys.readouterr().err
    store = Store()
    assert store.count("turn") == 36 and store.count("auto_turn") == 0 and store.count("turn_facts") == 36
    store.close()
    assert cli.main(["ignore", "--mine", "7"]) == 2
    assert "No rule 7" in capsys.readouterr().err


def test_ignore_without_arguments_explains(capsys):
    assert cli.main(["ignore"]) == 2
    assert "driftogram ignore --list" in capsys.readouterr().err
    assert cli.main(["ignore", "short"]) == 2
    assert "at least 10 characters" in capsys.readouterr().err


def test_prompts_left_out_by_the_background_refresh_are_reported_on_the_next_run(transcript, capsys):
    _ignored(transcript, capsys, n=4)
    cli.main(["--names", "keywords"])
    capsys.readouterr()
    _wrapper_sessions(transcript)
    assert cli.main(["--quiet"]) == 0  # the plugin's hook: prints nothing
    assert capsys.readouterr().err == ""
    check = Store()
    assert check.count("auto_turn") == 12
    check.close()
    assert cli.main(["--names", "keywords"]) == 0
    assert "Left out 8 automatic prompts" in capsys.readouterr().err  # the ones that arrived since
    cli.main(["--names", "keywords"])
    assert "Left out" not in capsys.readouterr().err


def test_ignore_waits_its_turn_when_another_run_is_refreshing(transcript, capsys):
    _wrapper_sessions(transcript, n=4)
    cli.main(["--json", "--names", "keywords"])
    store = Store()
    with store.refresh_lock():
        assert cli.main(["ignore", "Handoff summary from the previous session"]) == 1
    assert "another run is refreshing" in capsys.readouterr().err and store.count("auto_turn") == 0
    store.close()


def test_a_kill_still_runs_what_cleans_up(tmp_path):
    """A model file's server is stopped in a finally block; a plain kill must reach it."""
    import signal
    import subprocess
    import sys
    import time as clock

    marker, started = tmp_path / "cleaned", tmp_path / "started"
    code = ("import time, pathlib\nfrom driftogram import cli\ncli.leave_cleanly_when_told_to_stop()\n"
            f"try:\n    pathlib.Path({str(started)!r}).write_text('x')\n    time.sleep(30)\nfinally:\n    pathlib.Path({str(marker)!r}).write_text('x')\n")
    child = subprocess.Popen([sys.executable, "-c", code])  # noqa: S603
    for _ in range(200):
        if started.exists():
            break
        clock.sleep(0.05)
    child.send_signal(signal.SIGTERM)
    assert child.wait(timeout=10) == 128 + signal.SIGTERM and marker.exists()
