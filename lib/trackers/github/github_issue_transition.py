#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Move a GitHub issue to a target state.

The transition_cmd of the `github-issues` tracker type (lib/tracker_config.py).
GitHub issues have no rich workflow to walk forward through -- there is only
open/closed plus labels -- so there is no hop-by-hop state machine here.
It recognizes exactly two target states:
"In Progress" (label + self-assignment) and "Closed" (gh issue close, then
best-effort removal of the in-progress label). Every other target state is
a no-op.

Before closing, the Closed path finds the just-merged PR: the merged same-repo
PR with the latest mergedAt among those that cross-reference the issue or
carry the ticket key in their title or head branch (searched among the 50
most recently updated merged PRs, not GitHub's search index, which lags right
after a merge). If that PR mentions the issue without a closing keyword (a
deliberate "Refs #N" on an issue reused across phases: the PR's
closingIssuesReferences does not list it), the issue is left open -- a no-op,
exit 0, with only a stderr line. No such PR, a closing keyword, or a PR that
only carries the key (e.g. a later phase) -> close. An issue that is already
closed skips "gh issue close" and only gets the cleanup below. willCloseTarget
is not used: it was observed false on merged "Fixes #N" PRs. Known limits
(an observed list, not a closed one), each leaving the issue open: a
"Closes #N" PR merged into a non-default branch (GitHub links closing
keywords only toward the default branch); a just-merged PR with neither "#N"
nor the key, which leaves an older Refs PR as the latest one; a "#N" mention
in a comment on the just-merged PR, which cross-references the issue like a
body "Refs #N" does; a PR closing more than 25 issues, past the 25th
(closingIssuesReferences(first: 25)). The guard applies to every "<KEY>
Closed" call, manual ones too, and has no override: close such an issue with
"gh issue close".

After "In Progress"'s label/assignee action, or the Closed path's close (or
the already-closed skip), the script also makes
a best-effort attempt to move the issue's linked GitHub Project (ProjectV2)
item(s) to a matching Status option -- "In Progress" for the In Progress
state, "Done" for Closed. The Status field name and option names are
hardcoded, not configured per-repo. An issue not linked to any project, a
project without a matching Status field/option, or a gh failure (e.g. a
token missing the "project" scope) are all silent no-ops that never affect
this script's own exit code.

Usage:
    github_issue_transition.py <TICKET_KEY> <TARGET_STATE> [--leaf-only] [--sync-parent] [--clear-blocked]

Trailing --leaf-only, --sync-parent and --clear-blocked are accepted and
discarded, in any combination and order -- task-intake's callers append some
of them (phase 3: --sync-parent alone; lib/mr_create.py (CODEREVIEW_FLAGS) and
phase 11: --leaf-only --sync-parent --clear-blocked together), but
this script does not look at sub-issues and GitHub has no Blocked flag to clear,
so there is nothing for any of them to gate.

<TICKET_KEY> is "<PREFIX>-<N>" (e.g. "UP-5"); N is the bare GitHub issue
number. The repo is never read from a prefix->repo table -- it is always
whatever repo `gh` resolves for the current working directory (a
`gh repo set-default` choice, else its remote priority, where `upstream` and
`github` come before `origin`; see the "gh repo view" call below), so this script works
unmodified in every repo that registers a prefix for it in
~/.claude/simo-dev/tracker.json.

Honors DEV_FLOW_NO_TRACKER=1 -> exits 0 immediately (opt-out switch, same
convention as the rest of the canonical flow).

No static prefix->repo table means this script cannot itself verify a ticket
key's prefix belongs to the repo `gh` resolves from cwd -- it trusts the
caller's cwd, the same trust task-intake's own worktree handling already
depends on. As a partial safety net it always prints the resolved repo to
stderr before writing, so a wrong-cwd invocation is visible immediately
instead of silently landing on the wrong project.

Exit codes:
    0   success, no-op target state, or DEV_FLOW_NO_TRACKER=1 (the Closed path's
        label-removal gh call, and the GitHub Project Status sync described
        above, are both best-effort -- their failures are logged, not fatal)
    1   usage / argument error (including a ticket key that doesn't parse)
    3   gh CLI failure (repo resolution, the In Progress path's issue edit, the
        Closed path's close-guard query -- nothing is closed then -- or issue
        close) or gh not installed
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gh_common import REPO_URL_ARGS, TICKET_KEY_RE, run_gh, target_repo  # noqa: E402

IN_PROGRESS_LABEL = "in-progress"
PROJECT_STATUS_FIELD = "Status"
PROJECT_STATUS_OPTION_BY_TARGET_STATE = {
    "In Progress": "In Progress",
    "Closed": "Done",
}
PROJECT_ITEMS_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      projectItems(first: 10) {
        nodes {
          id
          project {
            id
            number
            title
            owner {
              ... on Organization { login }
              ... on User { login }
            }
          }
        }
      }
    }
  }
}
"""

CLOSE_CONTEXT_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      state
      timelineItems(last: 100, itemTypes: [CROSS_REFERENCED_EVENT]) {
        nodes {
          ... on CrossReferencedEvent {
            isCrossRepository
            source {
              ... on PullRequest {
                number
                merged
                mergedAt
                closingIssuesReferences(first: 25) {
                  nodes { number repository { nameWithOwner } }
                }
              }
            }
          }
        }
      }
    }
    pullRequests(states: MERGED, orderBy: {field: UPDATED_AT, direction: DESC}, first: 50) {
      nodes { number title headRefName mergedAt }
    }
  }
}
"""


def fetch_issue_close_context(resolved_repo: str, issue_number: str, ticket_key: str) -> tuple[str, dict | None] | None:
    """Return (issue state, just-merged PR or None), or None on any failure.

    The just-merged PR is the one with the max mergedAt among merged same-repo PRs that
    cross-reference the issue or carry ticket_key in their title or head branch, as
    {"number": int, "refs_only": bool} -- refs_only when it cross-references the issue but its
    closingIssuesReferences does not list it (willCloseTarget was observed false on merged closing PRs).
    """
    owner, _, repo_name = resolved_repo.partition("/")
    query = run_gh(
        [
            "api", "graphql",
            "-f", f"query={CLOSE_CONTEXT_QUERY}",
            "-F", f"owner={owner}",
            "-F", f"repo={repo_name}",
            "-F", f"number={issue_number}",
        ]
    )
    if query.returncode != 0:
        print(f"github_issue_transition: close guard query failed: {query.stderr.strip()}", file=sys.stderr)
        return None
    try:
        data = json.loads(query.stdout)["data"]
        state = data["repository"]["issue"]["state"]
        timeline = data["repository"]["issue"]["timelineItems"]["nodes"] or []
        recent = data["repository"]["pullRequests"]["nodes"] or []
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"github_issue_transition: unexpected close guard response: {exc}", file=sys.stderr)
        return None

    merged_at: dict[int, str] = {}
    closes: dict[int, bool] = {}
    for node in timeline:
        source = node.get("source") if isinstance(node, dict) else None
        if not isinstance(source, dict) or not source.get("merged") or not source.get("mergedAt"):
            continue
        if node.get("isCrossRepository"):
            continue
        number = source["number"]
        merged_at[number] = source["mergedAt"]
        closing = (source.get("closingIssuesReferences") or {}).get("nodes") or []
        closes[number] = any(
            isinstance(ref, dict)
            and ref.get("number") == int(issue_number)
            and ((ref.get("repository") or {}).get("nameWithOwner") or "").lower() == resolved_repo.lower()
            for ref in closing
        )

    key_re = re.compile(rf"(?<![A-Za-z0-9]){re.escape(ticket_key)}(?![0-9])", re.IGNORECASE)
    for node in recent:
        if not isinstance(node, dict) or not node.get("mergedAt"):
            continue
        if key_re.search(node.get("title") or "") or key_re.search(node.get("headRefName") or ""):
            merged_at.setdefault(node["number"], node["mergedAt"])

    if not merged_at:
        return state, None
    latest = max(merged_at, key=merged_at.get)
    return state, {"number": latest, "refs_only": latest in closes and not closes[latest]}


def sync_project_status(resolved_repo: str, issue_number: str, target_state: str) -> None:
    """Best-effort: move the issue's linked GitHub Project item(s) to the Status
    option matching target_state. Never raises and never affects the caller's
    exit code -- every failure below is logged to stderr and swallowed.
    """
    # target_state is guaranteed to be "In Progress" or "Closed" here -- main() already
    # returns before calling this function for any other value.
    option_name = PROJECT_STATUS_OPTION_BY_TARGET_STATE[target_state]

    owner, _, repo_name = resolved_repo.partition("/")
    if not repo_name:
        print(
            f"github_issue_transition: project-status sync skipped (continuing -- "
            f"could not split {resolved_repo!r} into owner/repo)",
            file=sys.stderr,
        )
        return

    query = run_gh(
        [
            "api", "graphql",
            "-f", f"query={PROJECT_ITEMS_QUERY}",
            "-F", f"owner={owner}",
            "-F", f"repo={repo_name}",
            "-F", f"number={issue_number}",
        ]
    )
    if query.returncode != 0:
        print(
            f"github_issue_transition: project-status sync skipped (continuing -- "
            f"gh api graphql failed): {query.stderr.strip()}",
            file=sys.stderr,
        )
        return

    try:
        nodes = json.loads(query.stdout)["data"]["repository"]["issue"]["projectItems"]["nodes"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        print(
            f"github_issue_transition: project-status sync skipped (continuing -- "
            f"unexpected gh api graphql response: {exc})",
            file=sys.stderr,
        )
        return

    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        item_id = node.get("id")
        project = node.get("project") or {}
        project_id = project.get("id")
        project_number = project.get("number")
        project_owner = (project.get("owner") or {}).get("login")
        if not item_id or not project_id or project_number is None or not project_owner:
            continue
        try:
            _sync_one_project_item(project_owner, project_id, project_number, item_id, option_name)
        except Exception as exc:  # noqa: BLE001 -- best-effort sync must never raise
            print(
                f"github_issue_transition: project-status sync failed unexpectedly for "
                f"project {project_number} (continuing -- {exc})",
                file=sys.stderr,
            )


def _sync_one_project_item(
    owner: str, project_id: str, project_number: int, item_id: str, option_name: str
) -> None:
    field_list = run_gh(["project", "field-list", str(project_number), "--owner", owner, "--format", "json"])
    if field_list.returncode != 0:
        print(
            f"github_issue_transition: project-status sync skipped for project {project_number} "
            f"(continuing -- gh project field-list failed): {field_list.stderr.strip()}",
            file=sys.stderr,
        )
        return

    try:
        fields = json.loads(field_list.stdout)["fields"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        print(
            f"github_issue_transition: project-status sync skipped for project {project_number} "
            f"(continuing -- unexpected gh project field-list response: {exc})",
            file=sys.stderr,
        )
        return

    status_field = next(
        (
            f
            for f in fields
            if f.get("name") == PROJECT_STATUS_FIELD and f.get("type") == "ProjectV2SingleSelectField"
        ),
        None,
    )
    if status_field is None:
        print(
            f"github_issue_transition: project-status sync skipped for project {project_number} "
            f"(continuing -- no single-select {PROJECT_STATUS_FIELD!r} field)",
            file=sys.stderr,
        )
        return

    option = next((o for o in status_field.get("options", []) if o.get("name") == option_name), None)
    if option is None:
        print(
            f"github_issue_transition: project-status sync skipped for project {project_number} "
            f"(continuing -- no {option_name!r} option on {PROJECT_STATUS_FIELD!r})",
            file=sys.stderr,
        )
        return

    field_id = status_field.get("id")
    option_id = option.get("id")
    if not field_id or not option_id:
        print(
            f"github_issue_transition: project-status sync skipped for project {project_number} "
            f"(continuing -- {PROJECT_STATUS_FIELD!r} field or {option_name!r} option is missing an id)",
            file=sys.stderr,
        )
        return

    item_edit = run_gh(
        [
            "project", "item-edit",
            "--project-id", project_id,
            "--id", item_id,
            "--field-id", field_id,
            "--single-select-option-id", option_id,
        ]
    )
    if item_edit.returncode != 0:
        print(
            f"github_issue_transition: gh project item-edit failed (continuing -- "
            f"this token may lack the 'project' scope, or write access to project {project_number}): "
            f"{item_edit.stderr.strip()}",
            file=sys.stderr,
        )


def main(argv: list[str]) -> int:
    if os.environ.get("DEV_FLOW_NO_TRACKER") == "1":
        return 0

    # --leaf-only, --sync-parent and --clear-blocked are all meaningless here
    # (supports_subtasks: false in tracker config, no GitHub Issues parent concept, no Blocked
    # flag to clear). task-intake's callers append some of them, in any order: its phase 3
    # "In Progress" call passes --sync-parent alone; lib/mr_create.py (CODEREVIEW_FLAGS) and
    # phase 11 pass --leaf-only --sync-parent --clear-blocked together.
    # Strip any trailing combination of them so those calls reach the no-op/state-handling
    # logic below instead of the usage error.
    trailing_flags = {"--leaf-only", "--sync-parent", "--clear-blocked"}
    while argv and argv[-1] in trailing_flags:
        argv = argv[:-1]

    if len(argv) != 2:
        print(f"usage: {sys.argv[0]} <TICKET_KEY> <TARGET_STATE> [--leaf-only] [--sync-parent] [--clear-blocked]", file=sys.stderr)
        return 1

    ticket_key, target_state = argv
    match = TICKET_KEY_RE.match(ticket_key)
    if not match:
        print(f"github_issue_transition: {ticket_key!r} is not a <PREFIX>-<N> ticket key", file=sys.stderr)
        return 1
    issue_number = match.group(1)

    if target_state not in ("In Progress", "Closed"):
        print(
            f"github_issue_transition: {target_state!r} has no GitHub Issues equivalent -- no-op",
            file=sys.stderr,
        )
        return 0

    repo_view = run_gh(REPO_URL_ARGS)
    if repo_view.returncode != 0:
        print(f"github_issue_transition: could not resolve a repo from the current directory: {repo_view.stderr.strip()}", file=sys.stderr)
        return 3
    resolved_repo, shown = target_repo(repo_view.stdout)
    print(f"github_issue_transition: acting on {shown}#{issue_number} (gh's default repo for the cwd)", file=sys.stderr)

    if target_state == "Closed":
        context = fetch_issue_close_context(resolved_repo, issue_number, ticket_key)
        if context is None:
            return 3
        state, latest = context
        if state != "CLOSED" and latest is not None and latest["refs_only"]:
            print(
                f"github_issue_transition: latest matching merged PR #{latest['number']} references "
                f"#{issue_number} without a closing keyword -- left open (no-op)",
                file=sys.stderr,
            )
            return 0
        if state != "CLOSED":
            issue_close = run_gh(["issue", "close", issue_number])
            if issue_close.returncode != 0:
                print(f"github_issue_transition: gh issue close failed: {issue_close.stderr.strip()}", file=sys.stderr)
                return 3
        label_remove = run_gh(["issue", "edit", issue_number, "--remove-label", IN_PROGRESS_LABEL])
        if label_remove.returncode != 0:
            print(
                f"github_issue_transition: gh label remove failed (continuing -- the label may not be present): "
                f"{label_remove.stderr.strip()}",
                file=sys.stderr,
            )
        sync_project_status(resolved_repo, issue_number, target_state)
        return 0

    label_create = run_gh(["label", "create", IN_PROGRESS_LABEL, "--force", "--color", "fbca04"])
    if label_create.returncode != 0:
        print(
            f"github_issue_transition: gh label create failed (continuing -- the label may already exist, "
            f"or this token lacks label-write permission): {label_create.stderr.strip()}",
            file=sys.stderr,
        )

    issue_edit = run_gh(["issue", "edit", issue_number, "--add-label", IN_PROGRESS_LABEL, "--add-assignee", "@me"])
    if issue_edit.returncode != 0:
        print(f"github_issue_transition: gh issue edit failed: {issue_edit.stderr.strip()}", file=sys.stderr)
        return 3

    sync_project_status(resolved_repo, issue_number, target_state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
