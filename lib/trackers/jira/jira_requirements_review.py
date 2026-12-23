#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Append a draft Requirements / Acceptance Criteria block to a ticket's description.

The requirements_review_cmd of the `jira` tracker type (lib/tracker_config.py).

Usage:
    jira_requirements_review.py <ISSUE_KEY> <BODY_FILE> [--replace]

<BODY_FILE> is UTF-8 plain text: lines prefixed with "- " become bullets in a
bulletList; any other non-blank lines become plain paragraphs instead.

Non-destructive: fetches the current description ADF (REST v3) and appends a
fresh block under a new heading -- the author's original text above the
marker is never touched. A prior block opened by a heading containing MARKER
(e.g. written by an earlier intake of the same ticket) is refused by default:
exit 4, description left untouched. Only with --replace is that prior block,
and everything after it, dropped before the fresh block is appended.

Known limitation: the fetch-then-PUT round trip has no optimistic-concurrency
check. An edit landing on the description between the GET and the PUT (a
human editing the ticket, or another automated writer touching the same
field around the same time) is silently overwritten.

REST only. Site, user and token: jira_auth.py.

Exit codes:
    0   appended successfully
    1   usage error
    2   no Jira site, user or token (jira_auth.py)
    3   fetch or PUT failed
    4   prior requirements block present and --replace not given; description untouched
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jira_auth  # noqa: E402

MARKER = "simo-dev:requirements-review"


def _headers(token: str) -> dict:
    return {**jira_auth.auth_headers(token), "Content-Type": "application/json"}


def _fetch_description(issue_key: str, token: str) -> dict | None:
    req = urllib.request.Request(
        f"{jira_auth.jira_host(issue_key)}/rest/api/3/issue/{issue_key}?fields=description",
        headers=_headers(token),
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
    except (urllib.error.HTTPError, urllib.error.URLError):
        return None
    desc = data.get("fields", {}).get("description")
    if not desc or desc.get("type") != "doc":
        return {"type": "doc", "version": 1, "content": []}
    return desc


def _drop_prior_block(content: list) -> list:
    for i, node in enumerate(content):
        if node.get("type") == "heading":
            text = "".join(t.get("text", "") for t in node.get("content", []))
            if MARKER in text:
                return content[:i]
    return content


def _build_block(body_text: str) -> list:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    heading = {
        "type": "heading",
        "attrs": {"level": 4},
        "content": [{"type": "text", "text": f"Draft Requirements / Acceptance Criteria ({MARKER} — {timestamp})"}],
    }
    nodes: list = [heading]
    bullet_items: list = []

    def flush_bullets():
        if bullet_items:
            nodes.append({"type": "bulletList", "content": bullet_items[:]})
            bullet_items.clear()

    for line in body_text.splitlines():
        if line.startswith("- ") and line[2:].strip():
            bullet_items.append(
                {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": line[2:].strip()}]}]}
            )
        elif line.strip():
            flush_bullets()
            nodes.append({"type": "paragraph", "content": [{"type": "text", "text": line.strip()}]})
    flush_bullets()
    return nodes


def _put_description(issue_key: str, description: dict, token: str) -> bool:
    req = urllib.request.Request(
        f"{jira_auth.jira_host(issue_key)}/rest/api/3/issue/{issue_key}",
        data=json.dumps({"fields": {"description": description}}).encode(),
        method="PUT",
        headers=_headers(token),
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
        return True
    except (urllib.error.HTTPError, urllib.error.URLError):
        return False


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3) or (len(argv) == 3 and argv[2] != "--replace"):
        print("usage: jira_requirements_review.py <ISSUE_KEY> <BODY_FILE> [--replace]", file=sys.stderr)
        return 1
    issue_key, body_file = argv[0], argv[1]
    replace = len(argv) == 3

    token = jira_auth.token()

    description = _fetch_description(issue_key, token)
    if description is None:
        print(f"jira_requirements_review: failed to fetch description for {issue_key}", file=sys.stderr)
        return 3

    with open(body_file, encoding="utf-8") as f:
        body_text = f.read()

    original = description.get("content", [])
    content = _drop_prior_block(original)
    if len(content) != len(original) and not replace:
        print(
            f"jira_requirements_review: {issue_key} already has a prior requirements block ({MARKER}); "
            f"not replaced (pass --replace to overwrite)",
            file=sys.stderr,
        )
        return 4
    description["content"] = content + _build_block(body_text)

    if not _put_description(issue_key, description, token):
        print(f"jira_requirements_review: failed to update description for {issue_key}", file=sys.stderr)
        return 3

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
