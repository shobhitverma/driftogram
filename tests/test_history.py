"""The long-term summary: daily counts that outlive the detail."""

import json
import time

from driftogram import build, cli, pipeline
from driftogram import history as summaries
from driftogram.store import Store

from .conftest import THEMES, Transcript

DAY = 86400


def old_session(root, days_ago, session, project="-work-demo", cwd="/work/demo", rounds=1):
    t = Transcript(root, project=project, session=session, cwd=cwd)
    t.t = time.time() - days_ago * DAY
    for round_ in range(rounds):
        for theme, prompts in THEMES.items():
            for text in prompts:
                t.turn(f"{text} (old {round_})", tools=[("Bash", {"command": f"make {theme}", "description": f"Build the {theme} step"})])
    t.write()
    return t


def summary(store, where="1=1"):
    return {(r["dim"], r["key"]): (r["turns"], r["actions"]) for r in store.rows(
        f"SELECT dim, key, SUM(turns) AS turns, SUM(actions) AS actions FROM history_day WHERE {where} GROUP BY dim, key")}


def test_recent_history_is_summarised_and_nothing_is_dropped(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    assert store.count("turn") == 45
    got = summary(store)
    assert got[("total", "")] == (45, 90)
    assert got[("tool", "Bash")][1] == 45 and got[("tool", "Read")][1] == 45
    topics = {k[1]: v[0] for k, v in got.items() if k[0] == "topic"}
    assert sum(topics.values()) == 45 and len(topics) >= 3 and "" not in topics
    assert sum(v[1] for k, v in got.items() if k[0] == "group") == 90
    # Nothing is older than the detail, so the page has no longer view to show.
    data = build.build(store)
    assert data["history"]["first"] >= data["history"]["detailFrom"]
    # Running again rewrites the same days and adds nothing.
    pipeline.refresh(store, quiet=True)
    assert summary(store) == got


def test_old_detail_is_dropped_and_its_counts_stay(history, isolated):
    old = old_session(isolated, 200, "old1", rounds=2)
    store = Store()
    first = pipeline.refresh(store, quiet=True)
    assert first.new_turns == 45 + 30
    assert store.count("turn") == 45  # the 200-day-old turns were summarised, then dropped
    assert store.count("embedding") == len({r["k"] for r in store.rows(
        "SELECT id AS k FROM turn UNION SELECT text_hash FROM action")})
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - 100 * DAY))
    kept = summary(store, f"day < '{cutoff}'")
    assert kept[("total", "")] == (30, 30)
    assert sum(v[0] for k, v in kept.items() if k[0] == "topic" and k[1]) == 30  # under topic names, not "no topic"
    assert summary(store)[("total", "")] == (75, 120)

    # The transcript is still on disk and changes: its old turns are not read back in.
    old.write(age_seconds=7000)
    again = pipeline.refresh(store, quiet=True)
    assert again.new_turns == 0 and store.count("turn") == 45
    assert summary(store, f"day < '{cutoff}'") == kept

    data = build.build(store)
    h = data["history"]
    assert h["first"] < h["detailFrom"] and h["keepDays"] == 90 and h["historyDays"] == 365
    assert sum(w["turns"] for w in h["weeks"]) == 75 and sum(w["actions"] for w in h["weeks"]) == 120
    assert sum(sum(w["topics"].values()) for w in h["weeks"]) == 75
    assert [w["start"] for w in h["weeks"]] == sorted(w["start"] for w in h["weeks"])
    # Each week also carries its counts per project, under the name the page shows, so the
    # page's project filter can be applied to it.
    for w in h["weeks"]:
        assert set(w["projects"]) == {"demo"}
        assert w["projects"]["demo"]["turns"] == w["turns"] and w["projects"]["demo"]["topics"] == w["topics"]
    assert build.build(store, sessions=["s1"])["history"] is None  # counts cannot be cut by session
    assert build.build(store, project="/work/nowhere")["history"] is None
    assert json.dumps(h)  # plain data


def test_growth_is_measured_against_what_is_kept(history, isolated):
    old_session(isolated, 200, "old1", rounds=3)
    store = Store()
    pipeline.refresh(store, quiet=True)
    assert store.active_model("asks")["n_items"] <= 45


def test_summaries_older_than_the_history_window_are_dropped(history, isolated):
    old_session(isolated, 200, "old1")
    old_session(isolated, 500, "old2")
    store = Store()
    pipeline.refresh(store, quiet=True)
    days = [r["day"] for r in store.rows("SELECT DISTINCT day FROM history_day ORDER BY day")]
    assert days[0] >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 366 * DAY))
    assert summary(store)[("total", "")][0] == 45 + 15
    assert store.is_forgotten("/work/demo", time.time() - 400 * DAY)


def test_keep_forever_drops_nothing(history, isolated):
    old_session(isolated, 500, "old1")
    store = Store()
    store.set("keep", "forever")
    pipeline.refresh(store, quiet=True)
    assert store.count("turn") == 60 and summary(store)[("total", "")][0] == 60
    assert history_first(store) < time.strftime("%Y-%m-%d", time.localtime(time.time() - 400 * DAY))


def history_first(store):
    return store.rows("SELECT MIN(day) AS d FROM history_day")[0]["d"]


def test_settings_and_bad_values(history, isolated, capsys):
    old_session(isolated, 200, "old1")
    assert cli.main(["--history", "soon"]) == 2
    assert "--history takes a number of days" in capsys.readouterr().err
    assert cli.main(["--history", "30", "--keep", "10", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["history"]["keepDays"] == 10 and out["history"]["historyDays"] == 30
    assert sum(w["turns"] for w in out["history"]["weeks"]) == 45  # the 200-day-old counts fell outside 30 days
    store = Store()
    assert summaries.detail_days(store) == 10 and summaries.history_days(store) == 30


def test_forgetting_removes_the_summary_too(history, isolated):
    old_session(isolated, 200, "old1")
    old_session(isolated, 150, "old2", project="-work-other", cwd="/work/other")
    store = Store()
    pipeline.refresh(store, quiet=True)
    assert summary(store, "project='/work/other'")[("total", "")][0] == 15
    weeks = build.build(store)["history"]["weeks"]
    assert sum(w["projects"].get("other", {}).get("turns", 0) for w in weeks) == 15  # known only from the summary
    assert sum(w["projects"].get("demo", {}).get("turns", 0) for w in weeks) == 60
    store.forget(project="/work/other")
    assert summary(store, "project='/work/other'") == {}
    assert summary(store)[("total", "")][0] == 60

    store.forget(before=time.time() - 100 * DAY)
    assert summary(store)[("total", "")][0] == 45
    store.forget(everything=True)
    assert store.count("history_day") == 0 and not store.is_forgotten("/work/demo", time.time() - 300 * DAY)


def test_older_store_gains_the_summary_on_its_next_run(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    store.db.execute("DROP TABLE history_day")
    store.set("schema_version", "3")
    store.close()
    store = Store()
    assert store.get("schema_version") == str(9) and store.count("history_day") == 0
    pipeline.refresh(store, quiet=True)
    assert summary(store)[("total", "")] == (45, 90)


def test_the_summary_keeps_cost_and_it_outlives_the_detail(transcript, isolated):
    from driftogram import prices
    t = transcript()
    t.prompt("write the migration for the orders table")
    t.add({"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 100000, "output_tokens": 50000, "cache_read_input_tokens": 1000000},
                                            "content": [{"type": "text", "text": "Written."}]}})
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    per = prices.rate("claude-opus-5-5")
    expected = 100000 * per[0] + 50000 * per[1] + 1000000 * per[4]
    week = summaries.weekly(store)["weeks"][-1]
    assert abs(week["cost"] - expected) < 1e-6 and abs(week["modelCost"]["claude-opus-5-5"] - expected) < 1e-6
    assert abs(sum(week["topicCost"].values()) - expected) < 1e-6
    store.db.execute("DELETE FROM turn")
    store.db.execute("DELETE FROM turn_usage")  # the detail is gone; the day's cost stays
    assert abs(summaries.weekly(store)["weeks"][-1]["cost"] - expected) < 1e-6


def test_an_older_summary_gains_the_cost_column(history):
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    store.db.execute("ALTER TABLE history_day DROP COLUMN cost")
    store.set("schema_version", "8")
    store.db.commit()
    store.close()
    store = Store()
    assert "cost" in {r["name"] for r in store.db.execute("PRAGMA table_info(history_day)")}
