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
