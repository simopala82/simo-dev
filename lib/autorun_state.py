#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Autorun liveness state and decision notes for the autorun-task-intake skill.

State, keyed per repo+branch (the simo-status watchdog reads it the same way):
file ~/.claude/state/autorun/state (override: AUTORUN_STATE_FILE).
Entry format: <repo-id>:<branch>:<state>:<epoch>
  Parsed via rsplit(':', 3). repo-id has no ':' (normalized in repo_identity, or
  a remoteless fallback path that may legitimately contain ':'), branch has no
  ':' (git refname rule), state in {active, stopped}, epoch numeric.
repo-id / branch come from lib/repo_identity.py (single-sourced identity).
Entries expire after TTL_SECONDS; malformed/expired entries are purged on write.

States:
  active   autorun is driving this repo+branch.
  stopped  autorun was stopped on request or parked (tombstone): a wakeup queued
           earlier must exit instead of resuming this task.
  absent   no entry: never armed, or expired/purged.

Notes, keyed per task ID (stable across the branch rename of task-intake's phase 5):
file ~/.claude/state/autorun/notes/<task-id>.md (override dir: AUTORUN_NOTES_DIR).

Usage:
    autorun_state.py arm          [--repo PATH]  # mark repo+branch active (refresh epoch)
    autorun_state.py stop         [--repo PATH]  # mark repo+branch stopped (tombstone)
    autorun_state.py is-stopped   [--repo PATH]  # rc 0 stopped, rc 1 not; rc 2 identity unknown
    autorun_state.py status       [--repo PATH]  # print active|stopped|absent for repo+branch
    autorun_state.py note  --task ID   < text    # append stdin to the task's notes; rc 4 empty input
    autorun_state.py notes --task ID             # print the task's notes; rc 3 none yet

--repo resolves identity from PATH instead of the ambient process cwd (worktree-safe).
A --task that is not a task ID exits 2.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

# Single-source repo+branch identity from the sibling helper. Inserting the
# script's own dir makes `import repo_identity` resolve both when run as
# `python3 autorun_state.py` and when loaded via importlib in tests.
_LIB_DIR = str(Path(__file__).resolve().parent)
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)
from repo_identity import current_branch, repo_id  # noqa: E402

TTL_SECONDS = 7 * 24 * 3600
_STATES = ("active", "stopped")
# Same shape as flow_state.TASK_ID_RE (the task IDs flow_telemetry mints).
_TASK_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{4}-[A-Za-z0-9]{1,8}$")


def _now() -> float:
    return time.time()


def _state_file() -> Path:
    return Path(os.environ.get("AUTORUN_STATE_FILE") or os.path.expanduser("~/.claude/state/autorun/state"))


def _notes_file(task: str) -> Path:
    base = os.environ.get("AUTORUN_NOTES_DIR") or os.path.expanduser("~/.claude/state/autorun/notes")
    return Path(base) / f"{task}.md"


def _parse(line: str) -> tuple[str, str, str, int] | None:
    parts = line.rsplit(":", 3)
    if len(parts) != 4 or parts[2] not in _STATES or not parts[3].isdigit():
        return None
    return parts[0], parts[1], parts[2], int(parts[3])


def _live_entries(now: float) -> list[tuple[str, str, str, int]]:
    f = _state_file()
    if not f.exists():
        return []
    entries = []
    for line in f.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        entry = _parse(line.strip()) if line.strip() else None
        if entry and now - entry[3] <= TTL_SECONDS:
            entries.append(entry)
    return entries


def _write(entries: list[tuple[str, str, str, int]]) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"{r}:{b}:{s}:{t}\n" for r, b, s, t in entries), encoding="utf-8", errors="surrogateescape")


def _state_of(rid: str, branch: str, now: float) -> str:
    for r, b, s, _ in _live_entries(now):
        if r == rid and b == branch:
            return s
    return "absent"


def _set_state(state: str, repo: str | None = None) -> int:
    now = _now()
    rid, branch = repo_id(repo), current_branch(repo)
    entries = [e for e in _live_entries(now) if (e[0], e[1]) != (rid, branch)]
    entries.append((rid, branch, state, int(now)))
    _write(entries)
    print(f"autorun: {state} {rid}:{branch}")
    return 0


def arm(repo: str | None = None) -> int:
    return _set_state("active", repo)


def stop(repo: str | None = None) -> int:
    return _set_state("stopped", repo)


def status(repo: str | None = None) -> int:
    print(_state_of(repo_id(repo), current_branch(repo), _now()))
    return 0


def is_stopped(repo: str | None = None) -> int:
    return 0 if _state_of(repo_id(repo), current_branch(repo), _now()) == "stopped" else 1


def note(task: str) -> int:
    text = sys.stdin.read()
    if not text.strip():
        return 4
    f = _notes_file(task)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as out:
        out.write(text if text.endswith("\n") else text + "\n")
    return 0


def notes(task: str) -> int:
    f = _notes_file(task)
    if not f.exists():
        return 3
    sys.stdout.write(f.read_text(encoding="utf-8"))
    return 0


_REPO_CMDS = {"arm": arm, "stop": stop, "status": status, "is-stopped": is_stopped}
_TASK_CMDS = {"note": note, "notes": notes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in _REPO_CMDS:
        p = sub.add_parser(name)
        p.add_argument("--repo", default=None, help="resolve repo-id/branch from this path instead of the ambient cwd")
    for name in _TASK_CMDS:
        sub.add_parser(name).add_argument("--task", required=True, help="the task ID the notes belong to")
    args = parser.parse_args(argv)
    if args.cmd in _TASK_CMDS:
        if not _TASK_ID_RE.fullmatch(args.task):
            parser.error(f"--task: not a task ID: {args.task!r}")
        return _TASK_CMDS[args.cmd](args.task)
    if args.repo is not None and not Path(args.repo).is_dir():
        parser.error(f"--repo: not a directory: {args.repo}")
    try:
        return _REPO_CMDS[args.cmd](args.repo)
    except SystemExit as e:
        if args.repo is not None:
            parser.error(f"--repo {args.repo}: {e}")
        raise


if __name__ == "__main__":
    # A Windows pipe/redirect defaults to the ANSI code page (cp1252), which cannot encode
    # most non-ASCII text. stderr keeps backslashreplace: reconfigure() without errors= resets it to strict.
    # stdout keeps surrogateescape: the repo-id comes from git output decoded with surrogateescape.
    sys.stdout.reconfigure(encoding="utf-8", errors="surrogateescape")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
