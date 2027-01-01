"""Announcements and the word about a newer version: every level, dismissal, expiry, which
versions an entry is for, no network, a file that is not what it should be, and the switch."""

import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from driftogram import __version__, announce, cli, pipeline
from driftogram.server import App, serve
from driftogram.store import Store
from tests.test_server import call

NOW = time.mktime((2027, 1, 15, 12, 0, 0, 0, 0, 0)) - time.timezone  # noon on 15 January 2027, UTC
LINK = "https://github.com/shobhitverma/driftogram/releases/tag/v9.0.0"


def entry(ident, level="info", text="Something worth knowing.", **more):
    return {"id": ident, "date": "2027-01-10", "level": level, "text": text, **more}


def the_file(*entries, latest=__version__, schema=1):
    return json.dumps({"schema": schema, "latest": latest, "announcements": list(entries)}).encode()


def keep(store, *entries, latest=__version__, now=NOW):
    assert announce.save(store, the_file(*entries, latest=latest), now)


# ---------------------------------------------------------------- the file

def test_the_file_is_checked_piece_by_piece_and_a_bad_entry_does_not_lose_the_rest():
    found = announce.parse(the_file(
        entry("good", link=LINK, versions="<9", expires="2027-03-01"),
        entry("no-level", level="loud"), entry("bad id!"), {"id": "no-text", "level": "info"}, "not an entry",
        entry("bad-day", expires="next week"), entry("good"),  # the same id twice: the second is left out
        entry("fine-too", level="critical"), latest="9.0.0"))
    assert found["latest"] == "9.0.0"
    assert [e["id"] for e in found["entries"]] == ["good", "fine-too"]
    assert found["entries"][0] == {"id": "good", "date": "2027-01-10", "level": "info", "text": "Something worth knowing.",
                                   "link": LINK, "versions": "<9", "expires": "2027-03-01"}


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1, 2]", b'{"schema": 2, "announcements": []}', b'{"announcements": []}',
                                 b'{"schema": 1, "announcements": {"a": 1}}', b"\xff\xfe\x00", b'{"schema": true, "announcements": []}'])
def test_a_file_that_is_not_what_it_should_be_says_nothing_and_keeps_what_was_known(raw):
    store = Store()
    keep(store, entry("kept", level="important"))
    assert announce.parse(raw) is None
    assert announce.save(store, raw, NOW + 90000) is False
    assert [e["id"] for e in announce.current(store, NOW + 90000)["entries"]] == ["kept"]
    assert not announce.due(store, NOW + 90001)  # it was read, so it is not asked for again today


def test_a_file_far_too_large_is_not_read():
    assert announce.parse(the_file(entry("a", text="x" * 70000))) is None


def test_text_is_plain_text_and_a_link_leads_only_to_the_projects_own_pages():
    nasty = "Update now\x1b[2J\x1b[31m <script>alert(1)</script>\n\n\u202egnp.exe   please" + "!" * 400
    found = announce.parse(the_file(
        entry("a", text=nasty, link="https://evil.example/driftogram"), entry("b", link="javascript:alert(1)"),
        entry("c", link="http://github.com/shobhitverma/driftogram"), entry("d", link="https://github.com/someone-else/driftogram"),
        entry("e", link="https://github.com.evil.example/shobhitverma/driftogram"), entry("f", link="https://user@github.com/shobhitverma/driftogram"),
        entry("g", link="https://driftogram.com/docs/"), entry("h", link="https://pypi.org/project/driftogram/"), entry("i", link=LINK)))["entries"]
    text = found[0]["text"]
    assert "\x1b" not in text and "\n" not in text and "\u202e" not in text and len(text) <= 240
    assert text.startswith("Update now [2J [31m <script>alert(1)</script> gnp.exe please")  # kept as the letters they are
    assert [e["link"] for e in found] == ["", "", "", "", "", "", "https://driftogram.com/docs/", "https://pypi.org/project/driftogram/", LINK]


def test_the_page_puts_announcements_in_as_text_never_as_markup():
    script = (Path(announce.__file__).parent / "web" / "app.js").read_text(encoding="utf-8")
    drawn = script.split("function drawAnnouncements", 1)[1].split("if (LIVE) (async function announcements", 1)[0]
    assert "innerHTML" not in drawn and "insertAdjacentHTML" not in drawn
    assert 'h("span", { class: "say" }, e.text)' in drawn and 'rel: "noopener noreferrer"' in drawn
    assert "fetch(" not in drawn  # the page asks the local command only, through api()


def test_the_file_in_the_repository_is_one_this_version_reads_in_full():
    path = Path(__file__).resolve().parents[1] / "announcements.json"
    raw = path.read_bytes()
    found = announce.parse(raw)
    assert found is not None
    written = json.loads(raw)
    assert found["latest"] == written["latest"] == __version__  # set in the same commit as the version
    assert [e["id"] for e in found["entries"]] == [e["id"] for e in written["announcements"]]  # nothing was left out
    for got, was in zip(found["entries"], written["announcements"]):
        assert got["text"] == was["text"] and got["link"] == was.get("link", "") and got["expires"], "every entry needs an expiry"
        assert announce.applies(got["versions"], "0.0.1") in (True, False)


# ---------------------------------------------------------------- which versions, and until when

@pytest.mark.parametrize("versions, version, yes", [
    (None, "0.3.0", True), ("", "0.3.0", True), ("*", "0.3.0", True),
    ("<0.4.0", "0.3.1", True), ("<0.4.0", "0.4.0", False), ("<0.4", "0.3.9", True), ("<=0.4.0", "0.4", True),
    (">=0.3.0,<0.4.0", "0.3.5", True), (">=0.3.0,<0.4.0", "0.2.9", False), (">=0.3.0, <0.4.0", "0.4.1", False),
    ("==0.3.0", "0.3.0", True), ("0.3.0", "0.3.0", True), ("==0.3.0", "0.3.1", False), ("!=0.3.0", "0.3.0", False),
    (">0.9", "0.10.0", True), ("<1.0.0", "0.10.2", True), ("<0.4.0", "0.4.0rc1", False),
    ("about 0.3", "0.3.0", False), ("<0.4.0;rm", "0.3.0", False), ("<", "0.3.0", False),
])
def test_an_entry_is_only_for_the_versions_it_names(versions, version, yes):
    assert announce.applies(versions, version) is yes


def test_entries_are_shown_to_their_versions_until_they_expire():
    store = Store()
    keep(store, entry("old-bug", level="important", versions="<0.4.0", expires="2027-03-01"),
         entry("everyone", level="info"), entry("gone", level="critical", expires="2027-01-15"),
         entry("not-yet-gone", level="critical", expires="2027-01-16"), latest="0.4.0")
    ids = lambda version, now=NOW: [e["id"] for e in announce.current(store, now, version)["entries"]]  # noqa: E731
    assert ids("0.3.1") == ["not-yet-gone", "old-bug", "everyone"]  # most serious first
    assert ids("0.4.0") == ["not-yet-gone", "everyone"]  # updated: what was for the old version is gone
    assert ids("0.3.1", NOW + 86400) == ["old-bug", "everyone"]  # the day it expires, it is gone
    assert ids("0.3.1", NOW + 60 * 86400) == ["everyone"]


def test_a_newer_version_is_told_with_the_command_that_fits_the_install(monkeypatch):
    store = Store()
    keep(store, latest="9.1.0")
    monkeypatch.setattr(announce.sys, "prefix", "/Users/someone/.cache/uv/archive-v0/AbCdEf")
    monkeypatch.setattr(announce, "__file__", "/Users/someone/.cache/uv/archive-v0/AbCdEf/lib/python3.12/site-packages/driftogram/announce.py")
    state = announce.current(store, NOW)
    assert state["newer"] and state["latest"] == "9.1.0" and state["command"] == "uvx driftogram@latest"
    assert announce.lines(store, NOW) == [f"Driftogram 9.1.0 is out (this is {__version__}). Update: uvx driftogram@latest"]
    for prefix, command in (("/home/u/.local/share/uv/tools/driftogram", "uv tool upgrade driftogram"),
                            ("/home/u/.local/pipx/venvs/driftogram", "pipx upgrade driftogram"),
                            ("C:\\Users\\u\\pipx\\.cache\\abc123", "pipx run --no-cache driftogram"),
                            ("C:\\Users\\u\\AppData\\Local\\uv\\cache\\archive-v0\\xyz", "uvx driftogram@latest"),
                            ("/usr/local", "python -m pip install --upgrade driftogram")):
        monkeypatch.setattr(announce.sys, "prefix", prefix)
        assert announce.install()[1] == command
    keep(store, latest=__version__)
    assert not announce.current(store, NOW)["newer"] and announce.lines(store, NOW) == []
    keep(store, latest="0.0.1")  # older than this one: nothing to say
    assert not announce.current(store, NOW)["newer"]


def test_a_source_checkout_is_told_to_pull():
    assert announce.install() == ("source", "git pull")  # the tests run from the repository


# ---------------------------------------------------------------- the three levels

def test_info_is_one_terminal_line_said_once_and_a_banner_that_can_be_put_away():
    store = Store()
    keep(store, entry("news", text="A new guide is out.", link=LINK))
    assert announce.lines(store, NOW) == [f"News: A new guide is out. {LINK}"]
    assert announce.lines(store, NOW) == []  # once in the terminal
    assert [e["id"] for e in announce.current(store, NOW)["entries"]] == ["news"]  # still on the page
    assert announce.dismiss(store, "news") is True
    assert announce.current(store, NOW)["entries"] == []
    assert announce.session_notice(store, NOW) == "" and not announce.notice_path().exists()  # never a line in Claude Code


@pytest.mark.parametrize("level", ["important", "critical"])
def test_important_and_critical_stay_until_the_update_or_the_expiry(level):
    store = Store()
    keep(store, entry("fix", level=level, text="Costs were counted twice.", link=LINK, versions="<9.0.0", expires="2027-03-01"), latest="9.0.0")
    said = announce.lines(store, NOW)
    assert said[1] == f"{level.upper()}: Costs were counted twice." and said[2] == f"  {LINK}"
    assert "Driftogram 9.0.0 is out" in said[3] and "Update: " in said[3]
    assert announce.lines(store, NOW) == said  # every run, not once
    assert announce.dismiss(store, "fix") is False  # it cannot be put away
    assert [e["level"] for e in announce.current(store, NOW)["entries"]] == [level]
    assert announce.lines(store, NOW, serious_only=True) == said
    assert announce.lines(store, NOW, version="9.0.0") == []  # updated
    assert announce.lines(store, NOW + 60 * 86400)[0].startswith("Driftogram 9.0.0 is out")  # expired: only the version is told


def test_the_word_about_a_newer_version_can_be_put_away_until_the_next_one():
    store = Store()
    keep(store, latest="9.0.0")
    assert announce.current(store, NOW)["hidden"] is False
    assert announce.dismiss(store, "update:9.0.0") and announce.current(store, NOW)["hidden"] is True
    assert announce.dismiss(store, "update:9.9.9") is False and announce.dismiss(store, "nothing") is False
    keep(store, latest="9.1.0")
    assert announce.current(store, NOW)["hidden"] is False


# ---------------------------------------------------------------- once a day, offline, and the switch

def test_the_file_is_read_at_most_once_a_day_and_the_request_says_nothing_about_you(monkeypatch):
    store = Store()
    asked = []

    def download(where):
        asked.append(where)
        return the_file(entry("a"), latest="9.0.0")

    first = announce.Check(download)
    assert first.start(store, NOW) is True and first.collect(store, wait=5, now=NOW) is True
    assert asked == [announce.SOURCE] and announce.current(store, NOW)["latest"] == "9.0.0"
    for later in (NOW + 60, NOW + 23 * 3600):
        again = announce.Check(download)
        assert again.start(store, later) is False and again.collect(store) is False
    assert len(asked) == 1
    assert announce.Check(download).start(store, NOW + 25 * 3600) is True
    # What is sent: the fixed address and a bare name. No version, no identifier.
    sent = {}

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"{}"

    def urlopen(request, timeout):
        sent.update(url=request.full_url, headers=dict(request.header_items()), data=request.data, timeout=timeout)
        return Reply()

    monkeypatch.setattr(announce.urllib.request, "urlopen", urlopen)
    import importlib

    fresh = importlib.reload(announce)  # the module's own download, not the fixture's stand-in
    try:
        fresh._download(fresh.SOURCE)
    finally:
        importlib.reload(announce)
    assert sent["url"] == announce.SOURCE and sent["data"] is None and sent["headers"] == {"User-agent": "driftogram"}
    assert __version__ not in json.dumps(sent["headers"]) + sent["url"] and sent["timeout"] <= 5


def test_no_network_is_silence_and_it_is_tried_again_within_the_day():
    store = Store()

    def offline(where):
        raise OSError("no route to host")

    check = announce.Check(offline)
    assert check.start(store, NOW) is True and check.collect(store, wait=5, now=NOW) is False
    assert announce.current(store, NOW)["entries"] == [] and announce.lines(store, NOW) == []
    assert not announce.due(store, NOW + 600)  # not on every run
    assert announce.due(store, NOW + 2 * 3600)  # but well before a day has passed
    assert "could not be reached" in announce.read_now(store, offline, NOW)


def test_a_slow_download_never_holds_the_run_up():
    store = Store()
    gate = threading.Event()
    check = announce.Check(lambda where: (gate.wait(10), the_file(latest="9.0.0"))[1])
    began = time.time()
    assert check.start(store, NOW) and check.collect(store, wait=0.05) is False
    assert time.time() - began < 1.0 and announce.current(store, NOW)["latest"] == ""
    gate.set()
    assert check.collect(store, wait=5, now=NOW) is True and check.collect(store) is False  # kept once it has come


def test_the_switch_turns_everything_off(monkeypatch, capsys):
    store = Store()
    keep(store, entry("fix", level="critical", versions="<9"), latest="9.0.0")
    assert announce.session_notice(store, NOW) and announce.notice_path().exists()
    assert cli.main(["announcements", "off"]) == 0
    assert "no longer reads" in capsys.readouterr().err
    store = Store()
    assert announce.on(store) is False and announce.due(store, NOW + 10 * 86400) is False
    asked = []
    assert announce.Check(lambda where: asked.append(where) or b"{}").start(store, NOW + 10 * 86400) is False and asked == []
    state = announce.current(store, NOW)
    assert state["on"] is False and state["entries"] == [] and state["newer"] is False
    assert announce.lines(store, NOW) == [] and not announce.notice_path().exists()
    assert cli.main(["announcements"]) == 0 and "Announcements are off" in capsys.readouterr().err
    assert cli.main(["announcements", "on"]) == 0
    store = Store()
    assert announce.on(store) and announce.current(store, NOW)["entries"]
    monkeypatch.setenv("DRIFTOGRAM_ANNOUNCEMENTS", "off")  # the same switch, for one shell or a whole machine
    assert announce.on(store) is False and announce.current(store, NOW)["entries"] == [] and not announce.due(store, NOW + 10 * 86400)
    assert cli.main(["announcements", "sideways"]) == 2


def test_a_file_can_be_tried_from_disk_before_it_is_published(tmp_path, monkeypatch, capsys):
    trial = tmp_path / "trial.json"
    trial.write_bytes(the_file(entry("soon", level="important", text="Try me."), latest="9.0.0"))
    monkeypatch.setenv("DRIFTOGRAM_ANNOUNCEMENTS", str(trial))
    import importlib

    importlib.reload(announce)  # the module's own download, not the fixture's stand-in
    try:
        assert cli.main(["announcements", "check"]) == 0
    finally:
        importlib.reload(announce)
    err = capsys.readouterr().err
    assert "important" in err and "Try me." in err and "The latest is 9.0.0" in err and "Watch, Custom, Releases" in err


# ---------------------------------------------------------------- the run, the page and the plugin

def test_a_run_says_once_what_is_read_then_tells_what_it_found(history, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_open_page", lambda *a, **k: _session())
    monkeypatch.setattr(cli, "_wait", lambda session: 0)
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    monkeypatch.setattr(announce, "_download", lambda where: the_file(
        entry("fix", level="critical", text="Update before the next audit.", versions=f"<={__version__}"), latest="99.0.0"))
    assert cli.main(["--names", "keywords"]) == 0
    err = capsys.readouterr().err
    assert "reads one public file of announcements" in err and "driftogram announcements off" in err
    assert err.index("reads one public file") < err.index("CRITICAL: Update before the next audit.")
    assert "Driftogram 99.0.0 is out" in err and "Update: git pull" in err
    assert json.loads(announce.notice_path().read_text())["systemMessage"].startswith("Driftogram, critical: Update before the next audit.")
    assert cli.main(["--names", "keywords"]) == 0
    err = capsys.readouterr().err
    assert "reads one public file" not in err and "CRITICAL: Update before the next audit." in err  # said once; the entry every run
    assert cli.main(["find", "video"]) in (0, 1)  # other commands repeat what is serious, from what is kept
    assert "CRITICAL: Update before the next audit." in capsys.readouterr().err
    out = capsys.readouterr()
    assert cli.main(["--json", "--names", "keywords"]) == 0
    got = capsys.readouterr()
    json.loads(got.out)
    assert "CRITICAL" not in got.err and not out.out


def _session():
    from driftogram.server import Progress

    progress = Progress()
    return cli.Session(None, "http://127.0.0.1:0/?t=test", progress, App(Store, None, "keywords", "haiku", progress))


def test_the_background_refresh_reads_nothing_until_a_run_has_said_so(history, monkeypatch):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.set("ready", "1")
    store.close()
    asked = []
    monkeypatch.setattr(announce, "_download", lambda where: asked.append(where) or the_file(
        entry("fix", level="important", text="A fix is out.", versions=f"<={__version__}")))
    assert cli.main(["--quiet"]) == 0 and asked == [] and not announce.notice_path().exists()
    store = Store()
    store.set("announce_said", "1")
    store.close()
    assert cli.main(["--quiet"]) == 0 and len(asked) == 1
    assert "A fix is out." in announce.notice_path().read_text()
    assert cli.main(["--quiet"]) == 0 and len(asked) == 1  # once a day


def test_the_plugin_shows_one_line_once_for_each_serious_entry_and_never_waits(tmp_path, monkeypatch):
    hook = Path(__file__).resolve().parents[1] / "plugin" / "hooks" / "announce.sh"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "DRIFTOGRAM_HOME": str(announce.notice_path().parent)}
    run = lambda: subprocess.run(["sh", str(hook)], env=env, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)  # noqa: E731
    assert run().stdout == "" and run().returncode == 0  # nothing to say: nothing is printed
    store = Store()
    keep(store, entry("news"), entry("fix", level="important", text="A fix is out.", link=LINK, versions="<9"), latest="9.0.0")
    left = announce.session_notice(store, NOW)
    assert left.startswith("Driftogram, important: A fix is out. Update: ") and left.endswith(LINK) and "\n" not in left
    assert announce.session_notice(store, NOW) == left or announce.session_notice(store, NOW) == ""  # not written afresh for nothing new
    shown = run()
    assert json.loads(shown.stdout) == {"systemMessage": left} and shown.returncode == 0
    assert run().stdout == "" and not announce.notice_path().exists()  # shown once
    assert announce.session_notice(store, NOW) == "" and not announce.notice_path().exists()  # and not left again
    keep(store, entry("fix", level="important", versions="<9"), entry("worse", level="critical", text="Stop and update."), latest="9.0.0")
    assert announce.session_notice(store, NOW) == "Driftogram, critical: Stop and update. Update: git pull"  # only the new one
    assert announce.notice_path().exists() and announce.session_notice(store, NOW) == ""  # waiting for the next session, not written twice
    assert announce.notice_path().exists()
    keep(store, entry("worse", level="critical", text="Stop and update.", versions="<9"), latest="9.0.0")
    assert announce.session_notice(store, NOW, version="9.0.0") == "" and not announce.notice_path().exists()  # updated before it was shown
    env["DRIFTOGRAM_CHILD"] = "1"
    announce.notice_path().write_text('{"systemMessage": "x"}')
    assert run().stdout == "" and announce.notice_path().exists()  # one of Driftogram's own requests: stand aside
    hooks = json.loads((hook.parent / "hooks.json").read_text())["hooks"]["SessionStart"][0]["hooks"]
    mine = next(h for h in hooks if h["command"].endswith("announce.sh"))
    assert "async" not in mine and mine["timeout"] <= 5  # shown to the person, and never a long wait
    text = hook.read_text()
    assert "uvx" not in text and "curl" not in text and "python" not in text  # it runs nothing and asks the network nothing


@pytest.fixture
def running(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.close()
    app = App(Store, None, "keywords", "haiku")
    server, address = serve(app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, token = address.split("/?t=")
    yield base, token, app
    server.shutdown()
    server.server_close()


def test_the_page_asks_the_local_command_and_can_put_news_away(running):
    base, token, app = running
    assert call(base, "/api/announcements")[0] == 403  # like everything else, only with the page's token
    status, body = call(base, "/api/announcements", token)
    assert status == 200 and json.loads(body)["entries"] == [] and json.loads(body)["on"] is True
    app.news = announce.Check(lambda where: the_file(
        entry("news", text="<b>Plain</b> text."), entry("fix", level="critical", versions=f"=={__version__}"), latest="99.0.0"))
    store = Store()
    assert app.news.start(store)
    app.news._thread.join(5)
    store.close()
    state = json.loads(call(base, "/api/announcements", token)[1])  # collected when the page asks
    assert [(e["id"], e["level"]) for e in state["entries"]] == [("fix", "critical"), ("news", "info")]
    assert state["entries"][1]["text"] == "<b>Plain</b> text." and state["newer"] and state["command"] == "git pull"
    assert state["releases"] == "https://github.com/shobhitverma/driftogram/releases"
    status, body = call(base, "/api/announcements/dismiss", token, {"id": "news"})
    assert status == 200 and json.loads(body)["dismissed"] is True and [e["id"] for e in json.loads(body)["state"]["entries"]] == ["fix"]
    assert json.loads(call(base, "/api/announcements/dismiss", token, {"id": "fix"})[1])["dismissed"] is False
    assert [e["id"] for e in json.loads(call(base, "/api/announcements", token)[1])["entries"]] == ["fix"]
    page = call(base, "/?t=" + token)[1]
    assert 'id="announce"' in page and "raw.githubusercontent.com" not in page  # the page itself never asks the outside
    assert "connect-src 'self'" in page or "default-src 'none'" in page
