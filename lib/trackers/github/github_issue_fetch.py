#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Print one GitHub issue as plain text, with its last comments.

The scope_fetch_cmd of the `github-issues` tracker type (lib/tracker_config.py).

Usage:
    github_issue_fetch.py <TICKET_KEY> <COMMENTS>

<TICKET_KEY> is "<PREFIX>-<N>"; N is the GitHub issue number. <COMMENTS> is how many of the
latest comments to print, 0 for none. The repo is whatever `gh repo view` resolves for the
current working directory, printed to stderr: nothing here can tell that the key belongs to
that repo, so a wrong directory shows up only there and in the printed URL.

Exit codes:
    0   printed
    1   usage / argument error (including a ticket key that doesn't parse)
    3   gh CLI failure (repo resolution or issue view), an unexpected answer, or gh not installed
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gh_common import TICKET_KEY_RE, run_gh  # noqa: E402

FIELDS = "number,title,state,url,labels,body,comments"


def render(ticket_key: str, issue: dict, comments: int) -> str:
    lines = [f"{ticket_key}: {issue['title']}", f"Status: {issue['state']}", f"URL: {issue['url']}"]
    labels = ", ".join(label["name"] for label in issue["labels"])
    if labels:
        lines.append(f"Labels: {labels}")
    lines += ["", issue["body"].strip() or "(no description)"]
    shown = issue["comments"][-comments:] if comments else []
    if shown:
        lines += ["", f"--- last {len(shown)} of {len(issue['comments'])} comments ---"]
    for comment in shown:
        author = (comment["author"] or {}).get("login") or "unknown"
        lines += ["", f"{author}, {comment['createdAt']}:", comment["body"].strip()]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit():
        print("usage: github_issue_fetch.py <TICKET_KEY> <COMMENTS>", file=sys.stderr)
        return 1
    ticket_key, comments = argv[0], int(argv[1])
    match = TICKET_KEY_RE.match(ticket_key)
    if not match:
        print(f"github_issue_fetch: {ticket_key!r} is not a <PREFIX>-<N> ticket key", file=sys.stderr)
        return 1

    repo_view = run_gh(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"])
    if repo_view.returncode != 0:
        print(f"github_issue_fetch: could not resolve a repo from the current directory: {repo_view.stderr.strip()}", file=sys.stderr)
        return 3
    repo = repo_view.stdout.strip()
    print(f"github_issue_fetch: reading {repo}#{match.group(1)} (gh's default repo for the cwd)", file=sys.stderr)

    view = run_gh(["issue", "view", match.group(1), "--repo", repo, "--json", FIELDS])
    if view.returncode != 0:
        print(f"github_issue_fetch: gh issue view failed: {view.stderr.strip()}", file=sys.stderr)
        return 3
    try:
        text = render(ticket_key, json.loads(view.stdout), comments)
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"github_issue_fetch: unexpected gh issue view answer: {exc!r}", file=sys.stderr)
        return 3
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
