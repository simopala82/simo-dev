#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Task binding store of lib/flow_telemetry.py: which task a session or a worktree holds.

Two keys of the retired full flow, still read by flow_telemetry.current_task so the
tasks it bound resolve; nothing writes a new binding (task-intake holds its task in
flow_telemetry's adopted file):
- session flag: <active-dir>/<session_id>. The active dir is
  ~/.claude/state/dev-flow/active, or $SIMO_DEV_FLOW_ACTIVE_DIR.
- worktree marker: <git-dir>/simo-dev-flow-active.

Both keys carry the task ID after a tab (`<epoch>\t<task-id>`); a legacy `<epoch>`
line holds no task. clear_session_task() (flow_telemetry `close`) ends the session's
task and keeps the flag. Library only, no command line.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

MARKER_NAME = "simo-dev-flow-active"
TASK_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{4}-[A-Za-z0-9]{1,8}$")


def active_dir() -> Path:
    return Path(os.environ.get("SIMO_DEV_FLOW_ACTIVE_DIR")
                or os.path.expanduser("~/.claude/state/dev-flow/active"))


def _safe_session(session: str) -> bool:
    return bool(session) and "/" not in session and session not in (".", "..")


def _git_dir(path: str) -> Path | None:
    try:
        out = subprocess.run(
            ["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-dir"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(out) if out else None


def _read_task(path: Path) -> str:
    try:
        fields = path.read_text(encoding="utf-8").strip().split("\t")
    except OSError:
        return ""
    return fields[1] if len(fields) > 1 else ""


def _flag_line(task_id: str) -> str:
    return f"{int(time.time())}\t{task_id}\n" if task_id else f"{int(time.time())}\n"


def session_task(session: str) -> str:
    if not _safe_session(session):
        return ""
    return _read_task(active_dir() / session)


def worktree_task(path: str) -> str:
    git_dir = _git_dir(path) if path else None
    return _read_task(git_dir / MARKER_NAME) if git_dir else ""


def clear_session_task(session: str) -> bool:
    """End the task: the flag stays, with no task ID."""
    if not _safe_session(session) or not (active_dir() / session).is_file():
        return False
    try:
        (active_dir() / session).write_text(_flag_line(""), encoding="utf-8")
    except OSError:
        return False
    return True
