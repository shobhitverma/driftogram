import json
import time

from driftogram.config import NAMING_MARKER
from driftogram.reader import describe_tool, read_file


def test_reads_turns_actions_and_tokens(transcript):
    t = transcript()
    t.turn("fix the failing video render", reply="Fixed it.", tokens=300, tools=[
        ("Bash", {"command": "ffmpeg -i a.mp4 b.mp4", "description": "Re-encode the clip"}, "boom", True),
        ("Read", {"file_path": "/work/demo/a.py"}),
    ])
    turns, loose = read_file(t.write())
    assert len(turns) == 1 and not loose
    turn = turns[0]
    assert turn.prompt == "fix the failing video render" and turn.reply == "Fixed it."
    assert turn.project == "/work/demo" and turn.kind == "normal"
    assert turn.tokens == 300 + 300 + 2 * 20  # each API message is counted once
    assert turn.tokens_cached == 5
    assert [a.tool for a in turn.actions] == ["Bash", "Read"]
    assert turn.actions[0].ok is False and turn.actions[0].error_excerpt == "boom"
    assert turn.actions[0].description == "Re-encode the clip"
    assert turn.actions[1].target == "/work/demo/a.py" and turn.actions[1].ok


def test_usage_is_not_double_counted_across_blocks_of_one_message(transcript):
    t = transcript()
    t.prompt("explain the video pipeline")
    usage = {"input_tokens": 50, "output_tokens": 50}
    for block in ({"type": "thinking", "thinking": "..."}, {"type": "text", "text": "Here it is."}):
        t.add({"type": "assistant", "message": {"id": "same-message", "stop_reason": "end_turn", "usage": usage, "content": [block]}})
    turns, _ = read_file(t.write())
    assert turns[0].tokens == 100


def test_skips_what_is_not_a_typed_prompt(transcript):
    t = transcript()
    t.prompt("<local-command-caveat>Caveat</local-command-caveat>")
    t.prompt("<command-name>/model</command-name><command-args></command-args>")
    t.prompt("<bash-input>ls -la</bash-input>")
    t.prompt("<task-notification>done</task-notification>")
    t.prompt("a meta entry that looks typed", isMeta=True)
    t.prompt("a subagent prompt", isSidechain=True)
    t.prompt("a compaction summary", isCompactSummary=True)
    t.turn("a real prompt about dns records")
    turns, loose = read_file(t.write())
    assert [x.prompt for x in turns] == ["a real prompt about dns records"]
    assert sorted((a.kind, a.tool) for a in loose) == [("command", "/model"), ("shell", "!")]
    assert [a.target for a in loose if a.kind == "shell"] == ["ls -la"]


def test_skips_driftograms_own_traffic(transcript):
    t = transcript()
    t.turn(NAMING_MARKER + "\nBelow are 4 clusters", reply='{"0": "Video work"}')
    t.turn("driftogram", reply="Opening.")
    t.turn("Driftogram", reply="Opening.")
    t.turn("what does driftogram do with my dns prompts", reply="It maps them.")
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["what does driftogram do with my dns prompts"]


def test_half_written_last_line_is_left_for_next_time(transcript):
    t = transcript()
    t.turn("first prompt about tests")
    turns, _ = read_file(t.write(trailing='{"type":"user","message":{"content":"half writ'))
    assert [x.prompt for x in turns] == ["first prompt about tests"]


def test_malformed_and_unknown_entries_never_raise(transcript):
    t = transcript()
    t.turn("a prompt about video")
    path = t.write()
    with path.open("a") as f:
        f.write("not json at all\n")
        f.write(json.dumps(["a", "list"]) + "\n")
        f.write(json.dumps({"type": "assistant", "message": "not a dict"}) + "\n")
        f.write(json.dumps({"type": "some-future-type", "payload": {"x": 1}}) + "\n")
        f.write(json.dumps({"type": "user", "message": {"content": [{"type": "image", "source": {}}]}}) + "\n")
    turns, _ = read_file(path, now=time.time() + 99999)
    assert len(turns) == 1


def test_running_turn_waits_then_counts_as_interrupted(transcript):
    t = transcript()
    t.turn("finished prompt about dns")
    t.prompt("still running prompt about video")
    t.tool("Bash", {"command": "sleep 100", "description": "Wait"})
    fresh = t.write(age_seconds=30)
    assert [x.prompt for x in read_file(fresh)[0]] == ["finished prompt about dns"]
    idle = t.write(age_seconds=7200)
    turns, _ = read_file(idle)
    assert [x.prompt for x in turns] == ["finished prompt about dns", "still running prompt about video"]
    assert turns[1].reply == "" and len(turns[1].actions) == 1


def test_long_prompt_is_truncated_and_marked(transcript):
    t = transcript()
    t.turn("video " + "x" * 5000)
    turn = read_file(t.write())[0][0]
    assert turn.truncated and len(turn.prompt) == 1000


def test_short_reply_kind_and_list_content_prompt(transcript):
    t = transcript()
    t.turn("yes")
    t.add({"type": "user", "message": {"content": [{"type": "text", "text": "look at this screenshot of the dns page"},
                                                    {"type": "image", "source": {"data": "..."}}]}})
    t.reply("I see it.")
    turns, _ = read_file(t.write())
    assert [x.kind for x in turns] == ["short", "normal"]
    assert turns[1].prompt == "look at this screenshot of the dns page"


def test_compaction_and_subagent(transcript):
    t = transcript()
    t.prompt("research the video codecs")
    t.tool("Agent", {"description": "Compare codecs", "subagent_type": "Explore", "prompt": "..."},
           extra={"totalTokens": 4321, "totalToolUseCount": 7})
    t.add({"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted"})
    t.reply("Here is the comparison.")
    turn = read_file(t.write())[0][0]
    assert turn.compacted
    kinds = {a.kind: a for a in turn.actions}
    assert kinds["subagent"].tool == "Agent:Explore" and kinds["subagent"].tokens == 4321
    assert "compaction" in kinds


def test_secrets_are_redacted_before_storage(transcript):
    t = transcript()
    t.turn("deploy with API_KEY=abcdef1234567890 please", tools=[
        ("Bash", {"command": "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz' https://x", "description": "Call the API"})])
    turn = read_file(t.write())[0][0]
    assert "abcdef1234567890" not in turn.prompt and "[redacted]" in turn.prompt
    assert "abcdefghijklmnopqrstuvwxyz" not in turn.actions[0].target


def test_describe_tool_shapes():
    assert describe_tool("mcp__github__create_issue", {"title": "Bug"}) == ("tool", "mcp:github", "create issue", "Bug")
    assert describe_tool("Grep", {"pattern": "TODO"})[3] == "TODO"
    assert describe_tool("WebSearch", {"query": "umap"})[3] == "umap"
    assert describe_tool("Unknown", None)[1] == "Unknown"


def test_skips_what_the_transcript_marks_as_automatic(transcript):
    from driftogram.config import AUTO_OPENINGS
    from driftogram.reader import read_session

    t = transcript()
    skipped = [
        t.prompt("a summary only the transcript shows", isVisibleInTranscriptOnly=True),
        t.prompt("a prompt the system queued about dns", promptSource="system"),
        t.prompt("a background task finished its video render", origin={"kind": "task-notification"}),
        t.prompt("another background task about the tests", turnOrigin="task_notification"),
    ]
    skipped += [t.prompt(opening + " and so on.") for opening in AUTO_OPENINGS]
    t.prompt("a real prompt about dns records", promptSource="typed", origin={"kind": "human"}, turnOrigin="human")
    t.reply("Done.")
    t.add({"type": "system", "subtype": "turn_duration", "durationMs": 5})
    turns, _, _, ids = read_session(t.write())
    assert [x.prompt for x in turns] == ["a real prompt about dns records"]
    assert ids == [e["uuid"] for e in skipped] and len(ids) == 7


def test_reply_to_an_automatic_prompt_stays_with_the_turn_before(transcript):
    t = transcript()
    t.turn("fix the video subtitles", tokens=100)
    t.prompt("This session is being continued from a previous conversation that ran out of context.")
    t.reply("Carrying on with the subtitles.", tokens=50)
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["fix the video subtitles"]
    assert turns[0].tokens == 200 + 100


def test_odd_values_in_the_source_fields_mean_typed(transcript):
    t = transcript()
    t.turn("a real prompt about the tests")
    t.lines[0].update(origin="not a dict", turnOrigin=7, promptSource=None)
    assert len(read_file(t.write())[0]) == 1


def test_an_origin_this_version_does_not_know_is_a_typed_prompt(transcript):
    t = transcript()
    t.turn("a prompt spoken about the dns records")
    t.lines[0].update(origin={"kind": "voice"}, turnOrigin="voice", promptSource="dictated")
    assert len(read_file(t.write())[0]) == 1


def test_editor_context_in_front_of_a_prompt_does_not_hide_it(transcript):
    t = transcript()
    t.prompt([{"type": "text", "text": "<ide_selection>The user selected lines 1 to 17 of a.txt:\nfoo</ide_selection>"},
              {"type": "text", "text": "make a script that joins the three texts"}])
    t.reply("Done.")
    t.prompt([{"type": "text", "text": "<ide_opened_file>The user opened b.py in the IDE.</ide_opened_file>"},
              {"type": "text", "text": "now one that fetches the plays"}])
    t.reply("Done.")
    t.prompt('<launch-selected-element> <element tag="button" id="save"/> </launch-selected-element> keep this button at the bottom')
    t.reply("Done.")
    t.prompt([{"type": "text", "text": "<ide_opened_file>The user opened c.py in the IDE.</ide_opened_file>"}])
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["make a script that joins the three texts", "now one that fetches the plays",
                                         "keep this button at the bottom"]


def test_a_prompt_that_starts_with_the_users_own_tag_is_a_prompt(transcript):
    t = transcript()
    t.prompt("<role>You are an expert game developer.</role>\n<task>Build the level editor.</task>", promptSource="typed")
    t.reply("Done.")
    t.prompt("<system-reminder>Something the harness added.</system-reminder>")
    turns, _ = read_file(t.write())
    assert len(turns) == 1 and turns[0].prompt.startswith("<role>You are an expert")


def test_a_prompt_dropped_before_any_reply_is_not_a_turn(transcript):
    t = transcript()
    t.prompt("its laggy and jittery, make it smoth")
    t.prompt("its laggy and jittery, make it smooth")
    t.reply("Smoothed it.")
    t.prompt("the last prompt, never answered")
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["its laggy and jittery, make it smooth", "the last prompt, never answered"]


def _answer(t, message_id, out, model="claude-opus-5-5", **usage):
    t.add({"type": "assistant", "message": {
        "id": message_id, "role": "assistant", "model": model, "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": out, **usage},
        "content": [{"type": "text", "text": "Done."}]}})


def test_the_last_usage_record_of_a_message_wins(transcript):
    t = transcript()
    t.prompt("write the migration for the orders table")
    _answer(t, "msg-a", 1)  # a placeholder written while the reply was still arriving
    _answer(t, "msg-a", 4)
    _answer(t, "msg-a", 900)
    turns, _ = read_file(t.write())
    assert turns[0].tokens == 910 and turns[0].model == "claude-opus-5-5"


def test_usage_is_kept_by_model_and_kind(transcript):
    t = transcript()
    t.prompt("explain the retry logic and fix it")
    _answer(t, "msg-a", 200, cache_creation_input_tokens=3000, cache_read_input_tokens=50000,
            cache_creation={"ephemeral_5m_input_tokens": 1000, "ephemeral_1h_input_tokens": 2000})
    _answer(t, "msg-b", 30, model="claude-haiku-5-5", cache_read_input_tokens=700)
    _answer(t, "msg-c", 5, model="<synthetic>")
    turn = read_file(t.write())[0][0]
    assert turn.usage == {"claude-opus-5-5": [10, 200, 1000, 2000, 50000], "claude-haiku-5-5": [10, 30, 0, 0, 700],
                          "": [10, 5, 0, 0, 0]}
    assert turn.tokens == 3210 + 40 + 15 and turn.tokens_cached == 50700


def test_a_slash_command_that_claude_answers_is_a_turn(transcript):
    t = transcript()
    t.prompt("<command-name>/model</command-name><command-args></command-args>")
    t.prompt("<local-command-stdout>Set model to opus</local-command-stdout>")
    t.prompt("<command-message>goal</command-message>\n<command-name>/goal</command-name>\n<command-args>get the importer passing its tests</command-args>")
    t.prompt("<local-command-stdout>Goal set: get the importer passing its tests</local-command-stdout>")
    t.prompt("The goal skill's own instructions, written by Claude Code.", isMeta=True)
    t.tool("Bash", {"command": "pytest", "description": "Run the tests"})
    t.reply("All green.")
    t.prompt("<command-name>/exit</command-name>")
    turns, loose = read_file(t.write())
    assert [x.prompt for x in turns] == ["/goal get the importer passing its tests"]
    assert turns[0].tokens > 0 and turns[0].reply == "All green."
    assert [a.tool for a in turns[0].actions] == ["Bash", "/exit"]  # given while the turn was the current one
    assert sorted(a.tool for a in loose) == ["/goal", "/model"]


def test_a_local_command_does_not_take_the_reply_that_follows_a_notice(transcript):
    t = transcript()
    t.turn("start the long export job")
    t.prompt("<command-name>/model</command-name>")
    t.prompt("<local-command-stdout>Set model to opus</local-command-stdout>")
    t.prompt("<task-notification>export finished</task-notification>", promptSource="system")
    t.reply("The export finished.")
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["start the long export job"] and turns[0].reply == "The export finished."


def _side(message_id, out, agent="abc", model="claude-haiku-5-5", **usage):
    return {"type": "assistant", "isSidechain": True, "agentId": agent, "uuid": message_id + str(out), "message": {
        "id": message_id, "role": "assistant", "model": model,
        "usage": {"input_tokens": 5, "output_tokens": out, **usage}, "content": [{"type": "text", "text": "..."}]}}


def test_a_subagents_own_transcript_gives_what_it_used(transcript):
    import json
    t = transcript()
    t.prompt("compare the two video codecs")
    t.tool("Agent", {"description": "Compare codecs", "subagent_type": "Explore", "prompt": "..."},
           extra={"agentId": "abc", "totalTokens": 90000, "resolvedModel": "claude-haiku-5-5",
                  "usage": {"input_tokens": 5, "output_tokens": 40, "cache_read_input_tokens": 89955}})
    t.reply("Here is the comparison.")
    path = t.write()
    side = path.with_suffix("") / "subagents"
    side.mkdir(parents=True)
    lines = [_side("s1", 1), _side("s1", 300, cache_creation_input_tokens=2000), _side("s2", 100, cache_read_input_tokens=7000)]
    (side / "agent-abc.jsonl").write_text("".join(json.dumps({**x, "timestamp": "2026-01-01T00:00:00Z", "sessionId": path.stem}) + "\n" for x in lines))
    turn = read_file(path)[0][0]
    agent = next(a for a in turn.actions if a.kind == "subagent")
    assert agent.tokens == 5 + 300 + 2000 + 5 + 100  # all it used, not the size of its last request
    assert turn.sub_usage == {"claude-haiku-5-5": [10, 400, 2000, 0, 7000]}
    assert turn.subagent_tokens == 2410 and turn.tokens == 220  # the turn's own tokens are unchanged


def test_subagent_records_inside_the_session_file_are_counted(transcript):
    t = transcript()
    t.prompt("audit the importer for race conditions")
    t.add(_side("s1", 500, agent="zzz"))
    t.add(_side("s1", 800, agent="zzz"))
    t.tool("Agent", {"description": "Audit", "subagent_type": "general-purpose", "prompt": "..."}, extra={"agentId": "zzz", "totalTokens": 50})
    t.add(_side("s9", 70, agent="unknown-agent"))
    t.reply("No races found.")
    turn = read_file(t.write())[0][0]
    assert next(a for a in turn.actions if a.kind == "subagent").tokens == 805
    assert turn.sub_usage == {"claude-haiku-5-5": [10, 870, 0, 0, 0]} and turn.subagent_tokens == 880


def test_without_a_transcript_a_subagent_counts_what_its_result_reports(transcript):
    t = transcript()
    t.prompt("summarise the changelog")
    t.tool("Agent", {"description": "Summarise", "subagent_type": "Explore", "prompt": "..."},
           extra={"agentId": "gone", "totalTokens": 90000, "resolvedModel": "claude-haiku-5-5",
                  "usage": {"input_tokens": 5, "output_tokens": 40, "cache_read_input_tokens": 89955}})
    t.reply("Summarised.")
    turn = read_file(t.write())[0][0]
    assert next(a for a in turn.actions if a.kind == "subagent").tokens == 45  # cache reads are not new tokens
    assert turn.sub_usage == {"claude-haiku-5-5": [5, 40, 0, 0, 89955]} and turn.subagent_tokens == 45


def test_a_tools_instruction_block_in_front_of_a_prompt_is_taken_off(transcript):
    t = transcript()
    t.prompt("<system_instruction>\nYou are working inside a desktop app that runs agents in workspaces.\n</system_instruction>\n\nFix the failing checkout test")
    t.reply("Fixed.")
    t.prompt("<system_instruction>The user has attached these files. Read them first.</system_instruction>\n"
             "<system-instruction>Be brief.</system-instruction> Create a PR for this branch")
    t.reply("Opened.")
    t.prompt("<system_instruction>Only the app's own words, nothing asked.</system_instruction>")
    turns, _ = read_file(t.write())
    assert [x.prompt for x in turns] == ["Fix the failing checkout test", "Create a PR for this branch"]
