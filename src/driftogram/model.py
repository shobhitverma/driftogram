"""Topics, sub-topics and keywords, as a tree.

Items are first gathered into a few hundred small, tight groups (the tree's leaves). The leaves
are then joined pair by pair, always the two whose union stays tightest (Ward's method on
cosine geometry), which gives a tree over the whole history. Topics are the tree's top
branches and sub-topics are the branches below them. Each is described by class-based TF-IDF,
as BERTopic does.

Joining is done on the leaves and never on the items, so the cost does not grow with the
square of the history: 256 leaves need a 256 x 256 table however many items there are. With
256 items or fewer every item is its own leaf and the tree is exact.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .config import LIMITS, Limits

UNPLACED = -1

_NOISE_TOKEN = re.compile(r"\S*[/\\_=<>{}()\[\]`$#@:;|~^*+\d]\S*")
_WORD = re.compile(r"[a-zA-Z][a-zA-Z\-]{2,}")
_STOP = frozenset("""
a about above after again against all almost alone along already also although always am among an and another any
anyhow anyone anything anyway anywhere are around as at back be became because become becomes been before behind
being below beside besides between beyond both but by can cannot could did do does doing done down during each
either else elsewhere enough even ever every everyone everything everywhere except few for former from further
had has have having he hence her here hers herself him himself his how however if in indeed into is it its itself
just keep last latter least less made many may me meanwhile might mine more moreover most mostly much must my
myself namely neither never nevertheless next no nobody none nor not nothing now nowhere of off often on once
only onto or other others otherwise our ours ourselves out over own per perhaps rather same seem seemed seeming
seems several she should since so some somehow someone something sometime sometimes somewhere still such than
that the their theirs them themselves then thence there thereafter thereby therefore these they this those though
through throughout thus to together too toward towards under until up upon us very via was we well were what
whatever when whence whenever where whereas wherever whether which while who whoever whole whom whose why will
with within without would yet you your yours yourself yourselves
please want need like make use using used let lets okay yes sure thanks thank claude get got see look think know
way thing things really actually going one two new add added work works working try tell dont don ill ive thats
bash tool run running command true false null str int
""".split())


@dataclass
class TopicInfo:
    id: int
    parent: int  # -1 for a top-level topic
    keywords: list[str]
    size: int
    centroid: np.ndarray
    radius: float
    provisional: bool = False


@dataclass
class Fit:
    labels: np.ndarray  # topic id per item, UNPLACED when it fits none
    subs: np.ndarray  # sub-topic id per item, UNPLACED when its topic has none
    xy: np.ndarray  # n x 2 map positions in [-1, 1]
    dist: np.ndarray  # cosine distance to the item's own topic centre
    topics: list[TopicInfo] = field(default_factory=list)
    method: str = "none"

    @property
    def has_topics(self) -> bool:
        return any(t.parent == -1 for t in self.topics)


# --------------------------------------------------------------------------- keywords
_PATH_PUNCT = re.compile(r"[/\\._\-]+")


def clean_for_keywords(text: str, keep_paths: bool = False) -> str:
    """Drop paths, code tokens and anything with digits or symbols before counting words.

    For actions the folder and file names are the subject, so ``keep_paths`` splits a path
    into its words instead of dropping it.
    """
    if keep_paths:
        text = _PATH_PUNCT.sub(" ", text)
    return _NOISE_TOKEN.sub(" ", text)


def terms(text: str, keep_paths: bool = False) -> list[str]:
    """The words and two-word phrases of a text, after cleaning and dropping stop words."""
    words = [w.strip("-") for w in (m.lower() for m in _WORD.findall(clean_for_keywords(text, keep_paths)))]
    words = [w for w in words if len(w) > 2 and w not in _STOP]
    return words + [f"{a} {b}" for a, b in zip(words, words[1:])]


def class_keywords(
    texts: list[str], labels: np.ndarray, weights: np.ndarray | None = None, top: int = 3, keep_paths: bool = False
) -> dict[int, list[str]]:
    """Class-based TF-IDF: the words most distinctive of each class against the others."""
    classes = sorted({int(c) for c in labels if c != UNPLACED})
    if not classes:
        return {}
    counts: dict[int, dict[str, float]] = {c: {} for c in classes}
    for i, label in enumerate(labels):
        if label == UNPLACED:
            continue
        weight = 1.0 if weights is None else float(weights[i])
        bucket = counts[int(label)]
        for term in terms(texts[i], keep_paths):
            bucket[term] = bucket.get(term, 0.0) + weight
    overall: dict[str, float] = {}
    for bucket in counts.values():
        for term, count in bucket.items():
            overall[term] = overall.get(term, 0.0) + count
    totals = {c: sum(bucket.values()) for c, bucket in counts.items()}
    average = sum(totals.values()) / len(classes)

    out: dict[int, list[str]] = {}
    for c in classes:
        total = max(totals[c], 1e-9)
        scored = []
        for term, count in counts[c].items():
            idf = np.log(1.0 + average / overall[term]) if len(classes) > 1 else 1.0
            scored.append((count / total * idf, term))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        chosen: list[str] = []
        used: set[str] = set()
        for _, term in scored[:60]:
            stems = {word[:5] for word in term.split()}
            if stems & used:
                continue  # keep the three keywords about different things
            chosen.append(term)
            used |= stems
            if len(chosen) >= top:
                break
        out[c] = chosen
    return out


# --------------------------------------------------------------------------- geometry
def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-9)


def _centroids(X: np.ndarray, labels: np.ndarray, weights: np.ndarray) -> dict[int, np.ndarray]:
    out = {}
    for c in sorted({int(c) for c in labels if c != UNPLACED}):
        mask = labels == c
        out[c] = _unit((X[mask] * weights[mask, None]).sum(axis=0))
    return out


def _scale_xy(xy: np.ndarray) -> np.ndarray:
    if len(xy) == 0:
        return xy.astype(np.float32)
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    span = np.maximum(hi - lo, 1e-9)
    return ((xy - lo) / span * 2.0 - 1.0).astype(np.float32)


def _raso():
    try:
        import raso
    except ImportError as exc:  # no prebuilt wheel for this platform
        raise RuntimeError(
            "Driftogram needs the 'raso' package, which has no build for this platform or Python "
            "version. It supports Python 3.11+ on macOS, Linux (x86-64, arm64) and Windows (x86-64)."
        ) from exc
    return raso


def _umap(X: np.ndarray, dims: int, seed: int, min_dist: float) -> np.ndarray:
    """UMAP reduction, with a plain PCA fallback for sets too small for UMAP."""
    n = len(X)
    if n <= dims + 2:
        out = np.zeros((n, dims), dtype=np.float32)
        if n > 1:
            centred = X - X.mean(axis=0)
            u, s, _ = np.linalg.svd(centred, full_matrices=False)
            k = min(dims, n - 1, X.shape[1])
            out[:, :k] = (u[:, :k] * s[:k]).astype(np.float32)
        return out
    params = dict(n_components=dims, metric="cosine", min_dist=min_dist, random_state=seed,
                  n_neighbors=max(2, min(15, n - 1)), init="random" if n < 20 else "spectral")
    return np.asarray(_raso().UMAP(**params).fit_transform(np.ascontiguousarray(X, dtype=np.float32)), dtype=np.float32)


def _jitter(index: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng((seed * 1_000_003 + index) % (2**32))
    return (rng.random(2) - 0.5) * 0.03


def _beside(X_new: np.ndarray, X_placed: np.ndarray, xy_placed: np.ndarray, seed: int, offset: int = 0) -> np.ndarray:
    """Map positions for new items: next to the three placed items each is most like."""
    xy = np.zeros((len(X_new), 2), dtype=np.float32)
    k = min(3, len(X_placed))
    # In slices, so the similarity table never holds more than a few hundred rows at once.
    step = max(1, min(512, 4_000_000 // max(len(X_placed), 1)))
    for start in range(0, len(X_new), step):
        sims = X_new[start : start + step] @ X_placed.T
        near = np.argpartition(-sims, k - 1, axis=1)[:, :k]
        for row in range(len(sims)):
            wts = np.maximum(sims[row, near[row]], 1e-6)
            i = start + row
            xy[i] = (xy_placed[near[row]] * wts[:, None]).sum(axis=0) / wts.sum() + _jitter(i + offset, seed)
    return xy


def _layout(X: np.ndarray, seed: int, limits: Limits) -> np.ndarray:
    """Positions for the optional map. The map is only a picture: topics never come from it.

    UMAP is the slow step of a fit, so the layout is learned on a sample and every other item
    is put beside the sampled items it is most like.
    """
    n = len(X)
    if n <= limits.map_sample:
        return _scale_xy(_umap(X, 2, seed, 0.15))
    sample = np.sort(np.random.default_rng(seed).choice(n, limits.map_sample, replace=False))
    xy = np.zeros((n, 2), dtype=np.float32)
    xy[sample] = _scale_xy(_umap(X[sample], 2, seed, 0.15))
    rest = np.setdiff1d(np.arange(n), sample)
    xy[rest] = _beside(X[rest], X[sample], xy[sample], seed)
    return np.clip(xy, -1.0, 1.0)


def _clamp(value: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, round(value))))


def _renumber(labels: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Number topics 0..K-1 from largest to smallest."""
    ids = [int(c) for c in set(labels.tolist()) if c != UNPLACED]
    ids.sort(key=lambda c: (-float(weights[labels == c].sum()), c))
    mapping = {old: new for new, old in enumerate(ids)}
    return np.array([mapping.get(int(c), UNPLACED) for c in labels], dtype=int)


# --------------------------------------------------------------------------- the tree
def _leaves(X: np.ndarray, w: np.ndarray, k: int, seed: int, rounds: int = 15) -> np.ndarray:
    """Gather items into at most ``k`` small tight groups and return each item's group.

    This is k-means on the unit sphere. Its cost is items x groups, so it is the step that
    keeps the tree from ever comparing every item with every other.
    """
    n = len(X)
    if n <= k:
        return np.arange(n)
    rng = np.random.default_rng(seed)
    first = int(rng.integers(n))
    centres = [X[first]]
    gap = np.maximum(1.0 - X @ X[first], 0.0).astype(np.float64)
    for _ in range(1, k):  # spread the starting centres out: far items are likelier picks
        odds = gap * w
        total = float(odds.sum())
        pick = int(rng.choice(n, p=odds / total)) if total > 0 else int(rng.integers(n))
        centres.append(X[pick])
        gap = np.minimum(gap, np.maximum(1.0 - X @ X[pick], 0.0))
    C = np.vstack(centres).astype(np.float32)
    group = np.zeros(n, dtype=int)
    for step in range(rounds):
        nearest = np.empty(n, dtype=int)
        for start in range(0, n, 8192):
            nearest[start : start + 8192] = (X[start : start + 8192] @ C.T).argmax(axis=1)
        if step and (nearest == group).all():
            break
        group = nearest
        sums = np.zeros(C.shape, dtype=np.float64)
        np.add.at(sums, group, X * w[:, None])
        norms = np.linalg.norm(sums, axis=1)
        used = norms > 1e-9
        C[used] = (sums[used] / norms[used, None]).astype(np.float32)
    return np.unique(group, return_inverse=True)[1].astype(int)


class _Tree:
    """Leaves joined pair by pair into one tree, by Ward's method.

    Everything Ward needs comes from each group's summed vectors and total weight, so the
    joins are exact for the items inside the leaves, weights included. Leaves are numbered
    0..m-1 and each join makes the next number; ``kids`` holds a joined node's two parts,
    ``weight`` its total weight, and ``height`` what the join cost (it never decreases).
    """

    def __init__(self, sums: np.ndarray, weights: np.ndarray) -> None:
        m = len(sums)
        self.m = m
        self.kids: dict[int, tuple[int, int]] = {}
        self.weight: list[float] = [float(v) for v in weights]
        self.height: list[float] = [0.0] * m
        self.root = 0
        if m < 2:
            return
        G = sums.astype(np.float64) @ sums.astype(np.float64).T  # dot products of the summed vectors
        W = weights.astype(np.float64).copy()
        alive = np.ones(m, dtype=bool)
        node = list(range(m))

        def costs(i: int) -> np.ndarray:
            # Weighted squared distance between the two means: what joining i with each other costs.
            spread = G[i, i] / W[i] ** 2 + np.diag(G) / W**2 - 2.0 * G[i] / (W[i] * W)
            out = np.maximum(W[i] * W / (W[i] + W) * spread, 0.0)
            out[~alive] = np.inf
            out[i] = np.inf
            return out

        D = np.vstack([costs(i) for i in range(m)])
        for step in range(m - 1):
            i, j = divmod(int(np.argmin(D)), m)
            if i > j:
                i, j = j, i
            self.kids[m + step] = (node[i], node[j])
            self.height.append(float(D[i, j]))
            G[i, :] += G[j, :]
            G[:, i] += G[:, j]
            W[i] += W[j]
            self.weight.append(float(W[i]))
            node[i] = m + step
            alive[j] = False
            D[j, :] = np.inf
            D[:, j] = np.inf
            D[i, :] = D[:, i] = costs(i)
        self.root = 2 * m - 2

    def leaves(self, node: int) -> list[int]:
        out, stack = [], [node]
        while stack:
            top = stack.pop()
            if top in self.kids:
                stack.extend(self.kids[top])
            else:
                out.append(top)
        return out

    def divide(self, node: int, floor: float) -> tuple[int, int] | None:
        """The two parts ``node`` divides into, each at least ``floor`` heavy, or None.

        A small odd group is often the last thing to join a branch, which makes it one side of
        the branch's top division. Such a side is stepped past: the division is looked for
        further down the heavy side, and the light pieces passed on the way belong to no part
        (see ``_adopt``). Without this, twenty stray items keep a branch of a thousand whole.
        """
        while node in self.kids:
            a, b = self.kids[node]
            if min(self.weight[a], self.weight[b]) >= floor:
                return a, b
            node = a if self.weight[a] >= self.weight[b] else b
        return None

    def can_split(self, node: int, floor: float) -> bool:
        return self.divide(node, floor) is not None

    def splits(self, node: int, limit: int, floor: float) -> list[list[int]]:
        """Every way of dividing ``node`` into 1, 2, 3 ... up to ``limit`` branches, in that order.

        The loosest branch is divided first. No part is lighter than ``floor``, so a few
        stray items never become a topic; a branch with no such division is left whole.
        """
        parts = [node]
        out = [parts[:]]
        while len(parts) < limit:
            ready = [p for p in parts if self.can_split(p, floor)]
            if not ready:
                break
            loosest = max(ready, key=lambda p: (self.height[p], -p))
            parts.remove(loosest)
            parts.extend(self.divide(loosest, floor) or ())
            out.append(sorted(parts, key=lambda p: (-self.weight[p], p)))
        return out

    def split(self, node: int, limit: int, floor: float) -> list[int]:
        """Branches under ``node``: as many as ``limit`` and ``floor`` allow."""
        return self.splits(node, limit, floor)[-1]

    def mark(self, parts: list[int]) -> np.ndarray:
        """Which of ``parts`` each leaf is under, -1 for a leaf under none of them."""
        out = np.full(self.m, -1, dtype=int)
        for k, part in enumerate(parts):
            out[self.leaves(part)] = k
        return out


def _adopt(sums: np.ndarray, weights: np.ndarray, branch: np.ndarray, within: np.ndarray | None = None) -> np.ndarray:
    """Give every leaf that is under no branch (-1) to the branch whose centre it is closest to.

    ``within`` limits this to some leaves; the others are left as they are.
    """
    loose = branch == -1 if within is None else (branch == -1) & within
    ids = np.unique(branch[branch >= 0])
    if not loose.any() or not len(ids):
        return branch
    centres = np.vstack([_unit(sums[branch == c].sum(axis=0)) for c in ids])
    means = sums[loose] / np.maximum(weights[loose], 1e-12)[:, None]
    out = branch.copy()
    out[loose] = ids[np.argmax(means @ centres.T, axis=1)]
    return out


def _separation(sums: np.ndarray, weights: np.ndarray, branch: np.ndarray) -> float:
    """Silhouette score of a division of the leaves: how much closer each leaf's items are to
    their own branch than to the next nearest one. Between 2 and ``max_topics`` branches, the
    division that scores highest is the one used."""
    ids = np.unique(branch)
    if len(ids) < 2:
        return -1.0
    own = np.searchsorted(ids, branch)
    totals = np.vstack([sums[branch == c].sum(axis=0) for c in ids])
    total_w = np.array([weights[branch == c].sum() for c in ids])
    away = 1.0 - (sums @ totals.T) / (weights[:, None] * total_w[None, :])  # mean cosine distance
    rows = np.arange(len(sums))
    rest = total_w[own] - weights  # the leaf's own branch without the leaf itself
    inner = (sums * totals[own]).sum(axis=1) - (sums * sums).sum(axis=1)
    inside = 1.0 - np.where(rest > 0, inner / (weights * np.maximum(rest, 1e-12)), 1.0)
    away[rows, own] = np.inf
    outside = away.min(axis=1)
    score = (outside - inside) / np.maximum(np.maximum(inside, outside), 1e-12)
    score[rest <= 0] = 0.0
    return float((score * weights).sum() / weights.sum())


# --------------------------------------------------------------------------- fitting
def fit(
    X: np.ndarray,
    texts: list[str],
    weights: np.ndarray | None = None,
    seed: int = 7,
    limits: Limits = LIMITS,
    keep_paths: bool = False,
) -> Fit:
    """Find topics, sub-topics, keywords and map positions for the items in ``X`` (unit vectors)."""
    n = len(X)
    w = np.ones(n) if weights is None else np.asarray(weights, dtype=float)
    xy = _layout(X, seed, limits) if n else np.zeros((0, 2), dtype=np.float32)
    labels = np.full(n, UNPLACED, dtype=int)
    subs = np.full(n, UNPLACED, dtype=int)
    dist = np.zeros(n, dtype=np.float32)
    if n < limits.min_turns_for_topics:
        return Fit(labels, subs, xy, dist, [], "none")

    X = np.asarray(X, dtype=np.float32)
    leaf = _leaves(X, w, limits.tree_leaves, seed)
    m = int(leaf.max()) + 1
    sums = np.zeros((m, X.shape[1]), dtype=np.float64)
    np.add.at(sums, leaf, X * w[:, None])
    leaf_w = np.bincount(leaf, weights=w, minlength=m)
    tree = _Tree(sums, leaf_w)

    # Topics: of every way to divide the tree into 2..max_topics branches, the best separated.
    floor = max(float(limits.min_topic_items), limits.tiny_share * float(w.sum()))
    ways = [parts for parts in tree.splits(tree.root, limits.max_topics, floor) if len(parts) > 1]
    if ways:
        scored = [(parts, _separation(sums, leaf_w, _adopt(sums, leaf_w, tree.mark(parts)))) for parts in ways]
        # Real histories rarely fall into clean groups: the score is low for every division and
        # often highest for two, one of them most of the history. So a division that leaves one
        # topic dominant is passed over when another does not, and of the divisions that separate
        # about as well as the best, the finer one is used, as far as there are colours for.
        even = [(parts, score) for parts, score in scored
                if max(tree.weight[q] for q in parts) <= limits.dominant_share * float(w.sum())] or scored
        wanted = max((k for size, k in limits.topics_at_least if n >= size), default=2)
        even = ([found for found in even if wanted <= len(found[0]) <= max(wanted, limits.max_colours)]  # as far as there are colours for
                or [found for found in even if len(found[0]) >= wanted] or even)
        parts, best = max(even, key=lambda found: (found[1], -len(found[0])))
        for finer, score in even:
            if len(parts) < len(finer) <= limits.max_colours and score >= best - limits.finer_within:
                parts = finer
    else:  # nothing divides evenly: take the tree's own top branches
        parts = tree.split(tree.root, 3, 0.0)
    # One topic holding most of the history says nothing: divide it further.
    while len(parts) < limits.max_topics:
        biggest = max(parts, key=lambda p: tree.weight[p])
        if tree.weight[biggest] <= limits.dominant_share * float(w.sum()) or not tree.can_split(biggest, floor):
            break
        parts.remove(biggest)
        parts.extend(tree.divide(biggest, floor) or ())
    top = _adopt(sums, leaf_w, tree.mark(parts))
    raw = top[leaf]
    labels = _renumber(raw, w)
    node_of = {int(labels[np.flatnonzero(raw == k)[0]]): part for k, part in enumerate(parts)}

    top_ids = sorted(node_of)
    cents = _centroids(X, labels, w)
    for c in top_ids:
        mask = labels == c
        dist[mask] = 1.0 - X[mask] @ cents[c]

    keywords = class_keywords(texts, labels, w, keep_paths=keep_paths)
    topics = [
        TopicInfo(c, -1, keywords.get(c, []), int(round(w[labels == c].sum())), cents[c],
                  float(np.quantile(dist[labels == c], 0.95)))
        for c in top_ids
    ]

    # Sub-topics: the branches under each topic, for drilling into it.
    next_id = (max(top_ids) + 1) if top_ids else 0
    for c in top_ids:
        mask = labels == c
        if mask.sum() < limits.min_split_items:
            continue
        node = node_of[c]
        kids = tree.split(node, _clamp(mask.sum() / 12, 2, 8 if mask.sum() >= limits.many_parts_from else 5),
                          max(3.0, limits.sub_share * tree.weight[node]))
        if len(kids) < 2:
            continue
        sub_labels = np.full(n, UNPLACED, dtype=int)
        under = _adopt(sums, leaf_w, tree.mark(kids), within=top == top[tree.leaves(node)[0]])
        sub_labels[mask] = under[leaf[mask]] + next_id
        sub_kw = class_keywords(texts, sub_labels, w, keep_paths=keep_paths)
        sub_cents = _centroids(X, sub_labels, w)
        for sid in sorted(sub_cents):
            smask = sub_labels == sid
            d = 1.0 - X[smask] @ sub_cents[sid]
            topics.append(TopicInfo(sid, c, sub_kw.get(sid, []), int(round(w[smask].sum())),
                                    sub_cents[sid], float(np.quantile(d, 0.95))))
        subs[mask] = sub_labels[mask]
        next_id += len(sub_cents)

    return Fit(labels, subs, xy, dist, topics, "tree")


# --------------------------------------------------------------------------- assigning
def assign(
    X_new: np.ndarray,
    topics: list[TopicInfo],
    X_placed: np.ndarray,
    xy_placed: np.ndarray,
    seed: int = 7,
    slack: float = 1.15,
    offset: int = 0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Place new items into existing topics and onto the existing map.

    Topics are never changed here. An item further from every topic than that topic's own
    members is left unplaced, which is how new kinds of work show up between fits.
    """
    n = len(X_new)
    labels = np.full(n, UNPLACED, dtype=int)
    subs = np.full(n, UNPLACED, dtype=int)
    dist = np.zeros(n, dtype=np.float32)
    xy = np.zeros((n, 2), dtype=np.float32)
    if n == 0:
        return labels, subs, xy, dist

    tops = [t for t in topics if t.parent == -1 and not t.provisional]
    if tops:
        children: dict[int, tuple[list[int], np.ndarray]] = {}
        for t in tops:
            kids = [c for c in topics if c.parent == t.id]
            if kids:
                children[t.id] = ([c.id for c in kids], np.vstack([c.centroid for c in kids]))
        sims = X_new @ np.vstack([t.centroid for t in tops]).T
        best = sims.argmax(axis=1)
        dist = (1.0 - sims.max(axis=1)).astype(np.float32)
        for i, b in enumerate(best):
            topic = tops[int(b)]
            if dist[i] <= max(topic.radius * slack, topic.radius + 0.02):
                labels[i] = topic.id
                if topic.id in children:
                    ids, cents = children[topic.id]
                    subs[i] = ids[int((cents @ X_new[i]).argmax())]

    if len(X_placed):
        xy = _beside(X_new, X_placed, xy_placed, seed, offset)
    else:
        xy = _layout(X_new, seed, LIMITS)
    return labels, subs, np.clip(xy, -1.05, 1.05).astype(np.float32), dist


def provisional_groups(X: np.ndarray, eps: float, minimum: int) -> np.ndarray:
    """Group unplaced items that sit close together. Returns -1 or a group number per item."""
    if len(X) < minimum:
        return np.full(len(X), -1, dtype=int)
    found = _raso().DBSCAN(eps=max(eps, 1e-3), min_samples=minimum, metric="cosine").fit(np.asarray(X, dtype=np.float64))
    return np.asarray(found.labels_, dtype=int)
