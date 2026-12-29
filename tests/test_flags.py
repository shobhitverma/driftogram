import numpy as np

from driftogram import flags
from driftogram.config import Limits

DAY = 86400.0
NOW = 1_800_000_000.0


def run(ts, topic, tokens=None, n_failed=None, compacted=None, session=None, kind=None, dist=None,
        sim_prev=None, topics=None, has_model=True, limits=Limits()):
    n = len(ts)
    topics = topics or {0: {"name": "alpha", "parent": -1}, 1: {"name": "beta", "parent": -1}}
    return flags.ask_flags(
        np.array(ts, dtype=float), np.array(topic), np.array(dist if dist is not None else [0.1] * n),
        {t: 0.2 for t in topics}, np.array(tokens if tokens is not None else [0] * n, dtype=float),
        session or ["s"] * n, kind or ["normal"] * n, np.array(n_failed if n_failed is not None else [0] * n),
        np.array(compacted if compacted is not None else [0] * n),
        np.array(sim_prev if sim_prev is not None else [0.0] * n), topics, has_model, NOW, limits)


def types(result):
    return sorted(f.type for f in result[1])


def test_unusual_needs_a_model_and_ignores_short_replies():
    ts = [NOW - DAY] * 4
    out = run(ts, [-1, 0, 0, -1], dist=[0.5, 0.1, 0.9, 0.5], kind=["normal", "normal", "normal", "short"])
    assert types(out) == ["unusual", "unusual"]  # fits no topic, and far from its topic
    assert out[0].tolist() == [1, 0, 1, 0]
    assert types(run(ts, [-1, 0, 0, -1], has_model=False)) == []


def test_surge_needs_four_weeks_of_history():
    old = [NOW - 40 * DAY + i * DAY for i in range(30)]
    recent = [NOW - DAY] * 8
    ts, topic = old + recent, [1] * 30 + [0] * 8
    out = run(ts, topic)
    assert "surge" in types(out) and out[2][0] == ["surge"]
    young = [NOW - 10 * DAY] * 5 + recent
    assert "surge" not in types(run(young, [1] * 5 + [0] * 8))


def test_gone_quiet():
    alpha = [NOW - (60 - 7 * w) * DAY for w in range(4)]  # active in four earlier weeks, then nothing
    beta = [NOW - DAY * d for d in range(1, 6)]
    out = run(alpha + beta, [0] * 4 + [1] * 5)
    assert "quiet" in types(out) and out[2][0] == ["quiet"]
    assert "quiet" not in types(run(alpha[2:] + beta, [0] * 2 + [1] * 5))


def test_cost_flags_need_enough_turns_and_respect_the_floor():
    n = 120
    ts = [NOW - DAY - i for i in range(n)]
    tokens = [1000] * (n - 12) + [3000] * 7 + [500_000] * 5
    topic = [0] * (n - 12) + [1] * 12
    out = run(ts, topic, tokens=tokens)
    assert types(out).count("expensive") == 5 and "expensive_topic" in types(out)
    assert out[2][1] == ["expensive_topic"]
    cheap = run(ts, topic, tokens=[100] * (n - 12) + [900] * 12)
    assert "expensive" not in types(cheap)  # above the 95th percentile but under the floor
    assert "expensive" not in types(run(ts[:50], topic[:50], tokens=tokens[-50:]))


def test_going_in_circles_counts_only_similar_prompts_in_a_row():
    ts = [NOW - 1000 + i for i in range(7)]
    # each value is the similarity to the turn before it in the session
    out = run(ts, [0] * 7, sim_prev=[0.0, 0.95, 0.97, 0.99, 0.93, 0.2, 0.95])
    circles = [f for f in out[1] if f.type == "circles"]
    assert len(circles) == 1 and circles[0].items == [0, 1, 2, 3, 4]
    assert "circles" not in types(run(ts[:4], [0] * 4, sim_prev=[0.0, 0.95, 0.95, 0.95]))
    two_sessions = run(ts[:6], [0] * 6, sim_prev=[0.0, 0.95, 0.95, 0.0, 0.95, 0.95], session=["a"] * 3 + ["b"] * 3)
    assert "circles" not in types(two_sessions)


def test_rough_turn_long_session_and_provisional():
    ts = [NOW - 10, NOW - 5, NOW - 1]
    topics = {0: {"name": "alpha", "parent": -1}, 5: {"name": "k8s", "parent": -1, "provisional": True}}
    out = run(ts, [0, 0, 5], n_failed=[3, 1, 0], compacted=[0, 1, 0], topics=topics)
    assert types(out) == ["long_session", "new_topic", "rough"]
    assert out[2][5] == ["new_topic"]


def test_action_flags():
    n = 240
    ts = np.arange(n, dtype=float) + NOW - 1000
    topic = np.array([0] * 200 + [1] * 40)
    ok = np.ones(n, dtype=bool)
    ok[200:220] = False  # group 1 fails half the time
    size = np.full(n, 100.0)
    size[5] = 900_000
    turn = np.array([i // 6 for i in range(n)])
    keys = [f"k{i}" for i in range(n)]
    keys[12] = keys[13] = keys[14] = "same"  # one action three times in turn 2
    tools = ["Bash"] * 200 + ["Edit"] * 40
    topics = {0: {"name": "tests", "parent": -1}, 1: {"name": "edits", "parent": -1}}
    embedded = np.ones(n, dtype=bool)
    topic[30] = -1
    bits, found, groups, flagged_tools = flags.action_flags(ts, topic, ok, size, turn, keys, tools, topics, True, embedded)
    kinds = sorted({f.type for f in found})
    assert kinds == ["failure_cluster", "heavy", "repeated", "unusual_action"]
    assert groups[1] == ["failure_cluster"] and flagged_tools == ["Edit"]
    assert bits[5] & flags.ACTION_BITS["heavy"] and bits[13] & flags.ACTION_BITS["repeated"]
    assert bits[205] & flags.ACTION_BITS["failed"] and bits[30] & flags.ACTION_BITS["unusual"]
    few = flags.action_flags(ts[:50], topic[:50], ok[:50], size[:50], turn[:50], keys[:50], tools[:50], topics, True, embedded[:50])
    assert "heavy" not in {f.type for f in few[1]}  # not enough actions yet


def test_empty_inputs():
    assert run([], [])[1] == []
    empty = np.zeros(0)
    assert flags.action_flags(empty, empty.astype(int), empty.astype(bool), empty, empty.astype(int), [], [], {}, False, empty.astype(bool))[1] == []


def test_a_long_session_is_one_flag_however_often_it_was_compacted():
    ts = [NOW - DAY - i for i in range(6)]
    out = run(ts, [0] * 6, compacted=[1, 1, 1, 0, 1, 0], session=["a", "a", "a", "a", "b", "c"])
    found = [f for f in out[1] if f.type == "long_session"]
    assert sorted(f.label for f in found) == ["Long session (compacted 3 times)", "Long session (compacted)"]
    assert sorted(len(f.items) for f in found) == [1, 3]
    assert out[0].tolist() == [16, 16, 16, 0, 16, 0]  # every compacted turn keeps its mark


def test_half_the_tokens_in_a_few_sessions_is_said_once():
    n = 200
    ts = [NOW - DAY - i for i in range(n)]
    session = [f"s{i % 40}" for i in range(n)]
    tokens = [900_000 if s in ("s0", "s1") else 10_000 for s in session]
    out = run(ts, [0] * n, tokens=tokens, session=session)
    found = [f for f in out[1] if f.type == "costly_sessions"]
    assert [f.label for f in found] == ["Half of all tokens went to 2 of 40 sessions"]
    assert {session[i] for i in found[0].items} == {"s0", "s1"} and len(found[0].items) == 10
    even = run(ts, [0] * n, tokens=[10_000] * n, session=session)
    assert "costly_sessions" not in types(even)
    few = run(ts, [0] * n, tokens=tokens, session=[f"s{i % 10}" for i in range(n)])
    assert "costly_sessions" not in types(few)  # with ten sessions, two of them is not "a few"


def test_many_flags_of_one_kind_become_one_row():
    make = lambda kind, i, label: flags.Flag(kind, "asks", label, NOW - i, item=i)  # noqa: E731
    found = [make("expensive", i, f"Expensive turn ({(i + 1) * 1000:,} tokens)") for i in range(7)]
    found += [make("rough", i, "Rough turn (3 failed actions)") for i in (8, 9)]
    found += [flags.Flag("long_session", "asks", "Long session (compacted 2 times)", NOW - k, item=20 + 2 * k, items=[20 + 2 * k, 21 + 2 * k])
              for k in range(5)]
    found.append(flags.Flag("surge", "asks", "Surge: alpha (9 this week)", NOW, topic=0))
    out = flags.grouped(found)
    by = {}
    for f in out:
        by.setdefault(f.type, []).append(f)
    assert [f.label for f in by["expensive"]] == ["7 expensive turns"] and by["expensive"][0].items == list(range(7))
    assert by["expensive"][0].ts == NOW  # the most recent of them
    assert len(by["rough"]) == 2 and len(by["surge"]) == 1  # three or fewer stay as they are
    assert [f.label for f in by["long_session"]] == ["5 long sessions (compacted)"] and len(by["long_session"][0].items) == 10
    assert flags.grouped(found, Limits(flag_group_over=10))[0].label.startswith("Expensive turn")


def test_grouped_action_flags_say_what_they_are():
    found = [flags.Flag("heavy", "actions", f"Heavy output ({30_000 + i:,} characters)", NOW - i, item=i) for i in range(5)]
    found += [flags.Flag("unusual_action", "actions", "Unusual action", NOW - i, item=i) for i in range(4)]
    assert sorted(f.label for f in flags.grouped(found)) == ["4 unusual actions", "5 heavy outputs"]


def test_nothing_has_gone_quiet_when_all_work_stopped():
    """Two topics, both idle for three weeks: the person was away. Neither is 'gone quiet'."""
    now = 1_800_000_000.0
    day = 86400.0
    ts, topic = [], []
    for week in range(3, 12):
        for k in range(6):
            ts.append(now - week * 7 * day - k * 3600)
            topic.append(k % 2)
    n = len(ts)
    topics = {0: {"name": "Payments", "radius": 1.0}, 1: {"name": "Deploys", "radius": 1.0}}
    args = (np.zeros(n), {0: 1.0, 1: 1.0}, np.zeros(n), ["s"] * n, ["normal"] * n, np.zeros(n, dtype=int), np.zeros(n, dtype=int),
            np.zeros(n), topics, True, now)
    _, found, _ = flags.ask_flags(np.array(ts), np.array(topic), *args)
    assert not [f for f in found if f.type == "quiet"]
    busy = np.array(ts + [now - day])  # one of the two is still in use: the other has gone quiet
    n += 1
    args = (np.zeros(n), {0: 1.0, 1: 1.0}, np.zeros(n), ["s"] * n, ["normal"] * n, np.zeros(n, dtype=int), np.zeros(n, dtype=int),
            np.zeros(n), topics, True, now)
    _, found, _ = flags.ask_flags(busy, np.array(topic + [0]), *args)
    assert [f.label for f in found if f.type == "quiet"] == ["Gone quiet: Deploys"]
