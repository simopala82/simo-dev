#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""PostToolUse hook on Skill. Appends a `step_start` flow event (lib/flow_telemetry.py) for
every skill invocation: to the session's task file when it holds a task, else, for
`simo-dev:*` skills only, to `session-<id>.jsonl` (a later `start` in that session does not
move those lines). The cwd matters only through flow_telemetry.current_task: a session with
no task of its own falls back to the cwd's worktree marker of the retired full flow, so in a
tree such a task still marks a skill lands in that task's file.

The hook never fails: any error (bad payload, unwritable telemetry dir) exits 0. The
`dev-flow-skills.log` TSV it also wrote lost its last reader with the review record
(lib/review_marker.py) and is no longer written.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _plugin_enabled() -> bool:
    """Fail-open: only a literal `false` for simo-dev@simo-local disables it."""
    settings_path = Path(os.path.expanduser("~/.claude/settings.json"))
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8", errors="replace"))
        return data.get("enabledPlugins", {}).get("simo-dev@simo-local") is not False
    except (OSError, json.JSONDecodeError, AttributeError, UnicodeError):
        return True


def _emit_event(skill: str, session: str, cwd: str) -> None:
    """Fail-open: a telemetry failure must never fail the hook."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
        import flow_telemetry

        task = flow_telemetry.current_task(session, cwd)
        if task:
            flow_telemetry.record("step_start", session, cwd, {"skill": skill}, task=task)
        elif session and skill.startswith("simo-dev:"):
            flow_telemetry.append_event(flow_telemetry.session_file(session),
                                        flow_telemetry.build_event("step_start", "", session, {"skill": skill}))
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    if not _plugin_enabled():
        return 0
    try:
        payload = json.loads(sys.stdin.read())
        skill = (payload.get("tool_input") or {}).get("skill") or ""
        session = payload.get("session_id") or ""
        cwd = payload.get("cwd") or ""
    except (json.JSONDecodeError, AttributeError, TypeError):
        return 0
    if skill:
        _emit_event(skill, session, cwd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
