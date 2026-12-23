#!/usr/bin/env python3
"""The scope_fetch_cmd of the `jira` tracker type (lib/tracker_config.py), run by jira_scope.py.

Wraps the `jira` CLI to satisfy the scope_fetch_cmd contract: positional
`<key> <comments>` in, plain-text ticket view (with N comments) on stdout,
exit code passed straight through from the `jira` subprocess.
jira_scope.py owns the char cap, the .claude/no-tracker marker check, and
ANSI-stripping -- this script owns only the JIRA-CLI-specific argv shape.

Usage:
    jira_scope_fetch.py <key> <comments>

Test seam: DEV_REVIEW_JIRA_BIN overrides the binary (default 'jira'); split
on spaces so a test can point it at `python3 /path/fake_jira.py`.

Timeout: jira_scope.py wraps its call to this script in its own
DEV_REVIEW_JIRA_TIMEOUT-based timeout. On a hang, Python's subprocess timeout
kills only the direct child -- if that outer timeout fired first, it would
kill this script's own process but leave the `jira` grandchild it started
running, orphaned. So this script applies the SAME env var to its own `jira`
call, shaved a couple seconds shorter, to fire first and reap the real
process cleanly.
"""
import os
import shlex
import subprocess
import sys


def _jira_argv():
    return shlex.split(os.environ.get("DEV_REVIEW_JIRA_BIN", "jira"))


def _timeout():
    try:
        outer = float(os.environ.get("DEV_REVIEW_JIRA_TIMEOUT", "15"))
    except ValueError:
        outer = 15.0
    return max(1.0, outer - 2.0)


def main(argv):
    if len(argv) != 2:
        print("usage: jira_scope_fetch.py <key> <comments>", file=sys.stderr)
        return 1
    key, comments = argv
    cmd = _jira_argv() + ["issue", "view", key, "--plain", "--comments", comments]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_timeout())
    except subprocess.TimeoutExpired:
        return 1
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
