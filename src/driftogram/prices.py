"""What tokens cost, to turn usage into an estimate in dollars.

The prices are Anthropic's list prices per token: input, output, cache written for five
minutes, cache written for an hour, and cache read. A table ships with the package. A newer
one can be fetched with ``driftogram prices --update``, which is the only time this module
touches the network; it is kept in the home folder and used when it is the newer of the two.

A model the table does not know has no price. Its tokens are left out of the estimate and the
caller is told, so nothing is guessed.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .config import home

# LiteLLM's public price list (MIT licence), the same list other usage tools read.
SOURCE = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
BUNDLED = Path(__file__).with_name("prices.json")
STALE_DAYS = 90
_FIELDS = ("input_cost_per_token", "output_cost_per_token", "cache_creation_input_token_cost",
           "cache_creation_input_token_cost_above_1hr", "cache_read_input_token_cost")
_DATE = re.compile(r"[-@]20\d{6}$")


def saved_path() -> Path:
    return home() / "prices.json"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return table if isinstance(table, dict) and isinstance(table.get("per_token"), dict) else None


def table() -> dict[str, Any]:
    """The price table in use: the bundled one, or a saved one that is newer."""
    bundled = _read(BUNDLED) or {"source": SOURCE, "fetched": "", "per_token": {}}
    saved = _read(saved_path())
    if saved is not None and str(saved.get("fetched") or "") > str(bundled.get("fetched") or ""):
        return saved
    return bundled


def age_days(prices: dict[str, Any], now: float | None = None) -> int | None:
    try:
        then = time.mktime(time.strptime(str(prices.get("fetched")), "%Y-%m-%d"))
    except ValueError:
        return None
    return int(((time.time() if now is None else now) - then) // 86400)


def _plain(model: str) -> str:
    name = model.strip().lower().split("/")[-1]
    name = re.sub(r"\[[^\]]*\]$", "", name)  # claude-opus-5-5[1m]
    name = re.sub(r"-v\d+(:\d+)?$", "", name)  # ...-v1:0, as cloud providers write it
    name = name.split("anthropic.")[-1]  # us.anthropic.claude-...
    return _DATE.sub("", name)


def rate(model: str, prices: dict[str, Any] | None = None) -> list[float] | None:
    """Dollars per token for a model, in the order of a usage row, or None when unknown."""
    per_token = (table() if prices is None else prices)["per_token"]
    if not model:
        return None
    for name in (model, _plain(model)):
        found = per_token.get(name)
        if isinstance(found, list) and len(found) == 5:
            return found
    return None


def cost(usage: Iterable[tuple[str, list[int]]], prices: dict[str, Any] | None = None) -> tuple[float, set[str]]:
    """The estimate for some usage rows, and the models among them that have no price."""
    prices = table() if prices is None else prices
    total, unknown = 0.0, set()
    for model, row in usage:
        per = rate(model, prices)
        if per is None:
            if model and any(row):
                unknown.add(model)
            continue
        total += sum(count * price for count, price in zip(row, per))
    return total, unknown


def cut(published: dict[str, Any], today: str) -> dict[str, Any]:
    """The part of the public list this module uses: Anthropic's own chat models."""
    per_token: dict[str, list[float]] = {}
    for name, entry in published.items():
        if not isinstance(entry, dict) or entry.get("litellm_provider") != "anthropic" or entry.get("mode") != "chat":
            continue
        values = [entry.get(field) for field in _FIELDS]
        given = [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None for v in values]
        if given[0] is None or given[1] is None:
            continue
        base = given[0]
        # A list that leaves a cache price out gets Anthropic's usual multiples of the input price.
        fallback = [base, given[1], base * 1.25, base * 2.0, base * 0.1]
        per_token[name] = [fallback[i] if v is None else v for i, v in enumerate(given)]
    return {"source": SOURCE, "fetched": today, "per_token": dict(sorted(per_token.items()))}


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "driftogram"})
    with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310 - a fixed https address
        return reply.read()


def update(today: str | None = None, target: Path | None = None) -> int:
    """Fetch the public list and save the cut-down table. Returns how many models it prices."""
    fresh = cut(json.loads(_download(SOURCE)), today or time.strftime("%Y-%m-%d"))
    if not fresh["per_token"]:
        raise ValueError("the price list held no Anthropic models")
    target = saved_path() if target is None else target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(fresh, indent=1) + "\n", encoding="utf-8")
    return len(fresh["per_token"])
