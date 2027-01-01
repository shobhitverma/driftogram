"""Refresh the store: read new transcripts, embed, and fit or assign topics."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from . import automatic, config, history, model
from .config import LIMITS
from .embed import embed_texts, terminal_progress
from .reader import read_session, transcript_files
from .store import Store, jdump

KINDS = ("asks", "actions")
#: Raised when the way topics are found changes, so stores fitted before are fitted again once.
#: 2: a few odd items no longer keep a large topic whole; path words every action shares are dropped.
FIT_VERSION = "2"
# Raised when the reader comes to read transcripts differently (what counts as a typed prompt,
# what is taken off the front of one). Every session is then read again, and what an earlier
# version stored is brought in line with it.
READER_VERSION = "2"
EMBEDDED_ACTION_KINDS = ("tool", "subagent", "shell")


@dataclass
class Summary:
    new_turns: int = 0
    new_actions: int = 0
    turns: int = 0
    actions: int = 0
    fitted: list[str] = field(default_factory=list)
    new_topics: dict[str, list[int]] = field(default_factory=dict)  # kind -> topic ids needing names
    skipped: str = ""
    files_found: int = 0
    automatic: int = 0  # prompts set aside in this run because nobody typed them


# --------------------------------------------------------------------------- ingest
Report = Callable[[str, int, int], None]


def ingest(store: Store, deadline: float | None = None, report: Report | None = None) -> tuple[int, int, int]:
    root = config.transcripts_dir()
    new_turns = new_actions = files = 0
    paths = list(transcript_files(root))
    reread = store.get("reader_version") != READER_VERSION and store.count("turn") > 0
    if reread:
        store.db.execute("DELETE FROM source_file")
    given: set[str] = set()  # the turns the transcripts give now, and the sessions they were read from
    sessions: set[str] = set()
    finished = True
    for path in paths:
        files += 1
        if report and (files % 20 == 1 or files == len(paths)):
            report("Reading sessions", files, len(paths))
        if deadline and time.time() > deadline:
            finished = False
            break
        if not store.file_changed(path):
            continue
        turns, loose, titles, skipped = read_session(path)
        if reread:
            given.update(t.id for t in turns)
            given.update(skipped)
            sessions.add(path.stem)
            sessions.update(t.session for t in turns)
        turns = [t for t in turns if not store.is_forgotten(t.project, t.ts)]
        before = store.count("action")
        new_turns += store.add_turns(turns)
        automatic.set_aside(store, skipped, "transcript")  # stored as turns by an earlier version
        store.add_actions(a for a in loose if not store.is_forgotten(a.project, a.ts))
        new_actions += store.count("action") - before
        if turns or loose:
            store.set_titles(titles)
        store.mark_file(path)
        store.db.commit()
    if finished:
        if reread and (store.drop_unread(sessions, given) or store.rewritten):
            store.set("refit_asks", "1")  # the topics were found with the old reading
        store.set("reader_version", READER_VERSION)
        store.db.commit()
    return new_turns, new_actions, files


def _action_floor(store: Store) -> float:
    """Actions older than this are about to lose their detail (they are past what is kept in
    full), so they are neither embedded nor grouped: on a long history that is most of a first
    run's time spent on rows dropped a moment later. Their counts by day, tool and model are
    still kept; only which group they would have fallen in is not."""
    import datetime as dt

    from . import history

    keep = history.detail_days(store)
    if keep is None:
        return 0.0
    today = dt.datetime.fromtimestamp(time.time()).date()  # the same clock the keep window uses
    return dt.datetime.combine(today - dt.timedelta(days=keep), dt.time.min).timestamp()


def pending_actions(store: Store) -> int:
    """How many distinct actions still wait to be embedded: what a first run spends most of its time on."""
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    marks = ",".join("?" * len(EMBEDDED_ACTION_KINDS))
    return int(store.db.execute(
        f"SELECT COUNT(DISTINCT text_hash) FROM action WHERE kind IN ({marks}) AND ts >= ?"
        " AND text_hash NOT IN (SELECT key FROM embedding WHERE model = ?)", (*EMBEDDED_ACTION_KINDS, _action_floor(store), embed_model)).fetchone()[0])


def pending_turns(store: Store) -> int:
    """How many turns still wait to be embedded."""
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    return int(store.db.execute("SELECT COUNT(*) FROM turn WHERE kind='normal' AND id NOT IN (SELECT key FROM embedding WHERE model = ?)",
                                (embed_model,)).fetchone()[0])


def embed_missing(store: Store, quiet: bool, deadline: float | None = None, report: Report | None = None,
                  kinds: tuple[str, ...] = ("asks", "actions")) -> None:
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    jobs: list[tuple[str, dict[str, str]]] = []
    if "asks" in kinds:
        turns = {r["id"]: (r["prompt"] + "\n" + (r["reply_excerpt"] or "")).strip()
                 for r in store.rows("SELECT id, prompt, reply_excerpt FROM turn WHERE kind='normal'")}
        jobs.append(("Embedding turns", turns))
    if "actions" in kinds:
        marks = ",".join("?" * len(EMBEDDED_ACTION_KINDS))
        actions = {r["text_hash"]: _action_text(r) for r in store.rows(
            f"SELECT text_hash, tool, description, target FROM action WHERE kind IN ({marks}) AND ts >= ?",
            (*EMBEDDED_ACTION_KINDS, _action_floor(store)))}
        jobs.append(("Embedding actions", actions))
    for label, texts in jobs:
        missing = store.missing_embeddings(list(texts), embed_model)
        # Shortest first: a batch is padded to its longest text, so batches of alike lengths
        # do less work: about 1.4 times the texts a second on real action texts.
        missing.sort(key=lambda key: len(texts[key]))
        if missing and report and not _model_on_disk():
            report("Downloading the embedding model", 0, 0)  # the first batch waits for it; say so
        # Saved in batches, so an interrupted first run continues where it stopped.
        progress: Callable[[int, int], None] | None = None if quiet else terminal_progress(label)
        for start in range(0, len(missing), 256):
            if deadline and time.time() > deadline:
                return
            chunk = missing[start : start + 256]
            vectors = embed_texts([texts[k] for k in chunk], embed_model)
            store.put_embeddings(chunk, vectors, embed_model)
            if progress:
                progress(min(start + 256, len(missing)), len(missing))
            if report:
                report(label, min(start + 256, len(missing)), len(missing))


def _model_on_disk() -> bool:
    folder = config.home() / "models"
    return folder.is_dir() and any(folder.iterdir())


def _action_text(row) -> str:
    parts = [row["tool"], row["description"], (row["target"] or "")[:200]]
    return " · ".join(p for p in parts if p)


# --------------------------------------------------------------------------- items
def items_for(store: Store, kind: str) -> tuple[list[str], list[str], np.ndarray]:
    """The ids, texts and weights of what gets a dot of its own in a model of this kind.

    The texts are what topics are described from; the vectors were made earlier and are not
    affected by them.
    """
    if kind == "asks":
        rows = store.rows("SELECT id, prompt, reply_excerpt FROM turn WHERE kind='normal' ORDER BY ts, id")
        ids = [r["id"] for r in rows]
        texts = [(r["prompt"] + "\n" + (r["reply_excerpt"] or "")).strip() for r in rows]
        return ids, texts, np.ones(len(ids))
    marks = ",".join("?" * len(EMBEDDED_ACTION_KINDS))
    rows = store.rows(
        f"SELECT text_hash, tool, description, target, COUNT(*) AS n, MIN(ts) AS first FROM action"
        f" WHERE kind IN ({marks}) AND ts >= ? GROUP BY text_hash ORDER BY first, text_hash", (*EMBEDDED_ACTION_KINDS, _action_floor(store)))
    roots = path_roots(store)
    return ([r["text_hash"] for r in rows], [without_roots(_action_text(r), roots) for r in rows],
            np.array([r["n"] for r in rows], dtype=float))


def path_roots(store: Store) -> list[str]:
    """The folders that begin nearly every path: each project's own folder, and the home folder.

    Longest first, so a project inside the home folder is taken off whole.
    """
    from pathlib import Path

    roots = {str(Path.home())}
    roots |= {r["project"] for r in store.rows("SELECT DISTINCT project FROM action WHERE project IS NOT NULL")}
    return sorted((r.rstrip("/") for r in roots if len(r.rstrip("/")) > 1), key=lambda r: (-len(r), r))


def without_roots(text: str, roots: list[str]) -> str:
    """The text of an action with those folders taken off the front of its paths.

    Action groups are described by the words of their paths. "users", the user's name and the
    project folder's name begin almost every path, so as keywords they say nothing; the same
    words anywhere else in the text, or further down a path, are kept.
    """
    for root in roots:
        text = text.replace(root + "/", "").replace(root, "")
    return text


def load_topics(store: Store, model_id: int) -> list[model.TopicInfo]:
    out = []
    for r in store.rows("SELECT * FROM topic WHERE model_id=? ORDER BY topic_id", (model_id,)):
        out.append(model.TopicInfo(
            r["topic_id"], r["parent_id"], json.loads(r["keywords"] or "[]"), r["size"],
            np.frombuffer(r["centroid"], dtype=np.float32) if r["centroid"] else np.zeros(1, dtype=np.float32),
            r["radius"] or 0.0, bool(r["provisional"])))
    return out


# --------------------------------------------------------------------------- fit
def _carry_over(store: Store, old_id: int | None, ids: list[str], fit: model.Fit) -> dict[int, dict]:
    """Match each new topic to the old one it shares most items with, to keep names and colours."""
    if old_id is None:
        return {}
    old_assign = {r["item_id"]: (r["topic_id"], r["sub_id"]) for r in store.rows(
        "SELECT item_id, topic_id, sub_id FROM assignment WHERE model_id=?", (old_id,))}
    old_topics = {r["topic_id"]: dict(r) for r in store.rows(
        "SELECT topic_id, parent_id, name, name_source, colour, hidden FROM topic WHERE model_id=? AND provisional=0",
        (old_id,))}
    kept: dict[int, dict] = {}
    claimed: set[int] = set()
    for column, labels in ((0, fit.labels), (1, fit.subs)):
        candidates = []
        for new in sorted({int(c) for c in labels if c != model.UNPLACED}):
            members = [ids[i] for i in np.flatnonzero(labels == new)]
            counts: dict[int, int] = {}
            for item in members:
                old = old_assign.get(item, (model.UNPLACED, model.UNPLACED))[column]
                if old != model.UNPLACED and old in old_topics:
                    counts[old] = counts.get(old, 0) + 1
            if counts:
                best = max(counts, key=lambda k: counts[k])
                candidates.append((counts[best] / max(len(members), 1), new, best))
        for share, new, old in sorted(candidates, reverse=True):
            if share > LIMITS.carry_over_overlap and old not in claimed:
                claimed.add(old)
                kept[new] = old_topics[old]
    return kept


def _chunks(items: list, size: int):
    for start in range(0, len(items), size):
        yield start, items[start : start + size]


def fit_model(store: Store, kind: str) -> list[int]:
    """Fit topics for one kind and make the result the active model. Returns topics needing names.

    Topics are fitted on a sample of at most ``LIMITS.fit_sample`` items. Everything else is
    placed into those topics a slice at a time, so memory stays flat however long the history.
    """
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    ids, texts, weights = items_for(store, kind)
    have = set(ids) - set(store.missing_embeddings(ids, embed_model))
    keep = [i for i, k in enumerate(ids) if k in have]
    ids, texts, weights = [ids[i] for i in keep], [texts[i] for i in keep], weights[keep]
    seed = int(store.get("seed", "7") or 7)
    n = len(ids)
    if n > LIMITS.fit_sample:
        picked = np.sort(np.random.default_rng(seed).choice(n, LIMITS.fit_sample, replace=False))
    else:
        picked = np.arange(n)
    sample_ids = [ids[i] for i in picked]
    X = store.get_embeddings(sample_ids, embed_model) if sample_ids else np.zeros((0, 384), dtype=np.float32)
    fit = model.fit(X, [texts[i] for i in picked], weights[picked], seed, limits=LIMITS, keep_paths=(kind == "actions"))

    if n > len(picked):
        labels = np.full(n, model.UNPLACED, dtype=int)
        subs = np.full(n, model.UNPLACED, dtype=int)
        xy = np.zeros((n, 2), dtype=np.float32)
        dist = np.zeros(n, dtype=np.float32)
        labels[picked], subs[picked], xy[picked], dist[picked] = fit.labels, fit.subs, fit.xy, fit.dist
        rest = np.setdiff1d(np.arange(n), picked)
        for start, part in _chunks(rest.tolist(), LIMITS.chunk):
            got = model.assign(store.get_embeddings([ids[i] for i in part], embed_model), fit.topics, X, fit.xy,
                               seed, offset=start)
            labels[part], subs[part], xy[part], dist[part] = got
        for t in fit.topics:  # sizes count everything, not only the sample
            members = (labels == t.id) if t.parent == -1 else (subs == t.id)
            t.size = int(round(weights[members].sum()))
        fit = model.Fit(labels, subs, xy, dist, fit.topics, fit.method)
    del X

    previous = store.active_model(kind)
    old_id = previous["id"] if previous else None
    kept = _carry_over(store, old_id, ids, fit)

    cur = store.db.execute(
        "INSERT INTO topic_model (kind, created_at, n_items, params, seed, active, embed_model) VALUES (?,?,?,?,?,1,?)",
        (kind, time.time(), len(ids), jdump({"method": fit.method, "fit_sample": len(picked)}), seed, embed_model))
    new_id = int(cur.lastrowid or 0)
    store.db.execute("UPDATE topic_model SET active=0 WHERE kind=? AND id<>?", (kind, new_id))
    # Keep only the previous fit for --undo-refit.
    for r in store.rows("SELECT id FROM topic_model WHERE kind=? AND id NOT IN (?,?)", (kind, new_id, old_id or -1)):
        for table in ("topic", "assignment", "topic_day"):
            store.db.execute(f"DELETE FROM {table} WHERE model_id=?", (r["id"],))
        store.db.execute("DELETE FROM topic_model WHERE id=?", (r["id"],))

    # Colours go to the largest topics. A topic that had a colour keeps it; the rest take what is free.
    largest = sorted((t for t in fit.topics if t.parent == -1), key=lambda t: -t.size)[: LIMITS.max_colours]
    colours: dict[int, int] = {}
    for t in largest:
        old_colour = (kept.get(t.id) or {}).get("colour")
        if old_colour is not None and 0 <= old_colour < LIMITS.max_colours and old_colour not in colours.values():
            colours[t.id] = int(old_colour)
    free = [c for c in range(LIMITS.max_colours) if c not in colours.values()]
    for t in largest:
        if t.id not in colours and free:
            colours[t.id] = free.pop(0)
    need_names: list[int] = []
    keyword_names: dict[str, int] = {}
    for t in sorted(fit.topics, key=lambda t: (t.parent != -1, -t.size)):
        old = kept.get(t.id)
        keyword_name = " · ".join(t.keywords) or f"topic {t.id + 1}"
        if keyword_name in keyword_names:  # two topics with the same keywords: tell them apart
            keyword_names[keyword_name] += 1
            keyword_name = f"{keyword_name} ({keyword_names[keyword_name]})"
        else:
            keyword_names[keyword_name] = 1
        if old and old.get("name_source") in ("claude", "user"):
            name, source = old["name"], old["name_source"]
        else:
            name, source = keyword_name, "keywords"
            need_names.append(t.id)
        colour = colours.get(t.id, -1) if t.parent == -1 else -1
        store.db.execute(
            "INSERT INTO topic (model_id, topic_id, parent_id, name, name_source, keywords, colour, size,"
            " provisional, centroid, radius, hidden) VALUES (?,?,?,?,?,?,?,?,0,?,?,?)",
            (new_id, t.id, t.parent, name, source, jdump(t.keywords), colour, t.size,
             t.centroid.astype(np.float32).tobytes(), t.radius, int(old["hidden"]) if old else 0))
    store.db.executemany(
        "INSERT INTO assignment (model_id, item_id, topic_id, sub_id, x, y, dist, fitted) VALUES (?,?,?,?,?,?,?,1)",
        [(new_id, ids[i], int(fit.labels[i]), int(fit.subs[i]), float(fit.xy[i, 0]), float(fit.xy[i, 1]),
          float(fit.dist[i])) for i in range(len(ids))])
    store.db.commit()
    return need_names


def assign_new(store: Store, kind: str) -> int:
    """Place items that arrived since the fit. Topics do not change."""
    active = store.active_model(kind)
    if active is None:
        return 0
    embed_model = active["embed_model"]
    ids, _, _ = items_for(store, kind)
    placed = {r["item_id"] for r in store.rows("SELECT item_id FROM assignment WHERE model_id=?", (active["id"],))}
    new = [k for k in ids if k not in placed]
    missing = set(store.missing_embeddings(new, embed_model))
    new = [k for k in new if k not in missing]
    if not new:
        return 0
    # New dots are placed next to their most similar fitted dots. A bounded set of those is enough.
    reference = store.rows(
        "SELECT item_id, x, y FROM assignment WHERE model_id=? AND fitted=1 ORDER BY item_id LIMIT ?",
        (active["id"], LIMITS.fit_sample))
    reference = [r for r in reference if r["item_id"] not in set(store.missing_embeddings([r["item_id"] for r in reference], embed_model))]
    X_placed = store.get_embeddings([r["item_id"] for r in reference], embed_model) if reference else np.zeros((0, 384), dtype=np.float32)
    xy_placed = np.array([(r["x"], r["y"]) for r in reference], dtype=np.float32).reshape(-1, 2)
    topics = load_topics(store, active["id"])
    for start, part in _chunks(new, LIMITS.chunk):
        labels, subs, xy, dist = model.assign(store.get_embeddings(part, embed_model), topics, X_placed, xy_placed,
                                              int(active["seed"] or 7), offset=start)
        store.db.executemany(
            "INSERT OR REPLACE INTO assignment (model_id, item_id, topic_id, sub_id, x, y, dist, fitted) VALUES (?,?,?,?,?,?,?,0)",
            [(active["id"], part[i], int(labels[i]), int(subs[i]), float(xy[i, 0]), float(xy[i, 1]), float(dist[i]))
             for i in range(len(part))])
    store.db.commit()
    return len(new)


def update_similarity(store: Store) -> None:
    """Store how similar each turn is to the one before it in its session.

    The "going in circles" flag needs only this number, so the page never has to load vectors.
    """
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    rows = store.rows("SELECT id, session, sim_prev FROM turn WHERE kind='normal' ORDER BY session, ts, id")
    pairs: list[tuple[str, str | None]] = []
    previous: tuple[str, str] | None = None
    for r in rows:
        if r["sim_prev"] is None:
            pairs.append((r["id"], previous[1] if previous and previous[0] == r["session"] else None))
        previous = (r["session"], r["id"])
    for _, part in _chunks(pairs, LIMITS.chunk):
        wanted = sorted({k for pair in part for k in pair if k})
        missing = set(store.missing_embeddings(wanted, embed_model))
        wanted = [k for k in wanted if k not in missing]
        vectors = dict(zip(wanted, store.get_embeddings(wanted, embed_model))) if wanted else {}
        updates = []
        for turn_id, before in part:
            if turn_id not in vectors:
                continue  # not embedded yet; it is picked up on a later run
            value = float(vectors[turn_id] @ vectors[before]) if before in vectors else 0.0
            updates.append((value, turn_id))
        store.db.executemany("UPDATE turn SET sim_prev=? WHERE id=?", updates)
    store.db.commit()


def _alike_groups(V: np.ndarray, alike: float, smallest: int, exact_up_to: int = 2000) -> list[list[int]]:
    """Split linked vectors into groups whose members are all alike. Rows of V are unit vectors.

    The prompt with the most near neighbours is taken as the centre, and the others join it
    nearest first, each only if it is like everyone already in. What is left is split again.
    A very large chain (thousands of near-identical prompts a tool sent) is split by likeness
    to the centre alone, which needs no table of every pair.
    """
    out: list[list[int]] = []
    if len(V) > exact_up_to:
        left = list(range(len(V)))
        while len(left) >= smallest:
            to_centre = V[left] @ V[left[0]]
            group = [left[k] for k in np.flatnonzero(to_centre >= alike)]
            if len(group) >= smallest:
                out.append(group)
            gone = set(group)
            left = [k for k in left if k not in gone]
        return out
    S = V @ V.T
    near = S >= alike
    alive = np.ones(len(V), dtype=bool)
    degree = near.sum(axis=1)  # near neighbours still unplaced, itself included
    while int(alive.sum()) >= smallest:
        centre = int(np.argmax(np.where(alive, degree, -1)))
        group = [centre]
        for k in np.argsort(-S[centre], kind="stable"):
            k = int(k)
            if S[centre, k] < alike:
                break
            if k != centre and alive[k] and near[k, group].all():
                group.append(k)
        if len(group) >= smallest:
            out.append(sorted(group))
        alive[group] = False
        degree = degree - near[:, group].sum(axis=1)
    return out


def update_repeats(store: Store) -> int:
    """Mark asks that come back in several sessions. Returns the number of such asks.

    Two prompts are the same ask when their vectors are very close. A group counts when it has
    enough members in enough different sessions: that is something typed again and again, which
    a skill, a slash command or a line in CLAUDE.md would save. The page only needs the group
    number stored here, so it never loads vectors.
    """
    embed_model = store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL
    rows = store.rows(
        # A slash command is already a saved prompt, so running it often is not an ask to save.
        "SELECT id, session FROM turn WHERE kind='normal' AND length(prompt) >= ? AND prompt NOT LIKE '/%'"
        " ORDER BY ts DESC, id LIMIT ?",
        (LIMITS.repeat_min_chars, LIMITS.repeat_window))[::-1]
    missing = set(store.missing_embeddings([r["id"] for r in rows], embed_model))
    rows = [r for r in rows if r["id"] not in missing]
    n = len(rows)
    parent = list(range(n))

    def root(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    if n >= LIMITS.repeat_min:
        X = store.get_embeddings([r["id"] for r in rows], embed_model)
        step = 500
        for start in range(0, n, step):
            sims = X[start : start + step] @ X.T
            for a in range(sims.shape[0]):
                i = start + a
                for j in np.flatnonzero(sims[a, :i] >= LIMITS.repeat_similarity):
                    ra, rb = root(i), root(int(j))
                    if ra != rb:
                        parent[max(ra, rb)] = min(ra, rb)
    linked: dict[int, list[int]] = {}
    for i in range(n):
        linked.setdefault(root(i), []).append(i)
    updates: list[tuple[int, str]] = []
    number = 0
    for chain in linked.values():
        if len(chain) < LIMITS.repeat_min:
            continue
        # Linked prompts can form a chain: A is like B and B is like C, while A and C are
        # different asks. A group is only the prompts that are all like each other.
        for members in _alike_groups(X[chain], LIMITS.repeat_similarity, LIMITS.repeat_min):
            found = [chain[k] for k in members]
            if len({rows[i]["session"] for i in found}) >= LIMITS.repeat_sessions:
                number += 1
                updates += [(number, rows[i]["id"]) for i in sorted(found)]
    before = {r["id"]: r["repeat_id"] for r in store.rows("SELECT id, repeat_id FROM turn WHERE repeat_id IS NOT NULL")}
    if before != {turn_id: group for group, turn_id in updates}:
        store.db.execute("UPDATE turn SET repeat_id=NULL WHERE repeat_id IS NOT NULL")
        store.db.executemany("UPDATE turn SET repeat_id=? WHERE id=?", updates)
        store.db.commit()
    return number


def find_provisional(store: Store, kind: str) -> list[int]:
    """Group unplaced items that arrived since the fit into possible new topics.

    Returns the groups that have no name yet, for Claude to name like any other topic.
    """
    active = store.active_model(kind)
    if active is None:
        return []
    mid = active["id"]
    tops = [t for t in load_topics(store, mid) if t.parent == -1 and not t.provisional]
    if not tops:
        return []
    # Start again from the unplaced items each time, so groups follow the data.
    old = [r["topic_id"] for r in store.rows("SELECT topic_id FROM topic WHERE model_id=? AND provisional=1", (mid,))]
    was: dict[int, set[str]] = {}  # what each group held, so a group found again keeps its number and name
    for topic_id in old:
        was[topic_id] = {r["item_id"] for r in store.rows(
            "SELECT item_id FROM assignment WHERE model_id=? AND topic_id=?", (mid, topic_id))}
    for topic_id in old:
        store.db.execute("UPDATE assignment SET topic_id=-1 WHERE model_id=? AND topic_id=?", (mid, topic_id))
    kept_names = {r["topic_id"]: (r["name"], r["name_source"]) for r in store.rows(
        "SELECT topic_id, name, name_source FROM topic WHERE model_id=? AND provisional=1", (mid,))}
    store.db.execute("DELETE FROM topic WHERE model_id=? AND provisional=1", (mid,))

    rows = store.rows("SELECT item_id FROM assignment WHERE model_id=? AND topic_id=-1 AND fitted=0", (mid,))
    ids = [r["item_id"] for r in rows]
    if len(ids) >= LIMITS.provisional_min:
        X = store.get_embeddings(ids, active["embed_model"])
        eps = float(np.median([t.radius for t in tops]))
        groups = model.provisional_groups(X, eps, LIMITS.provisional_min)
        texts = dict(zip(*items_for(store, kind)[:2]))
        next_id = 1 + max([t.id for t in load_topics(store, mid)] + [r for r in old] + [0])
        found = sorted({int(g) for g in groups if g >= 0})
        if found:
            # A group that holds most of what an earlier group held is that group again.
            number: dict[int, int] = {}
            for g in found:
                members = {ids[i] for i in np.flatnonzero(groups == g)}
                same = max((t for t in was if t not in number.values()), key=lambda t: len(was[t] & members), default=None)
                if same is not None and 2 * len(was[same] & members) > len(was[same]):
                    number[g] = same
                else:
                    number[g] = next_id
                    next_id += 1
            labels = np.array([number[int(g)] if g >= 0 else model.UNPLACED for g in groups])
            keywords = model.class_keywords([texts.get(k, "") for k in ids], labels, keep_paths=(kind == "actions"))
            for g in found:
                topic_id = number[g]
                mask = labels == topic_id
                centroid = X[mask].mean(axis=0)
                centroid = centroid / max(float(np.linalg.norm(centroid)), 1e-9)
                kw = keywords.get(topic_id, [])
                name, source = kept_names.get(topic_id, (" · ".join(kw) or "possible new topic", "keywords"))
                store.db.execute(
                    "INSERT INTO topic (model_id, topic_id, parent_id, name, name_source, keywords, colour, size,"
                    " provisional, centroid, radius) VALUES (?,?,-1,?,?,?,-1,?,1,?,?)",
                    (mid, topic_id, name, source, jdump(kw), int(mask.sum()),
                     centroid.astype(np.float32).tobytes(), eps))
                store.db.executemany(
                    "UPDATE assignment SET topic_id=? WHERE model_id=? AND item_id=?",
                    [(topic_id, mid, ids[i]) for i in np.flatnonzero(mask)])
    store.db.commit()
    return [r["topic_id"] for r in store.rows(
        "SELECT topic_id FROM topic WHERE model_id=? AND provisional=1 AND name_source='keywords' ORDER BY topic_id", (mid,))]


def undo_refit(store: Store) -> list[str]:
    """Return to the previous topics, for every kind that has a previous fit."""
    done = []
    for kind in KINDS:
        rows = store.rows("SELECT id, active FROM topic_model WHERE kind=? ORDER BY id DESC LIMIT 2", (kind,))
        if len(rows) == 2:
            store.db.execute("UPDATE topic_model SET active=0 WHERE id=?", (rows[0]["id"],))
            store.db.execute("UPDATE topic_model SET active=1 WHERE id=?", (rows[1]["id"],))
            # Swap ids so the restored fit is the newest and a second undo flips back.
            done.append(kind)
    store.db.commit()
    return done


# --------------------------------------------------------------------------- refresh
STAGES = ("ingest", "embed", "fit")


def refresh(store: Store, quiet: bool = False, allow_fit: bool = True, force_refit: bool = False,
            budget_seconds: float | None = None, report: Report | None = None,
            stages: tuple[str, ...] = STAGES, kinds: tuple[str, ...] = ("asks", "actions")) -> Summary:
    """Bring the store up to date. With ``allow_fit`` off (the hook), topics are never refitted.

    ``stages`` lets the command run reading-and-embedding and topic fitting in separate
    short-lived processes, so their memory is never held at the same time.
    """
    summary = Summary()
    deadline = time.time() + budget_seconds if budget_seconds else None
    with store.refresh_lock() as mine:
        if not mine:
            summary.skipped = "another run is refreshing"
        else:
            if "ingest" in stages:
                already = automatic.count(store)
                summary.new_turns, summary.new_actions, summary.files_found = ingest(store, deadline, report)
                automatic.sweep(store)
                summary.automatic = automatic.count(store) - already
                if summary.automatic > 0:  # kept until a run that can speak has told the user
                    store.set("automatic_untold", str(int(store.get("automatic_untold") or 0) + summary.automatic))
            if "embed" in stages:
                embed_missing(store, quiet, deadline, report, kinds)
                update_similarity(store)
            for kind in [k for k in KINDS if k in kinds] if "fit" in stages else ():
                if deadline and time.time() > deadline:
                    break
                active = store.active_model(kind)
                n_items = len(items_for(store, kind)[0])
                grown = active is not None and n_items >= max(active["n_items"], 1) * LIMITS.refit_growth
                first = active is None or (active["n_items"] < LIMITS.min_turns_for_topics <= n_items)
                changed_model = active is not None and active["embed_model"] != (store.get("embed_model", config.EMBED_MODEL) or config.EMBED_MODEL)
                # Turns that had a place were set aside as automatic: the topics need finding again.
                emptied = kind == "asks" and active is not None and store.get("refit_asks") == "1"
                outdated = active is not None and (store.get(f"fit_version_{kind}") or "1") != FIT_VERSION
                if allow_fit and (force_refit or first or grown or changed_model or emptied or outdated):
                    if kind == "asks":
                        store.set("refit_asks", "")
                    if report:
                        report("Finding topics" if kind == "asks" else "Finding action groups", 0, 0)
                    summary.new_topics[kind] = fit_model(store, kind)
                    store.set(f"fit_version_{kind}", FIT_VERSION)  # only once the fit has finished
                    summary.fitted.append(kind)
                else:
                    if report:
                        report("Placing new turns" if kind == "asks" else "Placing new actions", 0, 0)
                    assign_new(store, kind)
                    unnamed = find_provisional(store, kind)
                    if unnamed:
                        summary.new_topics[kind] = unnamed
            if "fit" in stages:
                update_repeats(store)
                # Summarise first, with topics current, then drop the detail that has aged out.
                history.update(store)
                if history.compact(store):
                    for kind in KINDS:  # growth is measured against what is kept, not what was once fitted
                        active = store.active_model(kind)
                        if active is not None:
                            kept = len(items_for(store, kind)[0])
                            if kept < active["n_items"]:
                                store.db.execute("UPDATE topic_model SET n_items=? WHERE id=?", (kept, active["id"]))
                    store.db.commit()
                update_topic_days(store)
    summary.turns = store.count("turn")
    summary.actions = store.count("action")
    return summary


def update_topic_days(store: Store) -> None:
    """Counts per topic per local day, for the heatmap and the over-time histograms."""
    active = store.active_model("asks")
    if active is None:
        return
    mid = active["id"]
    store.db.execute("DELETE FROM topic_day WHERE model_id=?", (mid,))
    store.db.execute(
        "INSERT INTO topic_day (model_id, topic_id, day, turns, tokens)"
        " SELECT a.model_id, a.topic_id, date(t.ts, 'unixepoch', 'localtime'), COUNT(*), SUM(t.tokens)"
        " FROM assignment a JOIN turn t ON t.id = a.item_id WHERE a.model_id=? GROUP BY 1, 2, 3", (mid,))
    store.db.commit()
