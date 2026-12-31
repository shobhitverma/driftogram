from driftogram import habits


def test_short_prompts_typed_again_and_again_are_found_word_for_word():
    prompts, sessions = [], []
    work = ["add a retry to the importer", "why is the cart total wrong on mobile", "rename the billing module", "write a test for the parser",
            "the deploy script fails on staging, find out why", "draft the release notes for the search change"]
    for k in range(6):  # six sessions: some work, a chore, a command, a go-ahead
        prompts += [work[k], "Commit and push.", "/review", "yes"]
        sessions += [f"s{k}"] * 4
    prompts += ["commit  and push", "run the linter", "run the linter", "run the linter", "run the linter", "run the linter"]
    sessions += ["s0", "s0", "s0", "s0", "s0", "s0"]  # five times, but all in one session
    found = habits.find(prompts, sessions, cost=[0.5] * len(prompts))

    by_text = {g["text"]: g for g in found["often"]}
    assert set(by_text) == {"Commit and push.", "/review"}  # the long ask differs each time; the linter is one session's
    chore = by_text["Commit and push."]
    assert (chore["kind"], chore["n"], chore["sessions"], chore["cost"]) == ("chore", 7, 6, 3.5)  # case, spacing and the full stop do not matter
    assert [prompts[i].lower().split()[0] for i in chore["items"]] == ["commit"] * 7
    assert by_text["/review"]["kind"] == "command" and by_text["/review"]["n"] == 6
    assert found["oftenTurns"] == 13 and found["oftenCount"] == 2
    assert [prompts[i] for i in found["yes"]] == ["yes"] * 6  # a go-ahead is its own finding, not a habit
    assert found["openers"] == []  # every session opens differently


def test_a_go_ahead_is_a_whole_prompt_that_only_says_go_on():
    for said in ("yes", "Yes!", "ok", "go ahead", "Continue.", "ok do it", "2", "lgtm", "yes please", "ok sounds good", "ok ship it", "Yes, go for it", "do it", "do that"):
        assert habits.is_go_ahead(said), said
    for said in ("yes, but use the staging database", "no", "", "continue with the second plan and skip the tests", "ok so what about the retry",
                 "try again", "ship it", "12", "good", "do the second one"):  # no yes in them, or more than a yes
        assert not habits.is_go_ahead(said), said


def test_sessions_that_open_with_the_same_prompt_are_grouped_despite_ids_and_numbers():
    prompts, sessions = [], []
    for k in range(5):
        prompts += [f"Please review the changes in this workspace {k:02d}ab{k}c9f4e and report problems", "thanks"]
        sessions += [f"r{k}"] * 2
    prompts += ["fix the login bug on the settings page", "yes"]
    sessions += ["other", "other"]
    found = habits.find(prompts, sessions)
    # One sentence with a changing id in it is one habit, said once: in the list of what is retyped, not again as an opener.
    assert found["openers"] == [] and len(found["often"]) == 1 and found["often"][0]["n"] == 5
    assert found["often"][0]["items"] == [0, 2, 4, 6, 8] and found["often"][0]["text"].startswith("Please review the changes in this workspace … and")
    assert habits.find(prompts, sessions, with_text=False)["often"][0]["text"] == ""  # a page made without text carries none


def test_a_long_opener_with_a_changing_number_is_still_an_opener():
    prompts, sessions = [], []
    opening = "Please read the handbook first, then look at the open items and the last three commits, and tell me where the work on ticket {} stands before doing anything"
    for k in range(5):
        prompts += [opening.format(100 + k), "thanks"]
        sessions += [f"r{k}"] * 2
    found = habits.find(prompts, sessions)
    assert found["often"] == [] and len(found["openers"]) == 1 and found["openers"][0]["n"] == 5 and found["openerSessions"] == 5


def test_an_opener_that_is_already_listed_as_a_habit_is_not_said_twice():
    prompts, sessions = [], []
    for k in range(6):
        prompts += ["Please review the changes in this workspace", "thanks a lot"]
        sessions += [f"r{k}"] * 2
    found = habits.find(prompts, sessions)
    assert [g["n"] for g in found["often"]] == [6] and found["openers"] == []  # and a thank-you is not a habit


def test_a_sentence_is_one_habit_whatever_name_is_in_it():
    one = habits.template(habits.tidy('Merge the branch "feature/login-form" into "main" and run the checks'))
    two = habits.template(habits.tidy('Merge the branch "fix/cart" into "main" and run the checks'))
    assert one == two and "#" in one
    assert habits.template(habits.tidy("run the tests")) == "run the tests"  # nothing to take out
    for written_by_a_program in ("<task-notification>done</task-notification>", "[Request interrupted by user]", "Base directory for this skill: somewhere", 'This skill can only be invoked by the user. Ask them to run the "deploy" skill for you.',
                                 '{"type":"result"}', "/compact", "/model opus"):
        assert habits.not_typed(written_by_a_program), written_by_a_program
    assert not habits.not_typed("please fix the login bug") and not habits.not_typed("/review-pr 12")
