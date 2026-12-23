#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Assign a JIRA issue to the current user via REST.

Used by simo-dev:task-intake phase 3 to take a ticket in charge once the
direction has been validated, alongside transition_cmd. The assign_cmd of the
`jira` tracker type (lib/tracker_config.py).

Usage:
    jira_assign.py <KEY> [--dry-run] [--verbose]

"Current user" is whoever jira_auth.py authenticates as ($JIRA_USER, else `jira me`) --
resolved via GET /rest/api/3/myself, never passed on the command line, so
every invocation of this script assigns to the same account regardless of
which ticket-intake session runs it.

Idempotent: GETs <KEY>'s current assignee first; already assigned to the
resolved account is a no-op, not an error.

Honors DEV_FLOW_NO_JIRA=1 -> exits 0 immediately (opt-out switch, same as
jira_forward_transition.py and jira_link.py).

Site, user and token: jira_auth.py.

Exit codes:
    0   success (assigned, or already assigned to the resolved account)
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


def _log(msg: str, *, verbose: bool = False, force: bool = False) -> None:
    if force or verbose:
        print(f"[jira-assign] {msg}", file=sys.stderr)


def _current_account_id(key: str, token: str) -> str:
    req = urllib.request.Request(f"{jira_auth.jira_host(key)}/rest/api/3/myself", headers=jira_auth.auth_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        _log(f"GET myself returned HTTP {e.code}: {e.reason}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"GET myself network error: {e.reason}", force=True)
        sys.exit(3)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        _log(f"could not parse myself JSON: {e}", force=True)
        sys.exit(3)
    return data["accountId"]


def _current_assignee(key: str, token: str) -> str | None:
    url = f"{jira_auth.jira_host(key)}/rest/api/3/issue/{key}?fields=assignee"
    req = urllib.request.Request(url, headers=jira_auth.auth_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        _log(f"GET {key} returned HTTP {e.code}: {e.reason}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"GET {key} network error: {e.reason}", force=True)
        sys.exit(3)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        _log(f"could not parse issue JSON for {key}: {e}", force=True)
        sys.exit(3)
    assignee = data.get("fields", {}).get("assignee")
    return assignee.get("accountId") if assignee else None


def _assign(key: str, account_id: str, token: str) -> None:
    payload = {"accountId": account_id}
    req = urllib.request.Request(
        f"{jira_auth.jira_host(key)}/rest/api/3/issue/{key}/assignee",
        data=json.dumps(payload).encode(),
        method="PUT",
        headers={**jira_auth.auth_headers(token), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        _log(f"PUT assignee returned HTTP {e.code}: {e.reason} -- {body}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"PUT assignee network error: {e.reason}", force=True)
        sys.exit(3)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Assign a JIRA issue to the current user.")
    p.add_argument("key", help="e.g. PROJ-123")
    p.add_argument("--dry-run", action="store_true", help="check only, do not assign")
    p.add_argument("--verbose", "-v", action="store_true")
    args = p.parse_args(argv)

    if os.environ.get("DEV_FLOW_NO_JIRA") == "1":
        _log("DEV_FLOW_NO_JIRA=1 -- skipping assign", force=True)
        return 0

    token = jira_auth.token()
    my_id = _current_account_id(args.key, token)
    current = _current_assignee(args.key, token)

    if current == my_id:
        _log(f"no-op: {args.key} already assigned to me", force=True)
        return 0

    if args.dry_run:
        _log(f"DRY-RUN: would assign {args.key} to me", force=True)
        return 0

    _assign(args.key, my_id, token)
    _log(f"OK: {args.key} is now assigned to me", force=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
