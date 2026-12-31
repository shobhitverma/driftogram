import pytest

from driftogram import causes


@pytest.mark.parametrize("tool, error, expected", [
    ("ExitPlanMode", "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit...", "declined"),
    ("Bash", "[Request interrupted by user for tool use]", "declined"),
    ("Bash", "Permission to use Bash with command ls -la has been denied.", "blocked"),
    ("Agent", "Hook PreToolUse:Agent denied this tool", "blocked"),
    ("Bash", "Permission for this action was denied by the Claude Code auto mode classifier. Reason: Blocked by classifier.", "blocked"),
    ("Edit", "File has not been read yet. Read it first before writing to it.", "stale"),
    ("Edit", "String to replace not found in file.", "stale"),
    ("Edit", "File has been modified since read, either by the user or by a linter.", "stale"),
    ("Read", "File does not exist. Note: your current working directory is /work/app.", "missing"),
    ("Agent", "Agent type 'reviewer' not found. Available agents: general-purpose", "missing"),
    ("Bash", "Exit code 127\nzsh: command not found: pnpm", "missing"),
    ("Bash", "Exit code 1\ncat: notes.txt: No such file or directory", "exit"),  # a failing command, whatever it printed
    ("Bash", "Exit code 2\n2 failed, 14 passed", "exit"),
    ("Bash", "Command timed out after 2m 0s", "timeout"),
    ("WebFetch", "Request failed with status code 503", "network"),
    ("Read", "File content (31024 tokens) exceeds maximum allowed tokens (25000)", "toobig"),
    ("Read", "<tool_use_error>InputValidationError: Read failed due to the following issue</tool_use_error>", "input"),
    ("Glob", "<tool_use_error>Sibling tool call errored</tool_use_error>", "sibling"),
    ("Write", "Cannot edit files outside allowed directories", "blocked"),
    ("Task", "Something else went wrong", "other"),
    ("Read", "", "other"),
])
def test_the_cause_of_a_failed_action_is_read_from_its_error(tool, error, expected):
    assert causes.cause(tool, error) == expected


def test_every_cause_has_a_name_and_declined_is_known_by_its_number():
    assert [key for key, _ in causes.CAUSES][1:] == ["declined", "blocked", "stale", "missing", "timeout", "exit", "toobig", "input", "network", "sibling", "other"]
    assert all(label for _, label in causes.CAUSES[1:]) and causes.CAUSES[causes.DECLINED][0] == "declined"


def test_what_the_person_declined_is_not_counted_as_a_failure(transcript, isolated):
    from driftogram import build, pipeline
    from driftogram.store import Store

    t = transcript(session="s-one")
    t.turn("plan the migration, then run it", tools=[
        ("ExitPlanMode", {"plan": "1. add the column"}, "The user doesn't want to proceed with this tool use. The tool use was rejected.", True),
        ("Bash", {"command": "make migrate", "description": "Run the migration"}, "Exit code 2\nmigration failed", True),
        ("Edit", {"file_path": "/work/app/models.py", "old_string": "a", "new_string": "b"}, "File has not been read yet. Read it first before writing to it.", True),
        ("Read", {"file_path": "/work/app/models.py"}),
    ])
    t.write()
    store = Store()
    pipeline.refresh(store, allow_fit=False)
    data = build.build(store)
    assert data["asks"]["nFailed"] == [2] and data["asks"]["nDeclined"] == [1]  # three errors in the transcript, one of them a no
    acts = data["actions"]
    named = [acts["causeNames"][c] for c in acts["cause"]]
    assert named == ["You said no", "A command ended in an error", "Edit before read, or file changed", ""]
    assert acts["ok"] == [1, 0, 0, 1]
