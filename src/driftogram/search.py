"""Find turns by meaning, using the vectors already stored. Nothing leaves the computer."""

from __future__ import annotations

import time

import numpy as np

from . import config
from .config import LIMITS
from .store import Store

# The default model was trained to match a short query to longer passages with this in front.
_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _model(store: Store) -> str:
    return store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL


def _scan(store: Store, vector: np.ndarray, limit: int, skip: str | None = None) -> list[tuple[str, float]]:
    """The turns closest to a vector, read a slice at a time so memory stays flat."""
    model = _model(store)
    ids = [r["id"] for r in store.rows("SELECT id FROM turn WHERE kind='normal' ORDER BY ts, id") if r["id"] != skip]
    best: list[tuple[str, float]] = []
    for start in range(0, len(ids), LIMITS.chunk):
        part = ids[start : start + LIMITS.chunk]
        missing = set(store.missing_embeddings(part, model))
        part = [k for k in part if k not in missing]
        if not part:
            continue
        scores = store.get_embeddings(part, model) @ vector
        best += [(part[int(i)], float(scores[int(i)])) for i in np.argsort(-scores)[:limit]]
    best.sort(key=lambda hit: -hit[1])
    return best[:limit]


def similar(store: Store, turn_id: str, limit: int = LIMITS.search_results) -> list[tuple[str, float]]:
    """Turns most like a given one. Needs no model: both vectors are already stored."""
    model = _model(store)
    if store.missing_embeddings([turn_id], model):
        return []
    return _scan(store, store.get_embeddings([turn_id], model)[0], limit, skip=turn_id)


def by_meaning(store: Store, query: str, limit: int = LIMITS.search_results) -> list[tuple[str, float]]:
    """Turns closest in meaning to a typed query. Loads the embedding model for one sentence."""
    from . import pipeline  # so tests can stand in for the model in one place

    query = " ".join(query.split())
    if not query:
        return []
    model = _model(store)
    prefix = _QUERY_PREFIX if "bge" in model.lower() else ""
    return _scan(store, pipeline.embed_texts([prefix + query], model)[0], limit)


def resume_command(project: str, session: str) -> str:
    """What to paste into a terminal to carry on a session."""
    quoted = "'" + project.replace("'", "'\\''") + "'" if project and not project.replace("/", "").replace("-", "").replace("_", "").replace(".", "").isalnum() else project
    return (f"cd {quoted} && " if project else "") + f"claude --resume {session}"


def describe(store: Store, hits: list[tuple[str, float]]) -> list[dict]:
    """Hits with what a person needs to recognise them and pick one up again."""
    from .build import session_names

    names = {s["id"]: s["name"] for s in session_names(store)}
    out = []
    for turn_id, score in hits:
        rows = store.rows("SELECT ts, project, session, prompt FROM turn WHERE id=?", (turn_id,))
        if not rows:
            continue
        r = rows[0]
        out.append({
            "id": turn_id, "score": round(score, 3), "ts": int(r["ts"]),
            "date": time.strftime("%Y-%m-%d", time.localtime(r["ts"])),
            "prompt": " ".join((r["prompt"] or "").split())[:160], "project": r["project"] or "",
            "session": r["session"], "sessionName": names.get(r["session"], ""),
            "resume": resume_command(r["project"] or "", r["session"]),
        })
    return out
