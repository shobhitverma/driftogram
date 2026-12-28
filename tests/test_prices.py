import json

from driftogram import prices


def test_the_bundled_table_prices_current_models_and_names_its_source():
    table = prices.table()
    assert table["source"].startswith("https://") and len(table["fetched"]) == 10
    for name in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"):
        rate = prices.rate(name, table)
        assert rate is not None and len(rate) == 5 and rate[1] > rate[0] > rate[4] > 0  # output > input > cache read


def test_model_names_are_matched_through_dates_and_provider_prefixes():
    table = {"per_token": {"claude-opus-5-5": [4e-06, 2e-05, 5e-06, 8e-06, 2e-07]}}
    for name in ("claude-opus-5-5", "claude-opus-5-5-20261101", "anthropic/claude-opus-5-5", "us.anthropic.claude-opus-5-5-v1:0",
                 "claude-opus-5-5[1m]", "Claude-Opus-5-5"):
        assert prices.rate(name, table) == [4e-06, 2e-05, 5e-06, 8e-06, 2e-07], name
    assert prices.rate("qwen-coder", table) is None and prices.rate("", table) is None


def test_cost_prices_each_kind_of_token_and_reports_what_it_could_not_price():
    table = {"per_token": {"claude-opus-5-5": [4e-06, 2e-05, 5e-06, 8e-06, 2e-07]}}
    cost, unknown = prices.cost([("claude-opus-5-5", [1000, 500, 2000, 1000, 100000]), ("qwen-coder", [10, 10, 0, 0, 0])], table)
    assert abs(cost - (0.004 + 0.01 + 0.01 + 0.008 + 0.02)) < 1e-12 and unknown == {"qwen-coder"}


def test_a_newer_table_in_the_home_folder_wins_and_update_writes_one(isolated, monkeypatch):
    bundled = prices.table()
    newer = {"source": "https://example.test/prices", "fetched": "2099-01-01", "per_token": {"claude-x": [1e-06, 2e-06, 1e-06, 2e-06, 1e-07]}}
    prices.saved_path().parent.mkdir(parents=True, exist_ok=True)
    prices.saved_path().write_text(json.dumps(newer))
    assert prices.table()["fetched"] == "2099-01-01"
    prices.saved_path().write_text(json.dumps({**newer, "fetched": "2001-01-01"}))
    assert prices.table()["fetched"] == bundled["fetched"]  # an older saved table does not hide the bundled one

    published = {"claude-new-1": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 1e-06,
                                  "output_cost_per_token": 5e-06, "cache_creation_input_token_cost": 1.25e-06,
                                  "cache_creation_input_token_cost_above_1hr": 2e-06, "cache_read_input_token_cost": 1e-07},
                 "gpt-x": {"litellm_provider": "openai", "mode": "chat", "input_cost_per_token": 1e-06, "output_cost_per_token": 1e-06},
                 "sample_spec": {"mode": "chat"}}
    monkeypatch.setattr(prices, "_download", lambda url: json.dumps(published).encode())
    count = prices.update(today="2098-06-01")
    assert count == 1 and prices.table()["per_token"] == {"claude-new-1": [1e-06, 5e-06, 1.25e-06, 2e-06, 1e-07]}
    assert prices.table()["fetched"] == "2098-06-01"


def test_the_page_data_carries_an_estimated_cost_per_turn(transcript):
    from driftogram import build, pipeline
    from driftogram.store import Store
    t = transcript()
    t.prompt("write the migration for the orders table")
    t.add({"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 100000},
                                            "content": [{"type": "text", "text": "Written."}]}})
    t.prompt("now ask the local model to review it")
    t.add({"type": "assistant", "message": {"id": "m2", "model": "qwen-coder", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 10, "output_tokens": 10},
                                            "content": [{"type": "text", "text": "Reviewed."}]}})
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    data = build.build(store)
    per = prices.rate("claude-opus-5-5")
    assert data["asks"]["cost"] == [round(1000 * per[0] + 500 * per[1] + 100000 * per[4], 4), 0]
    assert data["meta"]["prices"]["fetched"] == prices.table()["fetched"]
    assert data["meta"]["prices"]["unpriced"] == ["qwen-coder"] and data["meta"]["prices"]["unpricedTurns"] == 1
    assert data["meta"]["sessions"][0]["cost"] == data["asks"]["cost"][0]


def test_prices_command_shows_the_table_and_updates_it(isolated, monkeypatch, capsys):
    from driftogram import cli
    assert cli.main(["prices"]) == 0
    out = capsys.readouterr().out
    assert prices.table()["fetched"] in out and "driftogram prices --update" in out
    published = {"claude-new-1": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 1e-06, "output_cost_per_token": 5e-06}}
    monkeypatch.setattr(prices, "_download", lambda url: json.dumps(published).encode())
    assert cli.main(["prices", "--update"]) == 0
    assert "1 model" in capsys.readouterr().out and prices.saved_path().exists()

    def offline(url):
        raise OSError("no network")
    monkeypatch.setattr(prices, "_download", offline)
    assert cli.main(["prices", "--update"]) == 1
    assert "could not" in capsys.readouterr().out.lower()


def test_recap_gives_the_estimate(transcript):
    from driftogram import build, pipeline, recap
    from driftogram.store import Store
    t = transcript()
    t.prompt("write the migration for the orders table")
    t.add({"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": "end_turn",
                                            "usage": {"input_tokens": 100000, "output_tokens": 50000},
                                            "content": [{"type": "text", "text": "Written."}]}})
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    text = recap.markdown(build.build(store, text="inline"))
    per = prices.rate("claude-opus-5-5")
    assert f"about ${100000 * per[0] + 50000 * per[1]:.2f} at list prices" in text
