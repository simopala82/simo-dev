#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Create a JIRA "blocks" issue link via REST.

Used by simo-dev:task-intake's lib/split.md to record a dependency between
sub-tasks split from the same umbrella (or between a sub-task and an
already-known external blocker key), instead of leaving it stated only in
the split proposal text. The link_cmd of the `jira` tracker type
(lib/tracker_config.py).

Usage:
    jira_link.py <BLOCKED_KEY> <BLOCKER_KEY> [--dry-run] [--verbose]

Result: <BLOCKED_KEY> ends up linked as "is blocked by" <BLOCKER_KEY> --
JIRA's "Blocks" link type has an inward/outward description pair
("is blocked by" / "blocks"). In the POST /issueLink payload the field names
read backwards: inwardIssue = <BLOCKER_KEY>, outwardIssue = <BLOCKED_KEY>.
Evidence: a direct POST with inwardIssue = PROJ-1, outwardIssue = PROJ-2
produced "PROJ-2 is blocked by PROJ-1" (observed on Jira Cloud, 2026-09-29).

REST only, no `jira` CLI path: `jira issue link` has no documented
non-interactive flag (no `--no-input`, unlike `jira issue comment add`), and
a CLI prompt hanging headless automation is exactly the failure class
jira_comment.py's own REST fallback exists to route around (observed there
2026-08-25) -- untested for `link`, so this script does not risk it.

Idempotent: GETs <BLOCKED_KEY>'s existing issuelinks first; a "Blocks" link
already pointing at <BLOCKER_KEY> is a no-op, not an error. The GET view lists
only the other issue of each link. Observed on that same pair (`jira issue
view --raw`, 2026-09-29): PROJ-2's link had inwardIssue = PROJ-1 and no
outwardIssue, PROJ-1's had outwardIssue = PROJ-2. So the check matches
<BLOCKER_KEY> under inwardIssue; outwardIssue = <BLOCKER_KEY> on the blocked
issue's view would be the inverse link.

Honors DEV_FLOW_NO_JIRA=1 -> exits 0 immediately (opt-out switch, same as
jira_forward_transition.py).

Site, user and token: jira_auth.py.

Exit codes:
    0   success (link created, or already existed)
    2   argparse usage/argument error (its own default exit code), or
        no Jira site, user or token (jira_auth.py)
    3   issue not found / other REST failure
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jira_auth  # noqa: E402

LINK_TYPE = "Blocks"


def _log(msg: str, *, verbose: bool = False, force: bool = False) -> None:
    if force or verbose:
        print(f"[jira-link] {msg}", file=sys.stderr)


def _existing_link(blocked_key: str, blocker_key: str, token: str, *, verbose: bool) -> bool:
    """True if <blocked_key>'s issuelinks carry a "Blocks" link with <blocker_key> as inwardIssue."""
    url = f"{jira_auth.jira_host(blocked_key)}/rest/api/3/issue/{blocked_key}?fields=issuelinks"
    req = urllib.request.Request(url, headers=jira_auth.auth_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        _log(f"GET {blocked_key} returned HTTP {e.code}: {e.reason}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"GET {blocked_key} network error: {e.reason}", force=True)
        sys.exit(3)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        _log(f"could not parse issue JSON for {blocked_key}: {e}", force=True)
        sys.exit(3)
    links = data.get("fields", {}).get("issuelinks") or []
    for link in links:
        if link.get("type", {}).get("name") != LINK_TYPE:
            continue
        blocker = (link.get("inwardIssue") or {}).get("key")
        if blocker == blocker_key:
            _log(f"{blocked_key} already blocked by {blocker_key}", verbose=verbose)
            return True
    return False


def _create_link(blocked_key: str, blocker_key: str, token: str) -> None:
    payload = {
        "type": {"name": LINK_TYPE},
        "inwardIssue": {"key": blocker_key},
        "outwardIssue": {"key": blocked_key},
    }
    req = urllib.request.Request(
        f"{jira_auth.jira_host(blocked_key)}/rest/api/3/issueLink",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={**jira_auth.auth_headers(token), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        _log(f"POST issueLink returned HTTP {e.code}: {e.reason} -- {body}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"POST issueLink network error: {e.reason}", force=True)
        sys.exit(3)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        description='Create a JIRA "blocks" issue link.',
    )
    p.add_argument("blocked_key", help="e.g. PROJ-123 -- ends up \"is blocked by\" blocker_key")
    p.add_argument("blocker_key", help="e.g. PROJ-124")
    p.add_argument("--dry-run", action="store_true", help="check only, do not create")
    p.add_argument("--verbose", "-v", action="store_true")
    args = p.parse_args(argv)

    if os.environ.get("DEV_FLOW_NO_JIRA") == "1":
        _log("DEV_FLOW_NO_JIRA=1 -- skipping link", force=True)
        return 0

    blocked_key, blocker_key = args.blocked_key, args.blocker_key
    dry_run, verbose = args.dry_run, args.verbose

    token = jira_auth.token()

    if _existing_link(blocked_key, blocker_key, token, verbose=verbose):
        _log(f"no-op: {blocked_key} already blocked by {blocker_key}", force=True)
        return 0

    if dry_run:
        _log(f"DRY-RUN: would link {blocked_key} as blocked by {blocker_key}", force=True)
        return 0

    _create_link(blocked_key, blocker_key, token)
    _log(f"OK: {blocked_key} is now blocked by {blocker_key}", force=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
