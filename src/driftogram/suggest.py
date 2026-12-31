"""Skills and plugins that fit the work in a person's history, found on their own computer.

Public lists of skills are downloaded when the person asks (``driftogram skills --update``, or
the button on the page). Nothing about the history is sent: each list is one fixed address,
fetched whole. The lines of those lists are then compared, here, with the prompts already
embedded in the store, and the ones close to many prompts are suggested.

Where the lists come from is a file, ``skill_sources.toml``, shipped with Driftogram, and one
of the same shape in the person's own folder that adds to it or switches an entry off.
Plugin marketplaces already on the computer are read as well, with no download at all.
"""

from __future__ import annotations

import json
import os
import re
import time
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .config import LIMITS, home
from .store import Store

DEFAULTS = Path(__file__).with_name("skill_sources.toml")
KINDS = ("marketplace", "list", "json")
MAX_BYTES = 5_000_000
MATCHING = 3  # raise when the way items are matched changes, so a kept result is worked out again
TABLE = """CREATE TABLE IF NOT EXISTS skill_catalog (
  source TEXT, name TEXT, url TEXT, about TEXT, install TEXT, vector BLOB, PRIMARY KEY (source, name))"""
# One item of a Markdown list:  - [Name](https://link) - what it does   (bold and "by [someone](…)" allowed)
_LINE = re.compile(r"^\s*[-*]\s+\**\[([^\]]+)\]\((https://[^)\s]+)\)\**(?:\s+by\s+\[[^\]]*\]\([^)]*\))?\s*[-–—:]\s*(.+)$")


# A community list also links to articles, documentation and posts. Those are reading, not
# something to install, so they are not taken as items.
_READING = re.compile(r"^https://(?:[\w-]+\.)*(?:support\.claude\.com|code\.claude\.com|claude\.com|claude\.ai|anthropic\.com|x\.com|twitter\.com|"
                      r"youtube\.com|youtu\.be|medium\.com|substack\.com|dev\.to|reddit\.com|linkedin\.com|notion\.so)(?:/|$)"
                      r"|^https://(?:docs|blog|news)\.|^https://[^/]*\.blog(?:/|$)|/(?:docs?|blog|news|articles?|posts?|tutorials?)/", re.IGNORECASE)


# Names that announce a list, a guide or an app, not something that adds a skill.
_NOT_A_SKILL = re.compile(r"\bawesome\b|\b(guide|course|tutorial|cheat ?sheet|handbook|everything you need|newsletter|podcast|book)\b|:\s", re.IGNORECASE)


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    url: str = ""  # https address of the file, or empty for one read from this computer
    path: str = ""  # a file on this computer
    home: str = ""
    install: str = ""


@dataclass(frozen=True)
class Item:
    source: str
    name: str
    url: str
    about: str
    install: str = ""


def user_path() -> Path:
    return home() / "skill-sources.toml"


def _entries(path: Path) -> list[dict[str, Any]]:
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8")).get("source") or []
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [e for e in found if isinstance(e, dict) and str(e.get("name") or "").strip()]


def _claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def sources() -> list[Source]:
    """The default sources, with the person's own added and the ones they switched off left out,
    then the plugin marketplaces already on this computer."""
    by_name: dict[str, dict[str, Any]] = {}
    for entry in _entries(DEFAULTS) + _entries(user_path()):
        name = " ".join(str(entry["name"]).split())[:80]
        by_name[name.lower()] = {**by_name.get(name.lower(), {}), **entry, "name": name}
    out = []
    for entry in by_name.values():
        url, kind = str(entry.get("url") or "").strip(), str(entry.get("kind") or "list").strip().lower()
        if entry.get("enabled") is False or kind not in KINDS or not url.startswith("https://"):
            continue  # http and file addresses are not fetched: a list comes over https or not at all
        out.append(Source(entry["name"], kind, url=url, home=str(entry.get("home") or ""), install=str(entry.get("install") or "")))
    have = {s.url for s in out}
    for found in sorted((_claude_dir() / "plugins" / "marketplaces").glob("*/.claude-plugin/marketplace.json")):
        market = found.parent.parent.name
        if not any(f"/{market}/" in url for url in have):  # the same marketplace is not read twice
            out.append(Source(f"{market} (on this computer)", "marketplace", path=str(found), install="/plugin install {name}@" + market))
    return out


def _clean(text: Any, limit: int) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))  # a Markdown link becomes its words
    text = re.sub(r"[*_`]+", "", text)
    return " ".join(text.split())[:limit]


def parse(source: Source, raw: bytes) -> list[Item]:
    """The items one source lists. Anything that cannot be read is left out, not fatal."""
    text = raw.decode("utf-8", errors="replace")
    found: list[Item] = []
    if source.kind == "list":
        for line in text.splitlines():
            hit = _LINE.match(line)
            about = _clean(re.sub(r"\*By \[.*$", "", hit.group(3)), 300) if hit else ""
            if hit and len(about) >= 20 and not _READING.search(hit.group(2)) and not _NOT_A_SKILL.search(hit.group(1)):
                found.append(Item(source.name, _clean(hit.group(1), 80), hit.group(2), about))
    else:
        try:
            data = json.loads(text)
        except ValueError:
            return []
        rows = data.get("plugins") if isinstance(data, dict) else data
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            name, about = _clean(row.get("name"), 80), _clean(row.get("description"), 300)
            link = next((str(row[k]) for k in ("url", "homepage", "repository") if isinstance(row.get(k), str) and str(row[k]).startswith("https://")), source.home)
            if name and len(about) >= 20:
                found.append(Item(source.name, name, link, about, source.install.replace("{name}", name) if source.install else ""))
    once: dict[str, Item] = {}
    for item in found:
        once.setdefault(item.name.lower(), item)
    return list(once.values())[: LIMITS.skills_per_source]


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "driftogram"})
    with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310 - https only, checked in sources()
        return reply.read(MAX_BYTES + 1)[:MAX_BYTES]


def update(store: Store, download: Any = None, now: float | None = None) -> dict[str, Any]:
    """Read every source, embed its lines here, and keep them. Returns what each source gave."""
    from . import pipeline, search

    report = []
    items: list[Item] = []
    for source in sources():
        try:
            raw = Path(source.path).read_bytes() if source.path else (download or _download)(source.url)
            got = parse(source, raw)
            report.append({"name": source.name, "items": len(got), "home": source.home, "local": bool(source.path), "error": "" if got else "nothing could be read from it"})
            items += got
        except Exception as error:  # noqa: BLE001 - one source that cannot be reached does not stop the others
            report.append({"name": source.name, "items": 0, "home": source.home, "local": bool(source.path), "error": str(error)[:160]})
    store.db.execute(TABLE)
    if items:
        vectors = pipeline.embed_texts([f"{item.name}: {item.about}"[:400] for item in items], search._model(store))
        store.db.execute("DELETE FROM skill_catalog")
        store.db.executemany("INSERT OR REPLACE INTO skill_catalog VALUES (?,?,?,?,?,?)",
                             [(i.source, i.name, i.url, i.about, i.install, np.asarray(v, dtype=np.float32).tobytes()) for i, v in zip(items, vectors)])
        store.db.execute("DELETE FROM meta WHERE key='skills_found'")
    stamp = time.time() if now is None else now
    store.db.execute("INSERT OR REPLACE INTO meta VALUES ('skills_fetched', ?)", (json.dumps({"at": stamp, "sources": report}),))
    store.db.commit()
    return {"at": stamp, "sources": report, "items": len(items)}


def _unit(matrix: np.ndarray) -> np.ndarray:
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)


def _have(store: Store) -> set[str]:
    """Names of skills and plugins this person already uses or has installed, in lower case."""
    names: set[str] = set()
    for row in store.rows("SELECT DISTINCT description, tool FROM action WHERE tool='Skill' OR kind='command'"):
        for value in (row["description"], row["tool"]):
            for part in re.split(r"[:/@\s]+", str(value or "").lower()):
                if len(part) > 2:
                    names.add(part)
    for row in store.rows("SELECT DISTINCT substr(prompt, 1, 80) AS start FROM turn WHERE prompt LIKE '/%'"):  # called by name in a prompt
        for part in re.split(r"[:/@\s]+", str(row["start"]).split(None, 1)[0].lower()):
            if len(part) > 2:
                names.add(part)
    try:
        listed = json.loads((_claude_dir() / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        plugins = listed.get("plugins", listed) if isinstance(listed, dict) else {}
        names |= {str(name).split("@")[0].lower() for name in plugins}
    except (OSError, ValueError):
        pass
    for folder in ("skills", "commands"):
        try:
            names |= {p.stem.lower() for p in (_claude_dir() / folder).iterdir()}
        except OSError:
            pass
    return names


def find(store: Store, limit: int | None = None) -> list[dict[str, Any]]:
    """The catalogue's items closest to what this person keeps asking for, best first.

    A prompt and a skill's one line are compared after taking away what all prompts, and all
    lines, have in common: what is left is what each is about. An item is suggested when it
    is close to several prompts in more than one session, and the person does not use it.
    """
    from . import search

    store.db.execute(TABLE)
    rows = store.rows("SELECT source, name, url, about, install, vector FROM skill_catalog")
    if len(rows) < LIMITS.skills_min_catalog:
        return []
    model = search._model(store)
    turns = store.rows("SELECT id, session, prompt FROM turn WHERE kind='normal' AND prompt != '' ORDER BY ts, id")
    missing = set(store.missing_embeddings([t["id"] for t in turns], model))
    turns = [t for t in turns if t["id"] not in missing]
    if len(turns) < LIMITS.skills_min_turns:
        return []
    catalog = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
    catalog = _unit(catalog - catalog.mean(axis=0))
    ids = [t["id"] for t in turns]
    centre = np.zeros(catalog.shape[1], dtype=np.float64)
    for start in range(0, len(ids), LIMITS.chunk):  # a slice at a time, so memory stays flat
        centre += store.get_embeddings(ids[start : start + LIMITS.chunk], model).sum(axis=0)
    centre /= len(ids)
    close: dict[int, list[tuple[float, int]]] = {}
    best = np.full(catalog.shape[0], -1.0, dtype=np.float32)  # each item's closest prompt, for a looser match
    best_at = np.zeros(catalog.shape[0], dtype=np.int64)
    for start in range(0, len(ids), LIMITS.chunk):
        part = _unit(store.get_embeddings(ids[start : start + LIMITS.chunk], model) - centre.astype(np.float32))
        scores = part @ catalog.T
        for i, j in zip(*np.nonzero(scores >= LIMITS.skills_close)):
            close.setdefault(int(j), []).append((float(scores[i, j]), start + int(i)))
        top, where = scores.max(axis=0), scores.argmax(axis=0)
        better = top > best
        best[better], best_at[better] = top[better], where[better] + start
    have = _have(store)
    found = []
    for j, hits in close.items():
        row = rows[j]
        parts = {p for p in re.split(r"[:/@\s]+", row["name"].lower()) if len(p) > 2}
        sessions = {turns[i]["session"] for _, i in hits}
        if len(hits) < LIMITS.skills_min_prompts or len(sessions) < LIMITS.skills_min_sessions or (parts and parts <= have) or row["name"].lower() in have:
            continue
        hits.sort(reverse=True)
        found.append({"name": row["name"], "about": row["about"], "url": row["url"], "source": row["source"], "install": row["install"],
                      "prompts": len(hits), "sessions": len(sessions), "score": round(sum(s for s, _ in hits), 3),
                      "turns": [turns[i]["id"] for _, i in hits[:200]],
                      "examples": [" ".join((turns[i]["prompt"] or "").split())[:140] for _, i in hits[:2]]})
    found.sort(key=lambda f: -f["score"])
    if len(found) < LIMITS.skills_loose_shown:  # little fits firmly: add the nearest few, and say they are looser
        named = {f["name"] for f in found}
        for j in np.argsort(-best):
            row = rows[int(j)]
            parts = {p for p in re.split(r"[:/@\s]+", row["name"].lower()) if len(p) > 2}
            if best[j] < LIMITS.skills_loose or len(found) >= LIMITS.skills_loose_shown:
                break
            if row["name"] in named or (parts and parts <= have) or row["name"].lower() in have:
                continue
            hits = sorted(close.get(int(j), [(float(best[j]), int(best_at[j]))]), reverse=True)
            found.append({"name": row["name"], "about": row["about"], "url": row["url"], "source": row["source"], "install": row["install"], "loose": True,
                          "prompts": len(hits), "sessions": len({turns[i]["session"] for _, i in hits}), "score": 0.0,
                          "turns": [turns[i]["id"] for _, i in hits], "examples": [" ".join((turns[i]["prompt"] or "").split())[:140] for _, i in hits[:2]]})
            named.add(row["name"])
    kept: list[dict[str, Any]] = []
    for item in found:  # two items close to the same prompts say the same thing: keep the stronger
        mine = set(item["turns"])
        if all(len(mine & set(k["turns"])) < 0.6 * min(len(mine), len(k["turns"])) for k in kept):
            kept.append(item)
        if len(kept) >= (limit or LIMITS.skills_shown):
            break
    return kept


def auto(store: Store) -> bool:
    """Whether the lists are read without being asked. On unless switched off: driftogram skills off"""
    return store.get("skills_auto") != "off"


def due(store: Store, now: float | None = None) -> bool:
    """Whether it is time to read the lists by themselves: never read, or read long enough ago."""
    if not auto(store):
        return False
    try:
        at = float(json.loads(store.get("skills_fetched") or "{}").get("at") or 0)
    except ValueError:
        at = 0.0
    return (time.time() if now is None else now) - at > LIMITS.skills_refresh_days * 86400.0


def state(store: Store) -> dict[str, Any]:
    """What the page and the terminal show: when the lists were read, from where, and what fits.
    The matching is kept until the history or the catalogue changes."""
    store.db.execute(TABLE)
    try:
        fetched = json.loads(store.get("skills_fetched") or "{}")
    except ValueError:
        fetched = {}
    count = store.db.execute("SELECT COUNT(*) FROM skill_catalog").fetchone()[0]
    key = f"{MATCHING}:{count}:{fetched.get('at', 0)}:{store.db.execute('SELECT COUNT(*) FROM turn').fetchone()[0]}"
    try:
        kept = json.loads(store.get("skills_found") or "{}")
    except ValueError:
        kept = {}
    if kept.get("key") != key:
        kept = {"key": key, "found": find(store) if count else []}
        store.set("skills_found", json.dumps(kept))
    return {"at": fetched.get("at", 0), "sources": fetched.get("sources", []), "items": count, "found": kept["found"],
            "listed": [{"name": s.name, "home": s.home, "local": bool(s.path)} for s in sources()], "file": str(user_path()), "auto": auto(store)}


def main_update() -> int:
    """For the page: read the sources in a process of its own, so the model is let go after."""
    store = Store()
    try:
        update(store)
        print(json.dumps(state(store)))
    finally:
        store.close()
    return 0
