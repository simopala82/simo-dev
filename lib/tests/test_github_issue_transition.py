"""Tests for github_issue_transition.py (the github-issues type's transition_cmd)."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "github" / "github_issue_transition.py"

spec = importlib.util.spec_from_file_location("github_issue_transition", LIB)
git_ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(git_)


@pytest.fixture(autouse=True)
def _restore_gh_host(monkeypatch):
    """The scripts set GH_HOST for their process, which here is pytest's."""
    monkeypatch.setenv("GH_HOST", "")

REAL_FETCH_CLOSE_CONTEXT = git_.fetch_issue_close_context


@pytest.fixture(autouse=True)
def _default_close_context(monkeypatch):
    monkeypatch.setattr(git_, "fetch_issue_close_context", lambda repo, number, key: ("OPEN", None))


def test_bad_ticket_key_returns_1(capsys):
    assert git_.main(["not-a-key", "In Progress"]) == 1
    assert "not a <PREFIX>-<N> ticket key" in capsys.readouterr().err


def test_usage_error_too_few_args(capsys):
    assert git_.main(["UP-5"]) == 1
    assert "usage:" in capsys.readouterr().err


def test_no_op_target_state_returns_0(capsys):
    assert git_.main(["UP-5", "In Review"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_no_op_target_state_with_leaf_only_still_returns_0(capsys):
    """The two real canonical-flow call sites (commit/mr-followup) always append
    --leaf-only; it must not turn the no-op path into a usage error."""
    assert git_.main(["UP-5", "In Review", "--leaf-only"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_no_op_target_state_with_leaf_only_and_sync_parent_returns_0(capsys):
    """simo-dev:commit and simo-dev:mr-followup always append --leaf-only --sync-parent
    together; neither may turn the no-op path into a usage error."""
    assert git_.main(["UP-5", "In Review", "--leaf-only", "--sync-parent"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_no_op_target_state_with_clear_blocked_returns_0(capsys):
    """simo-dev:commit and simo-dev:mr-followup append --leaf-only --sync-parent --clear-blocked;
    GitHub Issues has no Blocked flag, so the extra flag must be discarded, not a usage error."""
    assert git_.main(["UP-5", "In Review", "--leaf-only", "--sync-parent", "--clear-blocked"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_in_progress_with_leaf_only_and_sync_parent_calls_gh(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress", "--leaf-only", "--sync-parent"]) == 0
    assert calls[0][:2] == ["repo", "view"]
    assert calls[1][:2] == ["label", "create"]
    assert calls[2][:2] == ["issue", "edit"]
    assert calls[2][2] == "5"


def test_closed_with_leaf_only_and_sync_parent_calls_gh_issue_close(monkeypatch):
    """mr-followup's post-merge call site: post_merge_state is "Closed" for prefix UP,
    always with --leaf-only --sync-parent."""
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed", "--leaf-only", "--sync-parent"]) == 0
    assert calls[1][:2] == ["issue", "close"]


def test_closed_with_clear_blocked_calls_gh_issue_close(monkeypatch):
    """mr-followup's post-merge call site for prefix UP now also appends --clear-blocked."""
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed", "--leaf-only", "--sync-parent", "--clear-blocked"]) == 0
    assert calls[1][:2] == ["issue", "close"]


def test_in_progress_with_sync_parent_alone_calls_gh(monkeypatch):
    """simo-dev:task-intake's own "ensure In Progress" call site appends --sync-parent
    ALONE (no --leaf-only) -- a distinct, currently-broken third shape, not just the
    commit/mr-followup --leaf-only --sync-parent combination."""
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress", "--sync-parent"]) == 0
    assert calls[0][:2] == ["repo", "view"]
    assert calls[1][:2] == ["label", "create"]
    assert calls[2][:2] == ["issue", "edit"]
    assert calls[2][2] == "5"


def test_no_op_target_state_with_flags_in_reverse_order_returns_0(capsys):
    """The trailing-flag strip must not depend on --leaf-only coming before --sync-parent."""
    assert git_.main(["UP-5", "In Review", "--sync-parent", "--leaf-only"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_dev_flow_no_tracker_short_circuits(monkeypatch):
    monkeypatch.setenv("DEV_FLOW_NO_TRACKER", "1")
    assert git_.main(["UP-5", "In Progress"]) == 0


def test_in_progress_with_leaf_only_calls_gh_label_and_issue_edit(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress", "--leaf-only"]) == 0
    assert calls[0][:2] == ["repo", "view"]
    assert calls[1][:2] == ["label", "create"]
    assert calls[2][:2] == ["issue", "edit"]
    assert calls[2][2] == "5"


def test_gh_repo_view_failure_returns_3(monkeypatch):
    def fake_run_gh(args):
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="not a git repo")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 3


def test_gh_issue_edit_failure_returns_3(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["issue", "edit"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="404")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 3
    assert not any(c[:2] == ["api", "graphql"] for c in calls)


def test_closed_calls_gh_issue_close(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed"]) == 0
    assert calls[0][:2] == ["repo", "view"]
    assert calls[1][:2] == ["issue", "close"]
    assert calls[1][2] == "5"
    assert calls[2][:2] == ["issue", "edit"]
    assert calls[2][2] == "5"
    assert "--remove-label" in calls[2]
    assert git_.IN_PROGRESS_LABEL in calls[2]


def test_closed_label_remove_failure_is_non_fatal(monkeypatch):
    def fake_run_gh(args):
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["issue", "edit"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="label not found")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed"]) == 0


def test_closed_with_leaf_only_calls_gh_issue_close(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed", "--leaf-only"]) == 0
    assert calls[1][:2] == ["issue", "close"]


def test_gh_issue_close_failure_returns_3(monkeypatch):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["issue", "close"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="already closed")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed"]) == 3
    assert not any(c[:2] == ["api", "graphql"] for c in calls)


def test_in_progress_syncs_project_status_to_in_progress(monkeypatch):
    calls = []
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"Un Pensierino",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = (
        '{"fields":[{"id":"PVTSSF_status","name":"Status","type":"ProjectV2SingleSelectField",'
        '"options":[{"id":"opt_todo","name":"Todo"},{"id":"opt_inprogress","name":"In Progress"},'
        '{"id":"opt_done","name":"Done"}]}]}'
    )

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    field_list_calls = [c for c in calls if c[:2] == ["project", "field-list"]]
    assert len(field_list_calls) == 1
    assert field_list_calls[0][field_list_calls[0].index("--owner") + 1] == "octocat"
    item_edit_calls = [c for c in calls if c[:2] == ["project", "item-edit"]]
    assert len(item_edit_calls) == 1
    call = item_edit_calls[0]
    assert call[call.index("--project-id") + 1] == "PVT_proj1"
    assert call[call.index("--id") + 1] == "PVTI_item1"
    assert call[call.index("--field-id") + 1] == "PVTSSF_status"
    assert call[call.index("--single-select-option-id") + 1] == "opt_inprogress"


def test_closed_syncs_project_status_to_done(monkeypatch):
    calls = []
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = (
        '{"fields":[{"id":"PVTSSF_status","name":"Status","type":"ProjectV2SingleSelectField",'
        '"options":[{"id":"opt_done","name":"Done"}]}]}'
    )

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed"]) == 0
    field_list_calls = [c for c in calls if c[:2] == ["project", "field-list"]]
    assert len(field_list_calls) == 1
    assert field_list_calls[0][field_list_calls[0].index("--owner") + 1] == "octocat"
    item_edit_calls = [c for c in calls if c[:2] == ["project", "item-edit"]]
    assert len(item_edit_calls) == 1
    assert item_edit_calls[0][item_edit_calls[0].index("--single-select-option-id") + 1] == "opt_done"


def test_project_status_sync_noop_when_issue_not_in_any_project(monkeypatch):
    calls = []
    graphql_response = '{"data":{"repository":{"issue":{"projectItems":{"nodes":[]}}}}}'

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert not any(c[:2] == ["project", "field-list"] for c in calls)
    assert not any(c[:2] == ["project", "item-edit"] for c in calls)


def test_project_status_sync_noop_when_no_status_option(monkeypatch, capsys):
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = '{"fields":[{"id":"PVTF_title","name":"Title","type":"ProjectV2Field"}]}'
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert not any(c[:2] == ["project", "item-edit"] for c in calls)
    assert "no single-select" in capsys.readouterr().err


def test_project_status_sync_item_edit_failure_is_non_fatal(monkeypatch, capsys):
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = (
        '{"fields":[{"id":"PVTSSF_status","name":"Status","type":"ProjectV2SingleSelectField",'
        '"options":[{"id":"opt_inprogress","name":"In Progress"}]}]}'
    )

    def fake_run_gh(args):
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        if args[:2] == ["project", "item-edit"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="access denied")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert "gh project item-edit failed" in capsys.readouterr().err


def test_project_status_sync_noop_when_graphql_fails(monkeypatch, capsys):
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="rate limited")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "Closed"]) == 0
    assert not any(c[:2] == ["project", "field-list"] for c in calls)
    assert "gh api graphql failed" in capsys.readouterr().err


def test_project_status_sync_noop_when_field_list_fails(monkeypatch, capsys):
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="not found")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert not any(c[:2] == ["project", "item-edit"] for c in calls)
    assert "gh project field-list failed" in capsys.readouterr().err


def test_project_status_sync_noop_when_field_or_option_missing_id(monkeypatch, capsys):
    """A Status field/option that matches by name but has no "id" key (malformed or
    unexpected gh output) must not raise -- it must no-op like every other mismatch."""
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = (
        '{"fields":[{"name":"Status","type":"ProjectV2SingleSelectField",'
        '"options":[{"name":"In Progress"}]}]}'
    )
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert not any(c[:2] == ["project", "item-edit"] for c in calls)
    assert "missing an id" in capsys.readouterr().err


def test_project_status_sync_noop_when_nodes_is_null(monkeypatch):
    """GraphQL connections can return "nodes": null for an empty connection -- must not
    raise TypeError iterating over it."""
    graphql_response = '{"data":{"repository":{"issue":{"projectItems":{"nodes":null}}}}}'
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    assert not any(c[:2] == ["project", "field-list"] for c in calls)


def test_project_status_sync_noop_when_a_node_in_the_list_is_null(monkeypatch):
    """GraphQL list items can themselves be null (nullable list element, distinct from
    the whole "nodes" connection being null) -- a null node must be skipped, not crash
    on `.get()`, and must not prevent syncing the other, well-formed node(s)."""
    graphql_response = (
        '{"data":{"repository":{"issue":{"projectItems":{"nodes":['
        'null,'
        '{"id":"PVTI_item1","project":{"id":"PVT_proj1","number":2,"title":"X",'
        '"owner":{"login":"octocat"}}}'
        ']}}}}}'
    )
    field_list_response = (
        '{"fields":[{"id":"PVTSSF_status","name":"Status","type":"ProjectV2SingleSelectField",'
        '"options":[{"id":"opt_inprogress","name":"In Progress"}]}]}'
    )
    calls = []

    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout=graphql_response, stderr="")
        if args[:2] == ["project", "field-list"]:
            return subprocess.CompletedProcess(args, 0, stdout=field_list_response, stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_, "run_gh", fake_run_gh)
    assert git_.main(["UP-5", "In Progress"]) == 0
    item_edit_calls = [c for c in calls if c[:2] == ["project", "item-edit"]]
    assert len(item_edit_calls) == 1


def _closing_nodes(closes, issue):
    nodes = [{"number": 999, "repository": {"nameWithOwner": "me/myrepo"}}]
    if closes is True:
        nodes.append({"number": issue, "repository": {"nameWithOwner": "Me/MyRepo"}})
    elif closes == "other-repo":
        nodes.append({"number": issue, "repository": {"nameWithOwner": "someone/else"}})
    return nodes


def _guard_response(state, refs=(), prs=(), null_nodes=False, issue=5):
    """refs: (pr_number, merged, mergedAt, closes, isCrossRepository) -- closes: True (the PR's
    closingIssuesReferences holds this issue), False (none), "other-repo" (same number, another repo);
    prs: (pr_number, title, headRefName, mergedAt). The fake resolved repo is me/myrepo."""
    nodes = [
        {
            "isCrossRepository": cross_repo,
            "source": {
                "number": number,
                "merged": merged,
                "mergedAt": merged_at,
                "closingIssuesReferences": {"nodes": _closing_nodes(closes, issue)},
            },
        }
        for number, merged, merged_at, closes, cross_repo in refs
    ]
    nodes.append({"isCrossRepository": False, "source": {}})
    recent = [
        {"number": number, "title": title, "headRefName": head, "mergedAt": merged_at}
        for number, title, head, merged_at in prs
    ]
    recent.append({})
    if null_nodes:
        nodes, recent = None, None
    return json.dumps(
        {
            "data": {
                "repository": {
                    "issue": {"state": state, "timelineItems": {"nodes": nodes}},
                    "pullRequests": {"nodes": recent},
                }
            }
        }
    )


@pytest.fixture
def real_close_guard(monkeypatch):
    monkeypatch.setattr(git_, "fetch_issue_close_context", REAL_FETCH_CLOSE_CONTEXT)


def _closed_path_fake(calls, guard_stdout, guard_rc=0):
    def fake_run_gh(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, stdout="https://github.com/me/myrepo\n", stderr="")
        if args[:2] == ["api", "graphql"] and any("timelineItems" in a for a in args):
            return subprocess.CompletedProcess(args, guard_rc, stdout=guard_stdout, stderr="boom" if guard_rc else "")
        if args[:2] == ["api", "graphql"]:
            return subprocess.CompletedProcess(args, 0, stdout='{"data":{"repository":{"issue":{"projectItems":{"nodes":[]}}}}}', stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    return fake_run_gh


def test_closed_left_open_when_just_merged_pr_only_refs(monkeypatch, capsys, real_close_guard):
    calls = []
    stdout = _guard_response(
        "OPEN",
        issue=135,
        refs=[(147, True, "2026-10-09T17:24:34Z", False, False)],
        prs=[(147, "feat(UP-135): phase 1", "feat/up-135-phase-1", "2026-10-09T17:24:34Z")],
    )
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-135", "Closed", "--leaf-only", "--sync-parent", "--clear-blocked"]) == 0
    assert not any(c[:2] == ["issue", "close"] for c in calls)
    assert not any(c[:2] == ["issue", "edit"] for c in calls)
    assert "latest matching merged PR #147" in capsys.readouterr().err


def test_closed_closes_when_later_key_only_pr_follows_refs_pr(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response(
        "OPEN",
        issue=135,
        refs=[(147, True, "2026-10-09T17:24:34Z", False, False)],
        prs=[
            (147, "feat(UP-135): phase 1", "feat/up-135-phase-1", "2026-10-09T17:24:34Z"),
            (150, "feat(UP-135): phase 2", "feat/up-135-phase-2", "2026-10-12T09:00:00Z"),
        ],
    )
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-135", "Closed"]) == 0
    assert ["issue", "close", "135"] in calls


def test_closed_closes_when_no_pr_found(monkeypatch, real_close_guard):
    calls = []
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, _guard_response("OPEN")))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert ["issue", "close", "5"] in calls


def test_closed_closes_when_just_merged_pr_has_closing_keyword(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response(
        "OPEN",
        refs=[
            (10, True, "2026-10-01T10:00:00Z", False, False),
            (12, True, "2026-10-05T10:00:00Z", True, False),
            (13, False, None, False, False),
        ],
    )
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert ["issue", "close", "5"] in calls


def test_closing_reference_to_same_number_in_other_repo_is_refs_only(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response("OPEN", refs=[(12, True, "2026-10-05T10:00:00Z", "other-repo", False)])
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert not any(c[:2] == ["issue", "close"] for c in calls)


def test_closed_ignores_cross_repository_refs(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response("OPEN", refs=[(99, True, "2026-10-05T10:00:00Z", False, True)])
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert ["issue", "close", "5"] in calls


def test_closed_skips_close_but_cleans_up_when_already_closed(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response("CLOSED", refs=[(12, True, "2026-10-05T10:00:00Z", True, False)])
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert not any(c[:2] == ["issue", "close"] for c in calls)
    assert any(c[:2] == ["issue", "edit"] and "--remove-label" in c for c in calls)
    assert any(c[:2] == ["api", "graphql"] and any("projectItems" in a for a in c) for c in calls)


def test_closed_guard_query_failure_returns_3_without_closing(monkeypatch, capsys, real_close_guard):
    calls = []
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, "", guard_rc=1))
    assert git_.main(["UP-5", "Closed"]) == 3
    assert not any(c[:2] == ["issue", "close"] for c in calls)
    assert "boom" in capsys.readouterr().err


def test_closed_guard_unexpected_response_returns_3(monkeypatch, real_close_guard):
    calls = []
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, '{"data":null}'))
    assert git_.main(["UP-5", "Closed"]) == 3
    assert not any(c[:2] == ["issue", "close"] for c in calls)


def test_key_regex_ignores_lookalike_keys(monkeypatch, real_close_guard):
    """151/152 are newer than the refs-only PR 147: a regex that matched them would pick a
    non-refs PR as latest and close the issue."""
    calls = []
    stdout = _guard_response(
        "OPEN",
        issue=135,
        refs=[(147, True, "2026-10-09T17:24:34Z", False, False)],
        prs=[
            (147, "feat(UP-135): phase 1", "feat/up-135-phase-1", "2026-10-09T17:24:34Z"),
            (151, "feat(UP-1350): unrelated", "feat/up-1350-x", "2026-10-13T09:00:00Z"),
            (152, "feat(XUP-135): unrelated", "feat/xup-135-x", "2026-10-14T09:00:00Z"),
        ],
    )
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-135", "Closed"]) == 0
    assert not any(c[:2] == ["issue", "close"] for c in calls)


def test_closed_closes_when_later_pr_matches_only_by_branch_name(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response(
        "OPEN",
        issue=135,
        refs=[(147, True, "2026-10-09T17:24:34Z", False, False)],
        prs=[(150, "fix: typo in scope", "fix/up-135-phase-2", "2026-10-12T09:00:00Z")],
    )
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-135", "Closed"]) == 0
    assert ["issue", "close", "135"] in calls


def test_closed_with_refs_only_latest_still_cleans_up_when_already_closed(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response("CLOSED", issue=135, refs=[(147, True, "2026-10-09T17:24:34Z", False, False)])
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-135", "Closed"]) == 0
    assert not any(c[:2] == ["issue", "close"] for c in calls)
    assert any(c[:2] == ["issue", "edit"] and "--remove-label" in c for c in calls)
    assert any(c[:2] == ["api", "graphql"] and any("projectItems" in a for a in c) for c in calls)


def test_closed_closes_when_guard_nodes_are_null(monkeypatch, real_close_guard):
    calls = []
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, _guard_response("OPEN", null_nodes=True)))
    assert git_.main(["UP-5", "Closed"]) == 0
    assert ["issue", "close", "5"] in calls


def test_closing_reference_matches_key_with_leading_zero(monkeypatch, real_close_guard):
    calls = []
    stdout = _guard_response("OPEN", refs=[(12, True, "2026-10-05T10:00:00Z", True, False)])
    monkeypatch.setattr(git_, "run_gh", _closed_path_fake(calls, stdout))
    assert git_.main(["UP-05", "Closed"]) == 0
    assert ["issue", "close", "05"] in calls


def test_module_docstring_documents_refs_guard():
    assert "without a closing keyword" in git_.__doc__
