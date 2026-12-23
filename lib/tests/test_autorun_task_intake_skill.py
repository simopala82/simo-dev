"""The autorun-task-intake skill body: size cap and the rules it must state. Body = the text
after the closing frontmatter line. Each assertion pins a phrase, not the wording around it."""
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent.parent / "skills" / "autorun-task-intake" / "SKILL.md"
STEP_AGENT = SKILL.parent / "step-agent.md"
LIMIT = 7_000


def _body() -> str:
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\nname: autorun-task-intake\n")
    return text[text.index("\n---\n", 4) + len("\n---\n"):]


def test_body_stays_under_the_cap():
    assert len(_body()) <= LIMIT, f"autorun-task-intake body is {len(_body())} chars, limit {LIMIT}"


def test_no_retired_names():
    assert "afk_state" not in SKILL.read_text(encoding="utf-8")


@pytest.mark.parametrize("phrase", [
    "Never merge",
    "never force-push",
    "never `start_session`",
    "never create a ticket",
])
def test_forbidden_actions_are_named(phrase):
    assert phrase.lower() in _body().lower()


@pytest.mark.parametrize("phrase", [
    "/loop simo-dev:autorun-task-intake",
    "ScheduleWakeup",
    "phase 10",
    "simo-dev:task-intake",
])
def test_launch_resume_and_park_point(phrase):
    assert phrase in _body()


@pytest.mark.parametrize("call", ["is-stopped", "arm", "stop", "note --task", "notes --task"])
def test_state_script_calls(call):
    assert f'autorun_state.py" {call}' in _body()


def test_stop_check_has_three_outcomes():
    body = _body()
    assert "rc 0" in body and "rc 1" in body and "other rc" in body


def test_refire_prompt_is_a_no_argument_entry():
    assert "re-fire" in _body() and "no-argument entry" in _body()


def test_only_a_typed_launch_lifts_a_tombstone():
    assert "never counts as a launch" in _body()


def test_wakeup_prompt_carries_the_refire_marker():
    assert "prompt `simo-dev:autorun-task-intake (wakeup re-fire, not a user message)`, this prompt and not the `/loop` input verbatim" in _body()


def test_after_park_or_stop_a_message_never_ends_with_arm():
    body = _body()
    after = body[body.index("After a park or a stop, a message"):body.index("An explicit stop request")]
    assert "no `arm`, no wakeup" in after and "(`arm` and a wakeup)" not in after


def test_park_and_stop_end_the_loop():
    assert _body().count("`ScheduleWakeup` with `stop: true`") >= 3


def test_a_message_after_park_or_stop_does_not_rearm():
    assert "no park or stop since the last launch" in _body()


def test_arm_waits_for_phase_5():
    assert "after phase 5" in _body()


def test_catch_all_for_other_asks():
    assert "any other ask" in _body().lower()


def test_stop_request_writes_no_arm():
    assert "no `arm`" in _body()


def test_phase_6_hands_each_plan_task_to_a_step_agent():
    assert "the Driver section of this skill's `step-agent.md`" in _body()


@pytest.mark.parametrize("section, phrases", [
    ("## Driver", ["still running", "dispatch nothing", "no `model`", "--untracked-files=all",
                   "reported under `files:`", "last step that is not dropped yourself",
                   "second `result failed` note", "not a failure", "neither ticked nor dropped",
                   "result <done|failed|blocked|cut-off>", "may still be writing",
                   "approved mockup's absolute path", "\"gate and after\"", "a file grill-me wrote before task 1", "park, before the checks below",
                   "`[blocker]` it reported, then `result blocked`", "`blocked` at once",
                   "`[gate] task n: red <its text>`", "note each `red:` line first", "no such line → `red none: not reported`",
                   "across retries, a failure wins over a `none`"]),
    ("## Agent", ["only task", "absolute paths", "failing test first", "never commit", "never push",
                  "[fork]", "[deferred]", "[blocker]", "final message", "mktemp -d /tmp/claude_",
                  "scratchpad directory", "do not contain ` — dropped:`", "discard changes",
                  "build what it shows", "differ from the mockup",
                  "red: <command> → <failure>", "none: <why>", "none: written by an earlier run"]),
])
def test_step_agent_file_states_each_sides_rules(section, phrases):
    text = STEP_AGENT.read_text(encoding="utf-8")
    start = text.index(section)
    nxt = text.find("\n## ", start + 1)
    part = text[start:nxt if nxt != -1 else None].lower()
    for phrase in phrases:
        assert phrase in part, phrase


def test_driver_parks_a_blocked_agent_before_the_failure_checks():
    text = STEP_AGENT.read_text(encoding="utf-8")
    driver = text[text.index("## Driver"):text.index("## Agent")]
    assert driver.index("`Task N: blocked` or a `[blocker]`") < driver.index("--untracked-files=all")


def test_driver_notes_the_red_test_before_a_check_can_fail_the_task():
    text = STEP_AGENT.read_text(encoding="utf-8")
    driver = text[text.index("## Driver"):text.index("## Agent")]
    assert driver.index("`[gate] Task N: red") < driver.index("`Task N: blocked` or a `[blocker]`")


def test_phase_8_and_the_recap_read_the_red_notes_back():
    row = next(line for line in _body().splitlines() if line.startswith("| 8 MR |"))
    assert "`[gate] Task N: red` notes, per task a failure over a `none`" in row
    implement = next(line for line in _body().splitlines() if line.startswith("| 6 implement |"))
    assert "No plan file → note each red test yourself, as `[gate] Task 1: red" in implement
    recap = next(line for line in _body().splitlines() if line.startswith("3. Recap from `notes`"))
    assert "red tests" in recap
