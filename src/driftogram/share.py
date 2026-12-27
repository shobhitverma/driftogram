"""The share card: topic names and a heatmap. It never contains prompt text."""

from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

from .store import Store

_SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
_LO, _HI, _EMPTY = (204, 227, 253), (14, 61, 126), (239, 239, 239)


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


def card_rows(store: Store, days: int, hide: list[str], now: float | None = None) -> tuple[list[date], list[dict]]:
    """Topic rows for the card: name, colour and share per day. Hidden topics are left out."""
    now = time.time() if now is None else now
    model = store.active_model("asks")
    end = date.fromtimestamp(now)
    span = [end - timedelta(days=days - 1 - i) for i in range(days)]
    if model is None:
        return span, []
    hidden = {h.strip().lower() for h in hide}
    topics = [r for r in store.rows(
        "SELECT topic_id, name, colour, size FROM topic WHERE model_id=? AND parent_id=-1 AND provisional=0"
        " ORDER BY size DESC", (model["id"],)) if r["name"].lower() not in hidden]
    counts = {(r["topic_id"], r["day"]): r["turns"] for r in store.rows(
        "SELECT topic_id, day, turns FROM topic_day WHERE model_id=?", (model["id"],))}
    totals: dict[str, int] = {}
    for (_, day), n in counts.items():
        totals[day] = totals.get(day, 0) + n
    rows = []
    for t in topics[:10]:
        shares = [counts.get((t["topic_id"], d.isoformat()), 0) / totals[d.isoformat()] if totals.get(d.isoformat()) else 0.0
                  for d in span]
        rows.append({"name": t["name"], "colour": t["colour"], "size": t["size"], "shares": shares})
    return span, rows


def write_card(store: Store, out: Path, days: int = 30, hide: list[str] | None = None) -> int:
    """Write the card as a PNG. Returns the number of topics drawn."""
    from PIL import Image, ImageDraw

    span, rows = card_rows(store, days, hide or [])
    cell, gap, left, top = 22, 3, 330, 120
    width = left + len(span) * (cell + gap) + 40
    height = top + max(len(rows), 1) * (cell + gap) + 70
    img = Image.new("RGB", (width, height), "#ffffff")
    d = ImageDraw.Draw(img)
    d.text((40, 34), "What I use Claude Code for", fill="#191919", font=_font(30))
    total = sum(r["size"] for r in rows)
    d.text((40, 78), f"{total:,} turns · last {days} days · share of each day by topic", fill="#666666", font=_font(15))
    if not rows:
        d.text((40, top), "Not enough history for topics yet.", fill="#666666", font=_font(16))
    for i, row in enumerate(rows):
        y = top + i * (cell + gap)
        colour = _SLOTS[row["colour"]] if 0 <= (row["colour"] or -1) < len(_SLOTS) else "#9a9a95"
        d.rounded_rectangle((40, y + 4, 54, y + 18), 3, fill=colour)
        d.text((64, y + 2), row["name"][:34], fill="#191919", font=_font(15))
        for j, share in enumerate(row["shares"]):
            x = left + j * (cell + gap)
            f = min(1.0, share * 1.15)
            fill = _EMPTY if share <= 0 else tuple(round(a + (b - a) * f) for a, b in zip(_LO, _HI))
            d.rounded_rectangle((x, y, x + cell, y + cell), 4, fill=fill)
    base = top + max(len(rows), 1) * (cell + gap) + 8
    if span:
        d.text((left, base), span[0].strftime("%b %-d"), fill="#666666", font=_font(12))
        label = span[-1].strftime("%b %-d")
        d.text((width - 40 - d.textlength(label, font=_font(12)), base), label, fill="#666666", font=_font(12))
    d.text((40, height - 32), "driftogram.com", fill="#666666", font=_font(13))
    img.save(out, "PNG")
    return len(rows)
