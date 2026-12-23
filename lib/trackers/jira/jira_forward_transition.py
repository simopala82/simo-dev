#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Forward-only, idempotent JIRA state transition helper.

The transition_cmd of the `jira` tracker type (lib/tracker_config.py): walks a
ticket through the workflow without ever moving it backward.

Usage:
    jira_forward_transition.py <ISSUE_KEY> <TARGET_STATE> [--dry-run] [--leaf-only] [--sync-parent] [--clear-blocked] [--verbose]

--sync-parent: after handling <ISSUE_KEY> normally, if it has a Jira parent, also sync
that parent forward-only to the minimum-advanced state among ITS sub-tasks, floored at
In Progress once any child has started: mixed children (some started, some not), or all
started with a lateral minimum (Reopened/CR Fixes, Blocked/Paused) (see _sync_parent). Only
fires when the primary transition/no-op succeeded (rc 0), so a Blocked leaf (rc 8) skips the
parent sync like any other non-zero rc. Orthogonal to --leaf-only, which only refuses
transitioning an umbrella <ISSUE_KEY> directly.

Honors DEV_FLOW_NO_JIRA=1 → exits 0 immediately (opt-out switch).

Workflow order: `states` in the prefix's tracker.json entry, else STATE_ORDER below.

Blocked flag: some workflows forbid status changes while a field is set.
Name that field in `blocked_field` (and the fields holding the reason in
`blocked_reason_fields`); without it no ticket counts as Blocked. A ticket is
Blocked when the field has any value, and unblocking means nulling it. The
helper unblocks only with --clear-blocked: it then clears the flag (plus the
reason fields) via REST PUT before transitioning, and even when the ticket
is already at/past the target (re-starting work on a blocked In Progress
ticket must unblock it). Without --clear-blocked a Blocked ticket gets
no PUT and no transition: the script prints a `BLOCKED:` stderr line naming
the reason(s) and exits 8 — also when already at/past the target and
under --dry-run. --clear-blocked also applies to the --sync-parent parent
walk. A ticket in a TERMINAL_STATES state is never unblocked nor reported
Blocked (no PUT, --dry-run included).
--dry-run reports the planned unblock without executing; PUT failure →
exit 3. Not to be confused with the "Blocked/Paused" *status* in
STATE_ORDER, which is unrelated.

--dry-run plans at most ONE hop: live transitions reflect the ticket's real
state, so further hops are unknowable without executing. If the first hop
does not reach the target, the partial plan is printed with a
"(first hop only ...)" note and the script exits 0.

Auth: the `jira` CLI uses its own config; REST calls take site, user and token from jira_auth.py.

Exit codes:
    0   success or no-op (already at or past target, already terminal (Closed), or DEV_FLOW_NO_JIRA=1)
    1   usage / argument error
    2   no Jira site, user or token (jira_auth.py)
    3   issue not found / jira CLI failure
    4   no path from current to target through available transitions
    5   final state mismatch after executing hops
    6   --leaf-only and the key is an umbrella (has sub-tasks)
    7   --sync-parent: all the parent's sub-tasks are at/past Done (Closed ones aside; any other
        state outside STATE_ORDER suppresses this with a stderr hint, rc 0) — parent left untouched,
        the caller verifies the umbrella as a whole, then must confirm with the user and close it
    8   <ISSUE_KEY> (or, with --sync-parent, its parent) is flagged Blocked and
        --clear-blocked was not passed — that ticket is left untouched (no unblock, no transition)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jira_auth  # noqa: E402

BLOCKED_EXIT = 8

# Default forward order, for a workflow that names its states in one of these ways; any other one
# sets `states` in tracker.json. Each entry is a tuple of synonymous display names, since projects
# label the same position differently. The dev flow only ever walks left-to-right through this list.
# Names are matched normalized (see _norm), so "CodeReview" / "Code Review" resolve to the same
# entry without needing an explicit alias. "Closed" (typically a dropped ticket) is deliberately
# absent: destinations not in this list are never picked by _pick_next_transition. As a *current*
# state it is handled by TERMINAL_STATES below (clean no-op).
STATE_ORDER: list[tuple[str, ...]] = [
    ("Backlog", "Backlog to review"),
    ("Refinement",),
    ("Open", "Open backlog", "To Do", "Selected for Development"),
    ("Reopened/CR Fixes",),
    ("Blocked/Paused",),
    ("In Progress",),
    ("Code Review", "In Review"),
    ("Ready for Testing", "Waiting for Testing"),
    ("Testing",),
    ("Tested",),
    ("Ready for Deploy",),
    ("Resolved", "Done"),
]

# Terminal states: for any valid target, a ticket already here is a clean no-op (rc 0), never
# a transition. Kept out of STATE_ORDER so no code ever picks one as a destination.
TERMINAL_STATES: tuple[str, ...] = ("Closed",)

# First STATE_ORDER slot that means "work has started": Reopened/CR Fixes and Blocked/Paused sit
# below In Progress but are normally reached from a started ticket (a workflow that allows
# them from To Do makes such a ticket count as started: conservative, never falsely ready).
# Used by the --sync-parent cap.
STARTED_STATE = "Reopened/CR Fixes"

CALIBRATE = "A workflow with other state names: set `states` for the prefix (tracker_config.py)."


def _norm(s: str) -> str:
    """Normalize a state/transition name for comparison.

    Collapses whitespace, slashes, hyphens, underscores, and lowercases.
    Lets "CodeReview" / "Code Review" / "CODEREVIEW" all match.
    """
    return re.sub(r"[\s/_\-]+", "", s).lower()


def _state_order(issue_key: str) -> list[tuple[str, ...]]:
    """The prefix's `states`, else STATE_ORDER."""
    configured = jira_auth.settings(issue_key).get("states")
    return [tuple(names) for names in configured] if configured else STATE_ORDER


def _norm_index(name: str, order: list[tuple[str, ...]]) -> int:
    """Return the index of a state name in `order`, or -1 if unknown."""
    target = _norm(name)
    for i, names in enumerate(order):
        if any(_norm(s) == target for s in names):
            return i
    return -1


def _known_names(order: list[tuple[str, ...]]) -> list[str]:
    """Flatten `order` for human-readable error messages."""
    return [s for group in order for s in group]


def _log(msg: str, *, verbose: bool = False, force: bool = False) -> None:
    if force or verbose:
        print(f"[jira-fwd] {msg}", file=sys.stderr)


def _check_jira_cli() -> None:
    if not shutil.which("jira"):
        _log("`jira` CLI not found in PATH. Install jira-cli.", force=True)
        sys.exit(3)


def _read_fields(issue_key: str, *, verbose: bool) -> dict:
    """Read the issue's fields dict via `jira issue view --raw`."""
    try:
        out = subprocess.check_output(
            ["jira", "issue", "view", issue_key, "--raw"],
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or b"").decode().strip()
        _log(f"jira issue view {issue_key} failed: {stderr}", force=True)
        sys.exit(3)
    try:
        data = json.loads(out)
    except json.JSONDecodeError as e:
        _log(f"could not parse jira --raw JSON: {e}", force=True)
        sys.exit(3)
    return data.get("fields", {})


def _state_from_fields(fields: dict, issue_key: str, *, verbose: bool) -> str:
    state = fields.get("status", {}).get("name")
    if not state:
        _log(f"no fields.status.name in response for {issue_key}", force=True)
        sys.exit(3)
    _log(f"current state of {issue_key}: {state!r}", verbose=verbose)
    return state


def _read_state(issue_key: str, *, verbose: bool) -> str:
    """Read the current status name via `jira issue view --raw`."""
    return _state_from_fields(
        _read_fields(issue_key, verbose=verbose), issue_key, verbose=verbose
    )


def _list_transitions(issue_key: str, token: str, *, verbose: bool) -> list[dict]:
    """GET /rest/api/3/issue/<KEY>/transitions → list of transition dicts."""
    url = f"{jira_auth.jira_host(issue_key)}/rest/api/3/issue/{issue_key}/transitions"
    req = urllib.request.Request(url, headers=jira_auth.auth_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        _log(f"GET /transitions returned HTTP {e.code}: {e.reason}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"GET /transitions network error: {e.reason}", force=True)
        sys.exit(3)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        _log(f"could not parse /transitions JSON: {e}", force=True)
        sys.exit(3)
    transitions = data.get("transitions", [])
    if verbose:
        names = [(t.get("name"), t.get("to", {}).get("name")) for t in transitions]
        _log(f"available transitions: {names}", verbose=True)
    return transitions


def _pick_next_transition(
    transitions: list[dict],
    current_idx: int,
    target_idx: int,
    order: list[tuple[str, ...]],
) -> dict | None:
    """Pick the transition that lands closest to the target without overshoot.

    Strategy: among transitions whose destination is strictly ahead of current
    and at most equal to target, pick the one with the highest forward index.
    Falls back to None if nothing valid is available (caller errors out).
    """
    best: tuple[int, dict] | None = None
    for t in transitions:
        dest = t.get("to", {}).get("name", "")
        dest_idx = _norm_index(dest, order)
        if dest_idx <= current_idx or dest_idx > target_idx:
            continue
        if best is None or dest_idx > best[0]:
            best = (dest_idx, t)
    return best[1] if best else None


def _execute_transition(issue_key: str, transition_name: str, *, verbose: bool) -> None:
    """`jira issue move <KEY> "<transition_name>"` — accepts the transition name."""
    cmd = ["jira", "issue", "move", issue_key, transition_name]
    _log(f"executing: {' '.join(cmd)}", verbose=verbose)
    try:
        subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or b"").decode().strip()
        _log(f"transition '{transition_name}' failed: {stderr}", force=True)
        sys.exit(3)


def _put_issue_fields(issue_key: str, fields_payload: dict, token: str) -> None:
    """PUT /rest/api/3/issue/<KEY> with a fields payload. Expects HTTP 204."""
    req = urllib.request.Request(
        f"{jira_auth.jira_host(issue_key)}/rest/api/3/issue/{issue_key}",
        data=json.dumps({"fields": fields_payload}).encode(),
        method="PUT",
        headers={**jira_auth.auth_headers(token), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            pass
    except urllib.error.HTTPError as e:
        _log(f"PUT /issue/{issue_key} returned HTTP {e.code}: {e.reason}", force=True)
        sys.exit(3)
    except urllib.error.URLError as e:
        _log(f"PUT /issue/{issue_key} network error: {e.reason}", force=True)
        sys.exit(3)


def _blocked_fields(issue_key: str) -> tuple[str | None, list[str]]:
    """The prefix's (blocked_field, blocked_reason_fields)."""
    settings = jira_auth.settings(issue_key)
    return settings.get("blocked_field"), settings.get("blocked_reason_fields") or []


def _is_blocked(issue_key: str, fields: dict) -> bool:
    """True when the prefix's `blocked_field` has a value (see the module docstring)."""
    flag, _ = _blocked_fields(issue_key)
    return bool(flag and fields.get(flag))


def _blocked_reason(issue_key: str, fields: dict) -> str:
    """Human-readable Blocked Reason(s): select values, one or a list, or plain text."""
    values = []
    for f in _blocked_fields(issue_key)[1]:
        raw = fields.get(f)
        for item in raw if isinstance(raw, list) else [raw]:
            value = item.get("value") if isinstance(item, dict) else item
            if isinstance(value, str) and value:
                values.append(value)
    return ", ".join(values) or "no reason set"


def _clear_blocked_flag(issue_key: str, fields: dict, *, dry_run: bool) -> None:
    """Null the Blocked flag and its reason fields so the ticket can change status.

    Such a field can be absent from editmeta while a direct REST PUT still works (observed).
    """
    if not _is_blocked(issue_key, fields):
        return
    flag, reasons = _blocked_fields(issue_key)
    payload = {f: None for f in [flag, *reasons]}
    if dry_run:
        _log(
            f"DRY-RUN: would clear Blocked flag on {issue_key} "
            f"({', '.join(payload)} → null)",
            force=True,
        )
        return
    _put_issue_fields(issue_key, payload, jira_auth.token())
    _log(f"cleared Blocked flag on {issue_key} ({', '.join(payload)} → null)", force=True)


def _child_states(fields: dict) -> list[tuple[str, str]]:
    """[(key, status_name), ...] for each sub-task in `fields.subtasks` (empty for a leaf).

    `jira issue view --raw` already embeds each sub-task's own status in this field, so
    reading it costs no extra JIRA call.
    """
    return [
        (s.get("key", ""), s.get("fields", {}).get("status", {}).get("name", ""))
        for s in (fields.get("subtasks") or [])
    ]


def _transition_to(
    issue_key: str,
    target_state: str,
    *,
    dry_run: bool,
    verbose: bool,
    fields: dict | None = None,
    clear_blocked: bool = False,
) -> int:
    """Walk `issue_key` forward to `target_state`, one hop at a time. No `--leaf-only` check
    here — that only applies to the top-level call in `main`, never to a `--sync-parent` walk.

    `fields` lets a caller that already read `issue_key`'s fields (e.g. `main`'s `--leaf-only`
    check) pass them in instead of triggering a second `jira issue view` for the same key.
    """
    order = _state_order(issue_key)
    target_idx = _norm_index(target_state, order)
    if target_idx < 0:
        _log(
            f"target state {target_state!r} not in the known states: {_known_names(order)}. {CALIBRATE}",
            force=True,
        )
        return 1

    if fields is None:
        fields = _read_fields(issue_key, verbose=verbose)
    current = _state_from_fields(fields, issue_key, verbose=verbose)
    if any(_norm(s) == _norm(current) for s in TERMINAL_STATES):
        _log(f"no-op: {issue_key} already terminal (current: {current!r})", force=True)
        return 0
    current_idx = _norm_index(current, order)
    if current_idx < 0:
        _log(
            f"current state {current!r} not in the known states: {_known_names(order)}. {CALIBRATE}",
            force=True,
        )
        return 1

    # Checked before the no-op return too: a blocked ticket already at/past the target is
    # still reported (and, with clear_blocked, still unblocked).
    if _is_blocked(issue_key, fields):
        if not clear_blocked:
            _log(
                f"BLOCKED: {issue_key} is flagged Blocked ({_blocked_reason(issue_key, fields)}) — left "
                f"untouched (no unblock, no transition); unblock it by hand, or re-run with "
                f"--clear-blocked",
                force=True,
            )
            return BLOCKED_EXIT
        _clear_blocked_flag(issue_key, fields, dry_run=dry_run)

    if current_idx >= target_idx:
        _log(
            f"no-op: {issue_key} already at or past {target_state!r} "
            f"(current: {current!r})",
            force=True,
        )
        return 0

    token = jira_auth.token()
    hops_planned: list[str] = []
    safety = 8
    while current_idx < target_idx and safety > 0:
        safety -= 1
        transitions = _list_transitions(issue_key, token, verbose=verbose)
        chosen = _pick_next_transition(transitions, current_idx, target_idx, order)
        if chosen is None:
            available = [
                f"{t.get('name')!r} → {t.get('to', {}).get('name')!r}"
                for t in transitions
            ]
            _log(
                f"no forward transition from {current!r} toward "
                f"{target_state!r}. Available: {available}",
                force=True,
            )
            return 4
        t_name = chosen.get("name", "")
        t_dest = chosen.get("to", {}).get("name", "")
        hops_planned.append(f"{current!r} --[{t_name}]--> {t_dest!r}")
        if dry_run:
            current_idx = _norm_index(t_dest, order)
            current = t_dest
            if current_idx < target_idx:
                _log(
                    f"DRY-RUN plan (first hop only — further hops unknowable "
                    f"without executing): {hops_planned}",
                    force=True,
                )
                return 0
            continue
        _execute_transition(issue_key, t_name, verbose=verbose)
        current = _read_state(issue_key, verbose=verbose)
        current_idx = _norm_index(current, order)
        if current_idx < 0:
            _log(
                f"post-transition state {current!r} not in the known states. {CALIBRATE}",
                force=True,
            )
            return 5

    if dry_run:
        _log(f"DRY-RUN plan: {hops_planned}", force=True)
        return 0

    if current_idx < target_idx:
        _log(
            f"hop budget exhausted before reaching {target_state!r} "
            f"(stuck at {current!r}). Hops done: {hops_planned}",
            force=True,
        )
        return 5

    _log(f"OK: {issue_key} now at {current!r}. Hops: {hops_planned}", force=True)
    return 0


def _sync_parent(parent_key: str, *, dry_run: bool, verbose: bool, clear_blocked: bool = False) -> int:
    """Sync `parent_key` forward-only to the minimum-advanced state among its sub-tasks.

    One child still `In Progress` -> parent `In Progress`; every child at `Testing` ->
    parent `Testing`. Mixed children (some at/past STARTED_STATE, some below it) cap the
    parent at `In Progress` instead of the pure minimum: the umbrella is being worked on even
    though one sibling has not started. The same floor applies when every child has started
    but the minimum is a lateral slot (`Reopened/CR Fixes`, `Blocked/Paused`): the forward
    walk never lands on those, so the pure minimum would end in rc 4. Every child at/past
    `Done` is deliberately NOT auto-applied here: an umbrella needs a whole-feature
    verification before it can close, so this prints a prompt and returns 7, and the *caller*
    gates the close with the user instead of this script transitioning to `Done` on its own.

    A child whose state is not a known one (e.g. "Closed", deliberately left out of
    STATE_ORDER, see the comment above it) is excluded from the aggregate rather than aborting the sync —
    a dropped/wontfix sub-task should not block its siblings' progress from reaching the
    parent. All children excluded -> nothing left to sync, return 0. Every known child at/past
    `Done` plus an excluded child that is not Closed -> no rc 7 (the unknown one may still be in
    work): a stderr hint, return 0. A `Closed` parent
    itself is a terminal no-op in _transition_to (TERMINAL_STATES).
    """
    fields = _read_fields(parent_key, verbose=verbose)
    children = _child_states(fields)
    if not children:
        _log(f"{parent_key} has no sub-tasks — nothing to sync", force=True)
        return 0

    order = _state_order(parent_key)
    done_idx = _norm_index("Done", order)
    if done_idx < 0:
        _log(f'sync-parent: {parent_key} left untouched, its configured `states` have no "Done"', force=True)
        return 1
    idxs = []
    unknown = []
    for key, name in children:
        idx = _norm_index(name, order)
        if idx < 0:
            unknown.append((key, name))
            continue
        idxs.append(idx)

    if unknown:
        _log(
            f"sync-parent: {parent_key} sub-task(s) in an unknown state, excluded from the "
            f"aggregate (expected for a dropped/closed one): {unknown}. {CALIBRATE}",
            force=True,
        )

    if not idxs:
        _log(f"{parent_key} has no sub-task left with a known state — nothing to sync", force=True)
        return 0

    min_idx = min(idxs)
    unknown_open = [(k, n) for k, n in unknown if not any(_norm(s) == _norm(n) for s in TERMINAL_STATES)]
    if min_idx >= done_idx and unknown_open:
        _log(
            f"sync-parent: every known sub-task of {parent_key} is at/past Done, but {unknown_open} "
            f"have an unknown state and may still be in work — no close prompt. {CALIBRATE}",
            force=True,
        )
        return 0
    if min_idx >= done_idx:
        _log(
            f"all sub-tasks of {parent_key} are at/past Done ({children}) — verify the "
            f"umbrella as a whole, then confirm with the user and close it (transition it to "
            f"Done without --leaf-only); never closed automatically",
            force=True,
        )
        return 7

    in_progress_idx = _norm_index("In Progress", order)
    started_idx = _norm_index(STARTED_STATE, order)
    if started_idx < 0:  # a configured order without that lateral state
        started_idx = in_progress_idx
    target_idx = max(min_idx, in_progress_idx) if max(idxs) >= started_idx else min_idx
    target_name = order[target_idx][0]
    _log(f"sync-parent: {parent_key} -> {target_name!r} (children: {children})", verbose=verbose)
    return _transition_to(
        parent_key, target_name, dry_run=dry_run, verbose=verbose, fields=fields, clear_blocked=clear_blocked
    )


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        description="Forward-only idempotent JIRA state transition.",
    )
    p.add_argument("issue_key", help="e.g. PROJ-123")
    p.add_argument("target_state", help='e.g. "In Progress"')
    p.add_argument("--dry-run", action="store_true", help="plan hops, do not execute")
    p.add_argument(
        "--leaf-only",
        action="store_true",
        help="refuse (exit 6) when the key is an umbrella, i.e. has sub-tasks",
    )
    p.add_argument(
        "--sync-parent",
        action="store_true",
        help="after handling issue_key, also sync its Jira parent (if any) to the "
        "minimum-advanced state among ITS sub-tasks, floored at In Progress once any of them has "
        "started (mixed children, or a lateral minimum) — see _sync_parent",
    )
    p.add_argument(
        "--clear-blocked",
        action="store_true",
        help="clear a Blocked flag (plus its reason fields) before transitioning; "
        "without it a Blocked ticket is left untouched and the script exits 8",
    )
    p.add_argument("--verbose", "-v", action="store_true")
    args = p.parse_args(argv)

    if os.environ.get("DEV_FLOW_NO_JIRA") == "1":
        _log("DEV_FLOW_NO_JIRA=1 — skipping transition", force=True)
        return 0

    _check_jira_cli()

    fields = _read_fields(args.issue_key, verbose=args.verbose)

    if args.leaf_only and (subtasks := [s.get("key", "") for s in (fields.get("subtasks") or [])]):
        _log(
            f"refusing: {args.issue_key} is an umbrella (sub-tasks: {', '.join(subtasks)}) "
            f"— advance the sub-task matching the branch instead",
            force=True,
        )
        return 6

    rc = _transition_to(
        args.issue_key,
        args.target_state,
        dry_run=args.dry_run,
        verbose=args.verbose,
        fields=fields,
        clear_blocked=args.clear_blocked,
    )

    if args.sync_parent and rc == 0:
        parent_key = fields.get("parent", {}).get("key", "")
        if parent_key:
            rc = _sync_parent(
                parent_key, dry_run=args.dry_run, verbose=args.verbose, clear_blocked=args.clear_blocked
            )
        else:
            _log(f"{args.issue_key} has no parent — nothing to sync", verbose=args.verbose)

    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
