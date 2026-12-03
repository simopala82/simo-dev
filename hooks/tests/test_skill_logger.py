#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tests for hooks/skill_logger.py: the step_start flow event and the plugin-enabled gate."""
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "skill_logger.py"


def run_hook(payload, tmp_path: Path, settings: dict | None = None, env_extra: dict | None = None):
    """Runs the real hook subprocess with HOME=tmp_path; returns the CompletedProcess."""
    if settings is not None:
        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir(parents=True, exist_ok=True)
        (claude_dir / "settings.json").write_text(json.dumps(settings))
    env = {k: v for k, v in os.environ.items() if not k.startswith("SIMO_DEV_")}
    env["HOME"] = str(tmp_path)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(HOOK)], text=True, env=env, capture_output=True,
                          input=payload if isinstance(payload, str) else json.dumps(payload))


def _events(tmp_path):
    out = {}
    tel = tmp_path / ".claude" / "state" / "dev-flow"
    for p in sorted(tel.glob("*.jsonl")):
        out[p.name] = [json.loads(line) for line in p.read_text().splitlines()]
    return out


def test_outside_a_task_only_simo_dev_skills_reach_the_session_file(tmp_path, git_repo):
    run_hook({"tool_input": {"skill": "simo-dev:guide"}, "session_id": "s1", "cwd": str(git_repo)}, tmp_path)
    run_hook({"tool_input": {"skill": "other:thing"}, "session_id": "s1", "cwd": str(git_repo)}, tmp_path)
    events = _events(tmp_path)
    assert list(events) == ["session-s1.jsonl"]
    assert [e["skill"] for e in events["session-s1.jsonl"]] == ["simo-dev:guide"]


def test_inside_a_task_every_skill_reaches_the_task_file(tmp_path, git_repo):
    adopted = tmp_path / ".claude" / "state" / "dev-flow" / "adopted"
    adopted.mkdir(parents=True)
    (adopted / "s2").write_text("20261109T1712-s2\n")
    run_hook({"tool_input": {"skill": "other:thing"}, "session_id": "s2", "cwd": str(git_repo)}, tmp_path)
    events = _events(tmp_path)
    assert list(events) == ["20261109T1712-s2.jsonl"]
    assert [(e["type"], e["skill"]) for e in events["20261109T1712-s2.jsonl"]] == [("step_start", "other:thing")]


def test_inside_a_task_a_non_git_cwd_still_gets_the_event(tmp_path):
    adopted = tmp_path / ".claude" / "state" / "dev-flow" / "adopted"
    adopted.mkdir(parents=True)
    (adopted / "s3").write_text("20261109T1712-s3\n")
    plain = tmp_path / "plain"
    plain.mkdir()
    run_hook({"tool_input": {"skill": "simo-dev:tdd"}, "session_id": "s3", "cwd": str(plain)}, tmp_path)
    assert list(_events(tmp_path)) == ["20261109T1712-s3.jsonl"]


def test_a_retired_work_step_with_no_task_is_not_adopted(tmp_path, git_repo):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {
        "content": "follow-up work\nparent task: 20261111T0930-abcd1234\n"}}) + "\n")
    run_hook({"session_id": "s5", "cwd": str(git_repo), "transcript_path": str(transcript),
              "tool_input": {"skill": "simo-dev:commit"}}, tmp_path)
    assert list(_events(tmp_path)) == ["session-s5.jsonl"]
    assert not (tmp_path / ".claude" / "state" / "dev-flow" / "adopted").exists()


def test_no_tsv_skill_log_is_written(tmp_path, git_repo):
    run_hook({"tool_input": {"skill": "simo-dev:guide"}, "session_id": "s1", "cwd": str(git_repo)}, tmp_path)
    assert not (tmp_path / ".claude" / "state" / "dev-flow-skills.log").exists()


def test_no_skill_writes_nothing(tmp_path, git_repo):
    run_hook({"session_id": "s1", "cwd": str(git_repo), "tool_input": {}}, tmp_path)
    assert _events(tmp_path) == {}


def test_plugin_disabled_writes_nothing(tmp_path, git_repo):
    run_hook({"session_id": "s1", "cwd": str(git_repo), "tool_input": {"skill": "simo-dev:guide"}}, tmp_path,
             settings={"enabledPlugins": {"simo-dev@simo-local": False}})
    assert _events(tmp_path) == {}


def test_settings_json_without_the_key_still_records(tmp_path, git_repo):
    # Only a literal `false` disables: a settings.json that never names the plugin fails open.
    run_hook({"session_id": "s1", "cwd": str(git_repo), "tool_input": {"skill": "simo-dev:guide"}}, tmp_path,
             settings={"enabledPlugins": {}})
    assert list(_events(tmp_path)) == ["session-s1.jsonl"]


def test_invalid_utf8_settings_json_fails_open(tmp_path, git_repo):
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / "settings.json").write_bytes(b'{"enabledPlugins": {"x": "\xff\xfe"}}')
    r = run_hook({"session_id": "s1", "cwd": str(git_repo), "tool_input": {"skill": "simo-dev:guide"}}, tmp_path)
    assert r.returncode == 0
    assert list(_events(tmp_path)) == ["session-s1.jsonl"]


def test_a_telemetry_failure_does_not_fail_the_hook(tmp_path, git_repo):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    r = run_hook({"tool_input": {"skill": "simo-dev:guide"}, "session_id": "s4", "cwd": str(git_repo)}, tmp_path,
                 env_extra={"SIMO_DEV_TELEMETRY_DIR": str(blocker / "dev-flow")})
    assert r.returncode == 0


def test_malformed_payload_exits_zero(tmp_path):
    assert run_hook("not json", tmp_path).returncode == 0
