from driftogram import work


def _turn(session, start, seconds):
    return {"session": session, "ts": float(start), "duration_ms": int(seconds * 1000)}


def test_hours_sessions_side_by_side_and_the_persons_own_tools():
    day = 1_800_000_000.0
    turns = [
        _turn("a", day, 600), _turn("b", day + 120, 600),  # b starts while a is working: side by side
        _turn("c", day + 5000, 300),  # alone
        _turn("a", day + 9000, 30), _turn("d", day + 9010, 30),  # overlap of twenty seconds: not long enough
        {"session": "e", "ts": day + 20000, "duration_ms": None},  # an older transcript: no length recorded
    ]
    actions = [
        {"kind": "command", "tool": "/review", "description": "", "ok": 1, "tokens": 0, "ts": day},
        {"kind": "command", "tool": "/review", "description": "", "ok": 1, "tokens": 0, "ts": day + 50},
        {"kind": "subagent", "tool": "Agent:code-reviewer", "description": "Review the plan", "ok": 0, "tokens": 5000, "ts": day + 60},
        {"kind": "tool", "tool": "Skill", "description": "debugging", "ok": 0, "tokens": 0, "ts": day + 70},
        {"kind": "tool", "tool": "Bash", "description": "Run the tests", "ok": 0, "tokens": 0, "ts": day + 80},
    ]
    found = work.summary(turns, actions, causes=[0, 0, 6, 1, 6])  # the skill call was declined by the person, not failed
    assert found["hours"] == round((600 + 600 + 300 + 30 + 30) / 3600, 1) and found["timed"] == round(5 / 6, 2)
    assert (found["sessions"], found["together"], found["peak"], found["sideDays"]) == (5, 2, 2, 1)
    assert [(t["kind"], t["name"], t["n"], t["failed"]) for t in found["tools"]] == [
        ("command", "/review", 2, 0), ("skill", "debugging", 1, 0), ("helper", "code-reviewer", 1, 1)]  # the most used of each kind
    assert found["tools"][2]["tokens"] == 5000 and found["toolKinds"] == {"command": 1, "skill": 1, "helper": 1}
    assert work.summary([], [])["hours"] == 0
