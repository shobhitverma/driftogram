"""Skills that fit the work: the sources, reading a list, and the matching done here."""

from __future__ import annotations

import dataclasses
import json

import pytest

from driftogram import cli, pipeline, suggest
from driftogram.config import LIMITS
from driftogram.store import Store

LIST = b"""# Awesome things

- [video-editor](https://example.com/video-editor) - Cut, render and subtitle a video with ffmpeg, frame by frame
- **[dns-helper](https://example.com/dns-helper)** by [someone](https://example.com/someone) - Manage the dns records of a domain and check that it resolves
- [slides](https://example.com/slides) - Read, generate and adjust presentation slides and layouts
- [spreadsheets](https://example.com/sheets) - Clean a spreadsheet and build formulas and charts in it
- [short](https://example.com/short) - too short
- [Skills User Guide](https://support.claude.com/en/articles/123-using-skills) - An article that explains how to enable and use skills
- [How it works](https://code.claude.com/docs/en/how-it-works) - Documentation of the agent loop, tools and context
- [A post about skills](https://someone.blog/skills-are-great) - Why one person thinks skills changed their work
- [insecure](http://example.com/plain) - A link that is not https is not taken as an item at all
- not a list item at all
"""
MARKET = json.dumps({"plugins": [
    {"name": "poetry-writer", "description": "Write sonnets and haiku in the style of a given poet", "homepage": "https://example.com/poetry"},
    {"name": "invoice-maker", "description": "Lay out an invoice as a PDF from a list of line items"},
    {"name": "no-words"}]}).encode()


@pytest.fixture
def small(monkeypatch, isolated, tmp_path):
    """Two sources of our own, and limits a short test history can reach."""
    defaults = tmp_path / "sources.toml"
    defaults.write_text('[[source]]\nname = "A list"\nkind = "list"\nurl = "https://example.com/list.md"\nhome = "https://example.com/list"\n\n'
                        '[[source]]\nname = "A market"\nkind = "marketplace"\nurl = "https://example.com/market.json"\ninstall = "/plugin install {name}@market"\n\n'
                        '[[source]]\nname = "Plain http"\nkind = "list"\nurl = "http://example.com/list.md"\n')
    monkeypatch.setattr(suggest, "DEFAULTS", defaults)
    monkeypatch.setattr(suggest, "LIMITS", dataclasses.replace(LIMITS, skills_min_turns=6, skills_min_catalog=3, skills_min_prompts=2, skills_min_sessions=2))
    return lambda url: LIST if url.endswith(".md") else MARKET


def _history(transcript) -> Store:
    for k, session in enumerate(("s-a", "s-b", "s-c")):
        t = transcript(session=session)
        t.turn(f"render the vertical video cut number {k}")
        t.turn(f"fix the video subtitles timing in part {k}")
        t.turn(f"export video frames faster for clip {k}")
        t.turn(f"tidy the readme, pass {k}")
        t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    return store


def test_sources_come_from_the_shipped_file_and_the_persons_own(small, isolated):
    assert [(s.name, s.kind) for s in suggest.sources()] == [("A list", "list"), ("A market", "marketplace")]  # http is not fetched
    suggest.user_path().parent.mkdir(parents=True, exist_ok=True)
    suggest.user_path().write_text('[[source]]\nname = "a market"\nenabled = false\n\n[[source]]\nname = "Mine"\nkind = "json"\nurl = "https://example.com/mine.json"\n\n'
                                   '[[source]]\nname = "Odd"\nkind = "spreadsheet"\nurl = "https://example.com/x"\n')
    assert [(s.name, s.kind) for s in suggest.sources()] == [("A list", "list"), ("Mine", "json")]
    market = isolated / "claude" / "plugins" / "marketplaces" / "local-market" / ".claude-plugin"
    market.mkdir(parents=True)
    (market / "marketplace.json").write_bytes(MARKET)
    local = suggest.sources()[-1]
    assert local.name == "local-market (on this computer)" and local.path and not local.url and local.install == "/plugin install {name}@local-market"
    assert suggest.DEFAULTS.name == "sources.toml"


def test_the_file_shipped_with_driftogram_can_be_read():
    import tomllib
    from pathlib import Path

    shipped = tomllib.loads(Path(suggest.__file__).with_name("skill_sources.toml").read_text())["source"]
    assert len(shipped) >= 3 and all(s["url"].startswith("https://") and s["kind"] in suggest.KINDS and s["name"] for s in shipped)


def test_a_list_and_a_marketplace_are_read_into_items(small):
    a_list, market = suggest.sources()
    items = suggest.parse(a_list, LIST)
    assert [i.name for i in items] == ["video-editor", "dns-helper", "slides", "spreadsheets"]
    assert items[1].url == "https://example.com/dns-helper" and items[1].about.startswith("Manage the dns records")
    plugins = suggest.parse(market, MARKET)
    assert [(i.name, i.install) for i in plugins] == [("poetry-writer", "/plugin install poetry-writer@market"), ("invoice-maker", "/plugin install invoice-maker@market")]
    assert suggest.parse(market, b"not json") == [] and suggest.parse(a_list, b"") == []


def test_what_fits_is_found_here_and_what_is_already_used_is_left_out(small, transcript, isolated, capsys):
    store = _history(transcript)
    assert suggest.state(store)["items"] == 0 and suggest.state(store)["found"] == []  # nothing is read until asked
    asked = []
    report = suggest.update(store, download=lambda url: asked.append(url) or small(url), now=50.0)
    assert asked == ["https://example.com/list.md", "https://example.com/market.json"]  # each list whole, and nothing else
    assert report["items"] == 6 and [s["items"] for s in report["sources"]] == [4, 2]
    state = suggest.state(store)
    assert state["at"] == 50.0 and [f["name"] for f in state["found"]] == ["video-editor"]
    found = state["found"][0]
    assert found["prompts"] == 9 and found["sessions"] == 3 and "video" in found["examples"][0] and len(found["turns"]) == 9
    assert found["url"] == "https://example.com/video-editor" and found["source"] == "A list"
    assert json.loads(store.get("skills_found"))["found"] == state["found"]  # kept until the history or the lists change

    (isolated / "claude" / "skills" / "video-editor").mkdir(parents=True)  # the person has it already
    store.db.execute("DELETE FROM meta WHERE key='skills_found'")
    assert suggest.state(store)["found"] == []

    broken = suggest.update(store, download=lambda url: (_ for _ in ()).throw(OSError("no network")))
    assert [bool(s["error"]) for s in broken["sources"]] == [True, True] and suggest.state(store)["items"] == 6  # what was read is kept
    store.close()

    assert cli.main(["skills"]) == 0 and "already use" in capsys.readouterr().out


def test_the_command_says_what_it_would_download_before_anything_is_read(small, transcript, capsys):
    _history(transcript).close()
    assert cli.main(["skills"]) == 0
    out = capsys.readouterr().out
    assert "driftogram skills --update" in out and "A list  https://example.com/list" in out and "sends nothing about your history" in out
