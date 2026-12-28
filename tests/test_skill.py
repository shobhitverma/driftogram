"""A prompt that hands Claude Code the user's own past asks, so it can write a skill for them."""

import json

from driftogram import build, cli, pipeline, skill
from driftogram.store import Store


def test_the_prompt_lists_the_asks_and_says_what_to_write():
    text = skill.prompt(["run the tests  and fix\nwhat fails", "run the tests and fix what fails", "x" * 900], about="fixing tests")
    assert text.startswith("Below are 2 things I have asked Claude Code for more than once")
    assert 'I found them by searching my history for: "fixing tests"' in text
    assert "1. run the tests and fix what fails\n2. " + "x" * 400 + "…" in text  # tidied, said once, clipped
    assert ".claude/skills/" in text and "SKILL.md" in text and "CLAUDE.md" in text


def test_the_prompt_takes_at_most_twelve_asks():
    text = skill.prompt([f"ask number {k} about the dns records" for k in range(30)])
    assert text.startswith("Below are 12 things") and "12. ask number 11" in text and "13. " not in text
    assert "searching my history" not in text


def test_the_page_carries_the_same_wording(history):
    store = Store()
    pipeline.refresh(store, quiet=True)
    template = build.build(store)["meta"]["skillPrompt"]
    assert "{count}" in template and "{examples}" in template and "{found}" in template
    filled = template.replace("{count}", "2").replace("{found}", "").replace("{examples}", "1. a\n2. b")
    assert filled == skill.prompt(["a", "b"])


def test_skill_command_prints_a_prompt_from_the_closest_asks(history, capsys):
    cli.main(["--json", "--names", "keywords"])
    capsys.readouterr()
    assert cli.main(["skill", "render", "the", "video"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("Below are ") and "video" in out and 'searching my history for: "render the video"' in out
    assert "claude" in err  # says how to hand it to Claude Code
    assert cli.main(["skill"]) == 2
    assert "driftogram skill" in capsys.readouterr().err


def test_json_lists_sessions_with_what_they_cost(history, capsys):
    assert cli.main(["--json", "--names", "keywords"]) == 0
    sessions = json.loads(capsys.readouterr().out)["sessions"]
    assert sessions[0]["turns"] == 45 and sessions[0]["tokens"] > 0 and sessions[0]["topics"]


def test_text_that_looks_like_a_placeholder_is_put_in_as_it_is():
    text = skill.prompt(["rename {examples} to {count} in the template", "IFS=$'\\n' read the lines"], about="{examples}")
    assert "1. rename {examples} to {count} in the template\n2. IFS=$'\\n' read the lines" in text
    assert 'searching my history for: "{examples}"' in text and text.startswith("Below are 2 things")


def test_skill_command_uses_the_whole_ask_not_a_short_excerpt(transcript, capsys):
    t = transcript()
    long_ask = "render the video " + "with the subtitles burned in " * 9  # well over 160 characters
    for k in range(4):
        t.turn(f"{long_ask}take {k}")
    t.write()
    cli.main(["--json", "--names", "keywords"])
    capsys.readouterr()
    assert cli.main(["skill", "render the video's subtitles"]) == 0
    out, err = capsys.readouterr()
    assert long_ask + "take" in out
    assert """claude "$(driftogram skill 'render the video'"'"'s subtitles')\"""" in err
