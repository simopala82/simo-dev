#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Post one gate-output comment to the ticket tracker, if configured.

Single call site for every comment the canonical dev flow posts to a
ticket: task-intake's Direction, Plan and What to test comments. Routes through tracker_config.py's
comment_cmd field, so posting is a silent no-op wherever comment_cmd is
unconfigured for the ticket's prefix -- the same no-op-if-unconfigured
contract every other tracker_config field already has.

Usage:
    post_tracker_comment.py [--cwd <REPO_DIR>] <TICKET_KEY> <BODY_FILE>
    post_tracker_comment.py --branch-of <REPO_DIR> <BODY_FILE>

--cwd runs comment_cmd in <REPO_DIR> (tracker_config.py run --cwd): a
binding that resolves the repo from its cwd comments on that repo's
issue, not on the caller's. Without it comment_cmd inherits the cwd.
The second form derives the key from <REPO_DIR>'s current branch with
derive_ticket_key.py (cwd <REPO_DIR>, so its no-tracker marker and
ticket-key override apply), in one call instead of two, and runs
comment_cmd in <REPO_DIR> too. BODY_FILE reaches comment_cmd as an
absolute path, so a relative one still names the caller's file.

Prints exactly one status line to stdout. Always exits 0 (via main()) --
posting a gate comment is best-effort, never a gate a caller should fail
on:
    skipped: no ticket key
    skipped: no branch at <REPO_DIR>      (--branch-of only: git could not read the branch there)
    skipped: comment_cmd not configured for <PREFIX>
    posted: <KEY>
    failed: comment_cmd exited <rc> for <KEY>   (rc 1 also: --cwd names no directory)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import derive_ticket_key  # noqa: E402
import tracker_config as tc  # noqa: E402


def post(key: str, body_file: str, cwd: str | None = None) -> str:
    if not key:
        return "skipped: no ticket key"
    prefix = key.split("-")[0].upper()
    path = tc.config_path()
    if not tc.get_field(prefix, "comment_cmd", path):
        return f"skipped: comment_cmd not configured for {prefix}"
    rc = tc.run_field(prefix, "comment_cmd", [key, os.path.abspath(body_file)], path, cwd=cwd)
    if rc == 0:
        return f"posted: {key}"
    return f"failed: comment_cmd exited {rc} for {key}"


def key_of(repo: str) -> str | None:
    proc = subprocess.run(["git", "-C", repo, "branch", "--show-current"], capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    return derive_ticket_key.derive(proc.stdout.strip(), cwd=repo)


def main(argv: list[str]) -> int:
    cwd = None
    if argv[:1] == ["--branch-of"] and len(argv) == 3:
        cwd = argv[1]
        key = key_of(cwd)
        if key is None:
            print(f"skipped: no branch at {cwd}")
            return 0
        argv = [key, argv[2]]
    elif argv[:1] == ["--cwd"] and len(argv) == 4:
        cwd, argv = argv[1], argv[2:]
    if len(argv) != 2 or argv[0] in ("--branch-of", "--cwd"):
        print("usage: post_tracker_comment.py [--cwd <REPO_DIR>] <TICKET_KEY> <BODY_FILE>\n"
              "       post_tracker_comment.py --branch-of <REPO_DIR> <BODY_FILE>", file=sys.stderr)
        return 1
    print(post(argv[0], argv[1], cwd=cwd))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
