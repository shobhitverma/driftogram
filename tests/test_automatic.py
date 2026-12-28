"""Prompts a program wrote are kept out of the history, and the user can take that back."""

from driftogram import automatic, pipeline
from driftogram.reader import read_file
from driftogram.store import Store

HANDOFF = "Handoff summary from the previous session. Continue from where it stopped: "
ASKS = ["render the vertical video cut", "add a dns record for mail", "write unit tests for the parser"]


def sessions(transcript, n, opening=HANDOFF, first=None, after_compaction=0):
    """``n`` sessions that each hold the opening once, and two real prompts."""
    for k in range(n):
        t = transcript(session=f"w{k:02d}")
        t.t += k * 600
        if first or k < after_compaction:
            t.turn(first or f"{ASKS[k % 3]} for part {k}")
        if k < after_compaction:
            t.add({"type": "system", "subtype": "compact_boundary"})
        t.turn(opening + f"notes on {ASKS[k % 3]}, part {k}", reply="Summary read.")
        t.turn(f"{ASKS[(k + 1) % 3]} now, step {k}")
        t.turn(f"{ASKS[(k + 2) % 3]} after that, step {k}")
        t.write()


def prompts(store):
    return [r["prompt"] for r in store.rows("SELECT prompt FROM turn ORDER BY ts, id")]


def test_normalise_ignores_case_and_spacing():
    assert automatic.normalise("  Handoff\n\n SUMMARY\tfrom ") == "handoff summary from"


def test_nothing_is_guessed_from_how_often_an_opening_comes_back(transcript):
    sessions(transcript, 12)
    sessions(transcript, 12, after_compaction=7)
    store = Store()
    assert pipeline.refresh(store, quiet=True).automatic == 0
    assert store.count("turn") == 43 and store.count("auto_rule") == 0  # the user says what is automatic


def test_an_opening_the_user_gives_is_left_out_everywhere(transcript):
    sessions(transcript, 12)
    store = Store()
    pipeline.refresh(store, quiet=True)
    automatic.add_rule(store, HANDOFF)
    summary = pipeline.refresh(store, quiet=True)
    assert summary.automatic == 12 and automatic.count(store) == 12
    assert store.count("turn") == 24 and not any(p.startswith("Handoff") for p in prompts(store))
    from driftogram import build

    page = build.build(store)["asks"]
    assert page["n"] == 24 and not any("Handoff" in text for text in page["text"])
    assert all(len(flag.get("items") or []) <= 24 for flag in page["flagList"])
    assert pipeline.refresh(store, quiet=True).automatic == 0 and store.count("turn") == 24

    t = transcript(session="later")  # one that arrives afterwards, in the middle of a session
    t.turn("fix the video subtitles timing first")
    t.turn(HANDOFF + "one more")
    t.write()
    assert pipeline.refresh(store, quiet=True).automatic == 1 and automatic.count(store) == 13


def test_stored_turns_are_found_by_built_in_openings(transcript):
    t = transcript()
    t.turn("fix the video subtitles")
    t.turn("a prompt that will be rewritten")
    turns = read_file(t.write())[0]
    turns[1].prompt = "This session is being continued from a previous conversation that ran out of context."
    store = Store()
    store.add_turns(turns)  # as 0.1.0 stored it; no file is read here
    assert automatic.sweep(store) == 1
    assert prompts(store) == ["fix the video subtitles"]
    assert store.rows("SELECT reason FROM auto_turn")[0]["reason"] == "opening"


def test_stored_turns_are_found_when_their_file_is_read_again(transcript):
    t = transcript()
    t.turn("fix the video subtitles")
    entry = t.prompt("summarise what was done on the dns records so far")
    t.reply("Summary.")
    store = Store()
    store.add_turns(read_file(t.write())[0])
    assert store.count("turn") == 2
    entry["promptSource"] = "system"
    t.write()
    assert pipeline.refresh(store, quiet=True).automatic == 1
    assert prompts(store) == ["fix the video subtitles"]
    assert store.rows("SELECT reason FROM auto_turn")[0]["reason"] == "transcript"


def test_a_user_rule_applies_and_keep_takes_it_back(transcript):
    sessions(transcript, 4)
    store = Store()
    assert pipeline.refresh(store, quiet=True).automatic == 0
    rule = automatic.add_rule(store, "  HANDOFF summary from the previous  session")
    assert automatic.sweep(store) == 4 and store.count("turn") == 8
    assert automatic.add_rule(store, "handoff summary from the previous session") == rule  # said twice, kept once
    listed = automatic.listing(store)
    assert [(r["id"], r["source"], r["prompts"]) for r in listed] == [(rule, "user", 4)]
    assert listed[0]["tokens"] == 4 * 200 and listed[0]["opening"] == "handoff summary from the previous session"

    assert automatic.keep(store, rule) == 4 and automatic.keep(store, 999) == -1
    assert store.count("turn") == 12 and automatic.count(store) == 0
    assert pipeline.refresh(store, quiet=True).automatic == 0 and store.count("turn") == 12
    assert store.count("turn_facts") == 12
    assert automatic.listing(store)[0]["source"] == "kept"


def test_moving_placed_turns_asks_for_a_refit(history):
    store = Store()
    assert "asks" in pipeline.refresh(store, quiet=True).fitted
    assert pipeline.refresh(store, quiet=True).fitted == []
    automatic.add_rule(store, "render the vertical video cut")
    summary = pipeline.refresh(store, quiet=True)
    assert summary.automatic == 3 and "asks" in summary.fitted
    assert store.get("refit_asks") in (None, "")
    assert pipeline.refresh(store, quiet=True).fitted == []


def test_listing_names_what_the_transcript_and_claude_code_marked(transcript):
    t = transcript()
    t.turn("fix the video subtitles")
    t.turn("a prompt that will be rewritten")
    turns = read_file(t.write())[0]
    turns[1].prompt = "[Request interrupted by user for tool use]"
    store = Store()
    store.add_turns(turns)
    automatic.sweep(store)
    assert [(r["id"], r["source"], r["prompts"]) for r in automatic.listing(store)] == [(None, "claude code", 1)]
