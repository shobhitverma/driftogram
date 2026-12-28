import numpy as np

from driftogram import model
from driftogram.config import Limits

from .conftest import THEMES, fake_vector


def corpus(rounds=6):
    texts = [f"{t} (variant {r})" for r in range(rounds) for prompts in THEMES.values() for t in prompts]
    truth = np.array([k for _ in range(rounds) for k, prompts in enumerate(THEMES.values()) for _ in prompts])
    return texts, np.vstack([fake_vector(t) for t in texts]), truth


def purity(labels, truth):
    hits = 0
    for c in set(labels.tolist()):
        if c != model.UNPLACED:
            hits += np.bincount(truth[labels == c]).max()
    return hits / len(truth)


def test_finds_the_themes_and_describes_them():
    texts, X, truth = corpus()
    fit = model.fit(X, texts, seed=7)
    assert fit.has_topics and fit.method == "tree"
    assert purity(fit.labels, truth) > 0.95
    assert fit.xy.shape == (len(texts), 2) and np.abs(fit.xy).max() <= 1.0001
    words = {w for t in fit.topics if t.parent == -1 for kw in t.keywords for w in kw.split()}
    assert {"video", "dns", "tests"} & words or {"video", "domain", "test"} & words
    sizes = [t.size for t in fit.topics if t.parent == -1]
    assert sizes == sorted(sizes, reverse=True) and sum(sizes) == len(texts)  # numbered largest first


def test_same_seed_same_result():
    texts, X, _ = corpus(4)
    a, b = model.fit(X, texts, seed=3), model.fit(X, texts, seed=3)
    assert (a.labels == b.labels).all() and np.allclose(a.xy, b.xy)


def test_too_little_history_gives_a_layout_but_no_topics():
    texts, X, _ = corpus(1)
    fit = model.fit(X[:12], texts[:12])
    assert not fit.has_topics and (fit.labels == model.UNPLACED).all() and fit.xy.shape == (12, 2)
    for n in (0, 1, 2, 3):
        assert model.fit(X[:n], texts[:n]).xy.shape == (n, 2)


def test_sub_topics_belong_to_their_parent():
    texts, X, _ = corpus(8)
    fit = model.fit(X, texts)
    subs = [t for t in fit.topics if t.parent != -1]
    assert subs
    for s in subs:
        members = fit.subs == s.id
        assert members.sum() == s.size and (fit.labels[members] == s.parent).all()


def test_one_dominant_topic_is_split():
    texts = [f"video render job number {i} for the clip" for i in range(60)] + ["dns record", "write a test"] * 3
    X = np.vstack([fake_vector(t) for t in texts])
    fit = model.fit(X, texts)
    tops = [t for t in fit.topics if t.parent == -1]
    assert max(t.size for t in tops) / len(texts) <= 0.5 or len(tops) >= 3


def test_assign_places_known_work_and_leaves_new_work_unplaced():
    texts, X, truth = corpus()
    fit = model.fit(X, texts)
    known = np.vstack([fake_vector("render another video clip"), fake_vector("dns for the domain again")])
    novel = np.zeros((1, 384), dtype=np.float32)
    novel[0, 300:340] = 1.0
    novel /= np.linalg.norm(novel)
    labels, _subs, xy, _dist = model.assign(np.vstack([known, novel]), fit.topics, X, fit.xy)
    video_topic = np.bincount(fit.labels[truth == 0]).argmax()
    dns_topic = np.bincount(fit.labels[truth == 1]).argmax()
    assert labels[0] == video_topic and labels[1] == dns_topic
    assert labels[2] == model.UNPLACED
    assert np.abs(xy).max() <= 1.05 + 1e-6
    again = model.assign(np.vstack([known, novel]), fit.topics, X, fit.xy)
    assert np.allclose(xy, again[2])  # positions do not jump between runs


def test_provisional_groups_need_enough_close_items():
    rng = np.random.default_rng(1)
    centre = np.zeros(384)
    centre[:40] = 1
    close = np.vstack([centre + rng.normal(0, 0.02, 384) for _ in range(10)])
    close /= np.linalg.norm(close, axis=1, keepdims=True)
    far = rng.normal(0, 1, (5, 384))
    far /= np.linalg.norm(far, axis=1, keepdims=True)
    groups = model.provisional_groups(np.vstack([close, far]), eps=0.2, minimum=8)
    assert (groups[:10] == 0).all() and (groups[10:] == -1).all()
    assert (model.provisional_groups(close[:5], eps=0.2, minimum=8) == -1).all()


def test_keywords_ignore_paths_code_and_stop_words():
    texts = ["please fix /usr/local/bin/render.py and the video_render() call in the video encoder"] * 5 + \
            ["update the dns record for the domain using cloudflare"] * 5
    labels = np.array([0] * 5 + [1] * 5)
    kw = model.class_keywords(texts, labels)
    flat = " ".join(kw[0] + kw[1])
    assert "video" in " ".join(kw[0]) and "dns" in flat or "domain" in flat
    for junk in ("usr", "render.py", "please", "the", "video_render"):
        assert junk not in flat.split()
    assert len(kw[0]) <= 3
    assert model.class_keywords(["", ""], np.array([0, 0])) == {0: []}


def test_every_item_gets_a_topic_and_none_is_tiny():
    texts, X, truth = corpus(24)  # 360 items: more than the tree has leaves
    fit = model.fit(X, texts)
    assert fit.method == "tree" and (fit.labels != model.UNPLACED).all()
    assert purity(fit.labels, truth) > 0.9
    tops = [t for t in fit.topics if t.parent == -1]
    assert 2 <= len(tops) <= 12 and min(t.size for t in tops) >= 8


def test_many_fine_clusters_are_grouped_and_kept_as_sub_topics():
    rng = np.random.default_rng(0)
    texts, rows = [], []
    for family in range(4):  # four families of five tight clusters each
        base = np.zeros(384)
        base[family * 60 : family * 60 + 60] = 1.0
        for member in range(5):
            centre = base.copy()
            centre[300 + family * 5 + member] = 1.4
            for _ in range(20):
                rows.append(centre + rng.normal(0, 0.02, 384))
                texts.append(f"family{'abcd'[family]} member{'vwxyz'[member]} item")
    X = np.vstack(rows)
    X = (X / np.linalg.norm(X, axis=1, keepdims=True)).astype(np.float32)
    fit = model.fit(X, texts, limits=Limits(max_topics=4))
    tops = [t for t in fit.topics if t.parent == -1]
    subs = [t for t in fit.topics if t.parent != -1]
    assert len(tops) <= 4 and len(subs) >= len(tops)
    for t in tops:  # every item of a family ends up under one parent
        assert len({texts[i].split()[0] for i in np.flatnonzero(fit.labels == t.id)}) == 1
    assert sum(t.size for t in tops) == (fit.labels != model.UNPLACED).sum()


def test_action_keywords_keep_path_words():
    texts = ["Write · /work/deploy/src/config.ts"] * 4 + ["Write · /work/video/src/render.ts"] * 4
    kw = model.class_keywords(texts, np.array([0] * 4 + [1] * 4), keep_paths=True)
    assert "deploy" in " ".join(kw[0]) and "video" in " ".join(kw[1])
    assert model.class_keywords(texts, np.array([0] * 4 + [1] * 4))[0] in ([], ["write"])


def test_a_long_history_is_gathered_into_leaves_first():
    texts, X, truth = corpus(40)  # 600 items into 40 leaves: the tree never sees the items
    fit = model.fit(X, texts, limits=Limits(tree_leaves=40))
    assert (fit.labels != model.UNPLACED).all() and purity(fit.labels, truth) > 0.9
    leaf = model._leaves(X, np.ones(len(X)), 40, 7)
    assert leaf.shape == (600,) and leaf.max() < 40 and len(set(leaf.tolist())) == leaf.max() + 1


def test_the_tree_joins_the_closest_groups_first_and_respects_weight():
    rng = np.random.default_rng(1)
    centres = np.eye(4, 16)[[0, 0, 1, 2]] + np.array([[0, 0, 0, .0]] * 4 @ np.zeros((4, 16)))
    centres[1, 3] = 0.3  # the second group sits next to the first
    X = np.vstack([c + rng.normal(0, 0.01, (10, 16)) for c in centres])
    X = (X / np.linalg.norm(X, axis=1, keepdims=True)).astype(np.float32)
    group = np.repeat(np.arange(4), 10)
    sums = np.vstack([X[group == g].sum(axis=0) for g in range(4)])
    tree = model._Tree(sums, np.full(4, 10.0))
    assert set(tree.kids[4]) == {0, 1}  # the two neighbours are joined first
    assert tree.height[4:] == sorted(tree.height[4:]) and tree.weight[tree.root] == 40.0
    assert sorted(tree.leaves(tree.root)) == [0, 1, 2, 3]
    assert len(tree.split(tree.root, 3, 0.0)) == 3
    assert tree.split(tree.root, 12, 15.0) != tree.split(tree.root, 12, 0.0)  # a floor keeps small parts whole
    one = model._Tree(sums[:1], np.array([10.0]))
    assert one.split(one.root, 5, 0.0) == [0]


def test_stray_items_do_not_become_a_topic():
    texts, X, _ = corpus(8)
    odd = np.zeros((2, X.shape[1]), dtype=np.float32)
    odd[0, 380], odd[1, 381] = 1.0, 1.0  # two items unlike anything else
    fit = model.fit(np.vstack([X, odd]), texts + ["zzz stray one", "qqq stray two"])
    assert (fit.labels != model.UNPLACED).all()
    assert min(t.size for t in fit.topics if t.parent == -1) >= 8


def test_the_map_is_laid_out_on_a_sample_and_the_rest_sit_beside_it():
    texts, X, _ = corpus(8)  # 120 items, layout learned on 40
    fit = model.fit(X, texts, limits=Limits(map_sample=40))
    assert fit.xy.shape == (120, 2) and np.abs(fit.xy).max() <= 1.0001
    assert len({tuple(row) for row in np.round(fit.xy, 4).tolist()}) > 60  # dots are spread, not stacked
    again = model.fit(X, texts, limits=Limits(map_sample=40))
    assert np.allclose(fit.xy, again.xy) and (fit.labels == again.labels).all()


def lopsided(seed=1):
    """A history shaped like a heavy user's: one kind of prompt set well apart (18%), twelve kinds
    of real work that overlap (80%), and one small odd group among the work (20 items, about 1%).
    The odd group is the last thing to join the work, so it is one side of the work's top division."""
    rng = np.random.default_rng(seed)

    def group(centre, n, spread):
        v = centre + rng.normal(0, spread, (n, 64))
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    apart = np.zeros(64)
    apart[0] = 1.0
    parts = [group(apart, 300, 0.03)]
    for k in range(12):
        centre = np.zeros(64)
        centre[1], centre[2 + k] = 0.97, (1 - 0.97**2) ** 0.5
        parts.append(group(centre, 112, 0.2))
    odd = np.zeros(64)
    odd[1], odd[20] = 0.3, 0.95
    parts.append(group(odd, 20, 0.03))
    X = np.vstack(parts).astype(np.float32)
    return X, [f"prompt {i}" for i in range(len(X))]


def test_a_few_odd_items_do_not_stop_a_dominant_topic_being_divided():
    X, texts = lopsided()
    fit = model.fit(X, texts, seed=7)
    sizes = [t.size for t in fit.topics if t.parent == -1]
    assert max(sizes) <= 0.5 * len(X), sizes  # no topic holds most of the history
    assert sum(sizes) == len(X) and (fit.labels != model.UNPLACED).all()  # and nothing is dropped
    assert min(sizes) >= 0.02 * len(X), sizes  # the odd items join a topic; they do not make one
    apart = fit.labels[:300]
    assert (apart == apart[0]).all() and (fit.labels[300:] != apart[0]).all()  # what was apart stays whole


def test_a_dominant_topic_gets_sub_topics_despite_odd_items():
    X, texts = lopsided()
    fit = model.fit(X, texts, seed=7, limits=Limits(max_topics=2))
    big = max((t for t in fit.topics if t.parent == -1), key=lambda t: t.size)
    subs = [t for t in fit.topics if t.parent == big.id]
    assert len(subs) >= 2 and sum(t.size for t in subs) == big.size
    assert set(fit.subs[fit.labels == big.id].tolist()) == {t.id for t in subs}


def test_a_history_without_clean_groups_still_gets_a_useful_number_of_topics():
    """Real histories score low for every division. Eight loose themes in two loose families:
    the coarse divisions score a little higher, and the finer one is still the one to show."""
    import dataclasses

    rng = np.random.default_rng(7)
    families = rng.normal(size=(2, 64))
    themes = np.vstack([families[k // 4] * 0.5 + rng.normal(size=64) * 0.5 for k in range(8)])
    X = np.vstack([themes[k] + rng.normal(size=(150, 64)) * 2.2 for k in range(8)])
    X = (X / np.linalg.norm(X, axis=1, keepdims=True)).astype(np.float32)
    texts = [f"theme{k} word{k}" for k in range(8) for _ in range(150)]
    sizes = sorted((t.size for t in model.fit(X, texts).topics if t.parent == -1), reverse=True)
    assert len(sizes) == 8 and sizes[0] <= 0.25 * len(X)
    strict = dataclasses.replace(Limits(), finer_within=-1.0)  # the best score alone
    assert len([t for t in model.fit(X, texts, limits=strict).topics if t.parent == -1]) < 6
