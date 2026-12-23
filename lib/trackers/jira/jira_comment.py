#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Post one ticket comment via the `jira` CLI, REST v2 fallback on failure.

The comment_cmd of the `jira` tracker type (lib/tracker_config.py): every ticket
comment the dev flow posts goes through it.

Usage:
    jira_comment.py <ISSUE_KEY> <BODY_FILE>

<BODY_FILE> is UTF-8 text. Jira wiki markup (e.g. "h4. Heading", "* bullet")
renders correctly through both paths below.

Primary path: `jira issue comment add <KEY> --no-input --template <BODY_FILE>`,
capped at a 15s timeout (falls through to REST on expiry, same as any other
CLI failure -- a hang here is exactly the failure class this script exists
to route around). Body-on-file only, never a positional arg or heredoc -- a
positional/heredoc body hung the CLI 15+ minutes with no output, no TTY
present (observed 2026-08-25); --template completed in seconds.

REST fallback (CLI missing or failing): POST /rest/api/2/issue/<KEY>/comment
with a plain-string body (v2, not v3 -- v3 requires Atlassian Document
Format; v2 accepts the same wiki markup the CLI path renders). Its site, user
and token: jira_auth.py.

Exit codes:
    0   posted successfully (CLI or REST)
    1   usage error
    2   no Jira site, user or token (jira_auth.py; REST path only)
    3   both the CLI and the REST fallback failed
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jira_auth  # noqa: E402


def _post_via_cli(issue_key: str, body_file: str) -> bool:
    try:
        subprocess.check_call(
            ["jira", "issue", "comment", "add", issue_key, "--no-input", "--template", body_file],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _post_via_rest(issue_key: str, body_text: str, token: str) -> bool:
    req = urllib.request.Request(
        f"{jira_auth.jira_host(issue_key)}/rest/api/2/issue/{issue_key}/comment",
        data=json.dumps({"body": body_text}).encode(),
        method="POST",
        headers={**jira_auth.auth_headers(token), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
        return True
    except (urllib.error.HTTPError, urllib.error.URLError):
        return False


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: jira_comment.py <ISSUE_KEY> <BODY_FILE>", file=sys.stderr)
        return 1
    issue_key, body_file = argv

    if _post_via_cli(issue_key, body_file):
        return 0

    token = jira_auth.token()

    with open(body_file, encoding="utf-8") as f:
        body_text = f.read()
    if _post_via_rest(issue_key, body_text, token):
        return 0

    print(f"jira_comment: both the CLI and the REST fallback failed for {issue_key}", file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
