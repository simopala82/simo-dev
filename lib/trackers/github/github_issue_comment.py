#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Post one file as one GitHub issue comment.

The comment_cmd of the `github-issues` tracker type (lib/tracker_config.py):
lib/post_tracker_comment.py posts task-intake's gate comments (Direction,
Plan, What to test) through it.

Usage:
    github_issue_comment.py <TICKET_KEY> <BODY_FILE>

<TICKET_KEY> is "<PREFIX>-<N>"; N is the GitHub issue number. As in
github_issue_transition.py, the repo is whatever `gh repo view` resolves
for the current working directory (gh's own default-repo detection: a
`gh repo set-default` choice, else its remote priority), printed to stderr before
writing; the comment then targets that repo explicitly (--repo), so the
printed repo is the one written to. <BODY_FILE> is UTF-8 Markdown, passed
with --body-file (never a positional body).

Exit codes:
    0   posted
    1   usage / argument error (including a ticket key that doesn't parse)
    3   gh CLI failure (repo resolution or issue comment) or gh not installed
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gh_common import TICKET_KEY_RE, run_gh  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {sys.argv[0]} <TICKET_KEY> <BODY_FILE>", file=sys.stderr)
        return 1

    ticket_key, body_file = argv
    match = TICKET_KEY_RE.match(ticket_key)
    if not match:
        print(f"github_issue_comment: {ticket_key!r} is not a <PREFIX>-<N> ticket key", file=sys.stderr)
        return 1
    issue_number = match.group(1)

    repo_view = run_gh(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"])
    if repo_view.returncode != 0:
        print(f"github_issue_comment: could not resolve a repo from the current directory: {repo_view.stderr.strip()}", file=sys.stderr)
        return 3
    resolved_repo = repo_view.stdout.strip()
    print(f"github_issue_comment: commenting on {resolved_repo}#{issue_number} (gh's default repo for the cwd)", file=sys.stderr)

    comment = run_gh(["issue", "comment", issue_number, "--repo", resolved_repo, "--body-file", body_file])
    if comment.returncode != 0:
        print(f"github_issue_comment: gh issue comment failed: {comment.stderr.strip()}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
