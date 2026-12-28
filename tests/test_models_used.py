"""The model that answered each turn is read, stored, backfilled and put on the page."""

from driftogram import build, pipeline
from driftogram.reader import read_file
from driftogram.store import Store


def test_a_turn_keeps_the_model_that_spent_most_tokens(transcript):
    t = transcript()
    t.prompt("please refactor the video renderer module")
    t.reply("Looking.", stop="tool_use", tokens=10, model="claude-haiku-5-5")
    t.reply("Done, it is refactored.", tokens=500, model="claude-fable-5-2")
    t.prompt("now update the dns record for the domain")
    t.reply("Updated.", model="<synthetic>")
    turns = read_file(t.write())[0]
    assert [x.model for x in turns] == ["claude-fable-5-2", ""]
    assert turns[0].model_tokens == {"claude-haiku-5-5": 20, "claude-fable-5-2": 1000}


def test_models_reach_the_store_and_the_page(transcript):
    t = transcript()
    for k in range(3):
        t.prompt(f"write the unit tests for parser number {k}")
        t.reply("Written.", model="claude-opus-5-5" if k else "claude-fable-5-2")
    t.write()
    store = Store()
    pipeline.refresh(store)
    assert sorted(r["model"] for r in store.rows("SELECT model FROM turn")) == ["claude-fable-5-2", "claude-opus-5-5", "claude-opus-5-5"]
    asks = build.build(store)["asks"]
    assert asks["modelNames"][0] == "claude-opus-5-5"  # most used first
    assert [asks["modelNames"][i] for i in asks["model"]].count("claude-fable-5-2") == 1


def test_turns_stored_before_models_were_kept_are_filled_in(transcript):
    t = transcript()
    t.prompt("deploy the worker to production today")
    t.reply("Deployed.", model="claude-fable-5-2")
    t.write()
    store = Store()
    pipeline.refresh(store)
    store.db.execute("UPDATE turn SET model=NULL")
    store.set("schema_version", "5")
    store.db.commit()
    store.close()
    store = Store()  # opening an older store reads every session again
    assert store.get("schema_version") == "8" and store.count("source_file") == 0
    pipeline.refresh(store)
    assert [r["model"] for r in store.rows("SELECT model FROM turn")] == ["claude-fable-5-2"]


def test_a_subagent_keeps_its_own_model_and_history_counts_by_model(transcript):
    from driftogram import history, recap

    t = transcript()
    t.prompt("research the options for the video encoder settings")
    t.tool("Agent", {"description": "Research encoders", "prompt": "look it up", "subagent_type": "general-purpose"},
           extra={"totalTokens": 900, "resolvedModel": "claude-haiku-5-5"})
    t.tool("Read", {"file_path": "/work/demo/notes.md"})
    t.reply("Here is what I found.", tokens=400, model="claude-fable-5-2")
    t.write()
    store = Store()
    pipeline.refresh(store)
    by_tool = {r["tool"]: r["model"] for r in store.rows("SELECT tool, model FROM action")}
    assert by_tool["Agent:general-purpose"] == "claude-haiku-5-5" and by_tool["Read"] is None

    page = build.build(store)
    names = page["actions"]["modelNames"]
    assert sorted(names[i] for i in page["actions"]["model"]) == ["claude-fable-5-2", "claude-haiku-5-5"]

    rows = {r["key"]: r for r in store.rows("SELECT * FROM history_day WHERE dim='model'")}
    assert rows["claude-fable-5-2"]["turns"] == 1 and rows["claude-fable-5-2"]["actions"] == 1
    assert rows["claude-haiku-5-5"]["turns"] == 0 and rows["claude-haiku-5-5"]["actions"] == 1
    week = history.weekly(store)["weeks"][0]
    assert week["models"] == {"claude-fable-5-2": 1} and week["modelActions"]["claude-haiku-5-5"] == 1
    assert week["modelTokens"]["claude-fable-5-2"] > 0

    text = recap.markdown(page, None)
    assert "## By model" in text and "| fable-5-2 | 1 | 100% |" in text
