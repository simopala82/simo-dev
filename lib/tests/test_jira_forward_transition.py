"""Tests for lib/trackers/jira/jira_forward_transition.py (dry-run planning + transition walk)."""
import importlib.util
import json
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_forward_transition.py"

spec = importlib.util.spec_from_file_location("jira_forward_transition", LIB)
jft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jft)


def _transition(name, dest):
    return {"id": "1", "name": name, "to": {"name": dest}}


def _fields(state):
    return {"status": {"name": state}}


def _blocked_fields(state):
    return {
        **_fields(state),
        "customfield_10001": {"id": "1", "value": "Yes"},
        "customfield_10003": {"id": "2", "value": "Waiting on another team"},
    }


BACKLOG_TRANSITIONS = [_transition("Refinement", "REFINEMENT")]


@pytest.fixture
def jira_env(monkeypatch, tmp_path):
    """Neutralize environment + external-command helpers for every test; PROJ has a Blocked field, OTHER none."""
    config = tmp_path / "tracker.json"
    config.write_text(json.dumps({
        "PROJ": {"type": "jira", "url": "https://jira.example", "blocked_field": "customfield_10001",
                 "blocked_reason_fields": ["customfield_10002", "customfield_10003"]},
        "OTHER": {"type": "jira", "url": "https://jira.example"},
        "SHORT": {"type": "jira", "url": "https://jira.example", "states": [["To Do"], ["In Progress"], ["Peer Check", "Code Review"], ["Shipped", "Done"]]},
    }))
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(config))
    monkeypatch.delenv("DEV_FLOW_NO_JIRA", raising=False)
    monkeypatch.setattr(jft, "_check_jira_cli", lambda: None)
    monkeypatch.setattr(jft.jira_auth, "token", lambda: "tok")
    return monkeypatch


@pytest.fixture
def put_calls(jira_env):
    calls = []
    jira_env.setattr(
        jft, "_put_issue_fields",
        lambda key, fields_payload, token: calls.append((key, fields_payload)),
    )
    return calls


def test_no_jira_env_var_short_circuits(monkeypatch):
    monkeypatch.setenv("DEV_FLOW_NO_JIRA", "1")
    assert jft.main(["PROJ-1", "In Progress"]) == 0


def test_noop_when_already_at_or_past_target(jira_env, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_dry_run_single_hop_reaching_target_prints_full_plan(jira_env, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("Backlog"))
    jira_env.setattr(
        jft, "_list_transitions",
        lambda key, token, verbose: BACKLOG_TRANSITIONS,
    )
    assert jft.main(["PROJ-1", "Refinement", "--dry-run"]) == 0
    err = capsys.readouterr().err
    assert "DRY-RUN plan" in err
    assert "first hop only" not in err
    assert "'Backlog' --[Refinement]--> 'REFINEMENT'" in err


def test_dry_run_multi_hop_prints_partial_plan_and_exits_0(jira_env, capsys):
    calls = []

    def fake_list(key, token, verbose):
        calls.append(key)
        return BACKLOG_TRANSITIONS

    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("Backlog"))
    jira_env.setattr(jft, "_list_transitions", fake_list)
    assert jft.main(["PROJ-1165", "In Progress", "--dry-run"]) == 0
    err = capsys.readouterr().err
    assert "first hop only" in err
    assert "further hops unknowable without executing" in err
    assert "'Backlog' --[Refinement]--> 'REFINEMENT'" in err
    assert len(calls) == 1


def test_exit_4_when_no_forward_transition(jira_env, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("Backlog"))
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: [])
    assert jft.main(["PROJ-1", "In Progress", "--dry-run"]) == 4
    assert "no forward transition" in capsys.readouterr().err


def test_execute_mode_walks_multiple_hops(jira_env, capsys):
    """Regression guard: the real (non-dry-run) path still loops hop by hop."""
    workflow = {
        "Backlog": [_transition("Refinement", "Refinement")],
        "Refinement": [_transition("Selected for Development", "To Do")],
        "To Do": [_transition("Start Progress", "In Progress")],
    }
    state = {"name": "Backlog"}

    def fake_list(key, token, verbose):
        return workflow[state["name"]]

    def fake_execute(key, t_name, verbose):
        for t in workflow[state["name"]]:
            if t["name"] == t_name:
                state["name"] = t["to"]["name"]
                return
        raise AssertionError(f"unknown transition {t_name!r} from {state['name']!r}")

    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields(state["name"]))
    jira_env.setattr(jft, "_read_state", lambda key, verbose: state["name"])
    jira_env.setattr(jft, "_list_transitions", fake_list)
    jira_env.setattr(jft, "_execute_transition", fake_execute)
    assert jft.main(["PROJ-1", "In Progress"]) == 0
    assert state["name"] == "In Progress"
    assert "OK: PROJ-1 now at 'In Progress'" in capsys.readouterr().err


def test_blocked_ticket_cleared_before_transition(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("Backlog"))
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: None)
    assert jft.main(["PROJ-1", "Refinement", "--clear-blocked"]) == 0
    assert put_calls == [("PROJ-1", {
        "customfield_10001": None,
        "customfield_10002": None,
        "customfield_10003": None,
    })]
    assert "cleared Blocked flag" in capsys.readouterr().err


def test_blocked_cleared_even_when_already_at_target(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress", "--clear-blocked"]) == 0
    assert len(put_calls) == 1
    assert "no-op" in capsys.readouterr().err


def test_blocked_dry_run_logs_plan_without_put(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress", "--dry-run", "--clear-blocked"]) == 0
    assert put_calls == []
    assert "would clear Blocked flag" in capsys.readouterr().err


def test_prefix_without_blocked_field_never_cleared(jira_env, put_calls):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("In Progress"))
    assert jft.main(["OTHER-1", "In Progress"]) == 0
    assert put_calls == []


def test_unblocked_ticket_no_put(jira_env, put_calls):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress"]) == 0
    assert put_calls == []


def _umbrella_fields(state, keys=("PROJ-2", "PROJ-3")):
    return {**_fields(state), "subtasks": [{"key": k} for k in keys]}


def test_leaf_only_refuses_umbrella_without_side_effects(jira_env, put_calls, capsys):
    """Exit 6 before any unblock/transition: the umbrella must be left untouched."""
    umbrella = {**_umbrella_fields("In Progress"), "customfield_10001": {"id": "1", "value": "Yes"}}
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: umbrella)
    assert jft.main(["PROJ-1", "CodeReview", "--leaf-only"]) == 6
    assert put_calls == []
    err = capsys.readouterr().err
    assert "umbrella" in err
    assert "PROJ-2, PROJ-3" in err


def test_leaf_only_allows_a_leaf(jira_env):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress", "--leaf-only"]) == 0


def test_umbrella_still_transitions_without_leaf_only(jira_env):
    """Intake's `In Progress` call has no --leaf-only and must keep working."""
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _umbrella_fields("Backlog"))
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: None)
    assert jft.main(["PROJ-1", "Refinement"]) == 0


def _child(key, state):
    return {"key": key, "fields": {"status": {"name": state}}}


def test_sync_parent_noop_when_no_parent(jira_env):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0


def test_sync_parent_moves_parent_to_min_child_state(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Backlog"), "subtasks": [_child("PROJ-2", "Refinement"), _child("PROJ-3", "To Do")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert executed == ["PROJ-1"]
    assert "OK: PROJ-1 now at 'Refinement'" in capsys.readouterr().err


def test_sync_parent_all_children_done_returns_7_and_leaves_parent_untouched(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Testing"), "subtasks": [_child("PROJ-2", "Done"), _child("PROJ-3", "Resolved")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    calls = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: calls.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 7
    assert calls == []
    assert "verify the umbrella as a whole" in capsys.readouterr().err


def test_sync_parent_all_done_message_points_at_gate_not_by_hand(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Testing"), "subtasks": [_child("PROJ-2", "Done"), _child("PROJ-3", "Done")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 7
    err = capsys.readouterr().err
    assert "by hand" not in err
    assert "confirm" in err


def test_sync_parent_done_plus_unknown_child_does_not_return_7(jira_env, capsys):
    """[Done, <unknown non-Closed>]: the unknown child may still be in work, so no close prompt."""
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Testing"), "subtasks": [_child("PROJ-2", "Done"), _child("PROJ-3", "Validation")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    calls = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: calls.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert calls == []
    assert "may still be in work" in capsys.readouterr().err


def test_sync_parent_done_plus_closed_child_still_returns_7(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Testing"), "subtasks": [_child("PROJ-2", "Done"), _child("PROJ-3", "Closed")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 7


def test_sync_parent_mixed_children_caps_parent_at_in_progress(jira_env, capsys):
    """One child merged (Testing), one not started (Backlog): pure min would leave the umbrella
    in To Do; the cap moves it to In Progress."""
    fields_by_key = {
        "PROJ-2": {**_fields("Testing"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("To Do"), "subtasks": [_child("PROJ-2", "Testing"), _child("PROJ-3", "Backlog")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(
        jft, "_list_transitions",
        lambda key, token, verbose: [_transition("Start Progress", "In Progress")],
    )
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "In Progress")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append((key, name)))
    assert jft.main(["PROJ-2", "Testing", "--sync-parent"]) == 0
    assert executed == [("PROJ-1", "Start Progress")]


def test_sync_parent_all_children_not_started_keeps_pure_min(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("Refinement"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Backlog"), "subtasks": [_child("PROJ-2", "Refinement"), _child("PROJ-3", "To Do")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "Refinement", "--sync-parent"]) == 0
    assert executed == ["PROJ-1"]


def test_sync_parent_paused_child_counts_as_started(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("Blocked/Paused"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("To Do"), "subtasks": [_child("PROJ-2", "Blocked/Paused"), _child("PROJ-3", "Backlog")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(
        jft, "_list_transitions",
        lambda key, token, verbose: [_transition("Start Progress", "In Progress")],
    )
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "In Progress")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "Blocked/Paused", "--sync-parent"]) == 0
    assert executed == ["PROJ-1"]


def test_sync_parent_all_started_lateral_min_clamps_to_in_progress(jira_env, capsys):
    """Every child started but the minimum is a lateral slot (Blocked/Paused): the pure min
    would target a state the forward walk never lands on; the clamp targets In Progress."""
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("To Do"), "subtasks": [_child("PROJ-2", "In Progress"), _child("PROJ-3", "Blocked/Paused")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(
        jft, "_list_transitions",
        lambda key, token, verbose: [_transition("Start Progress", "In Progress")],
    )
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "In Progress")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert executed == ["PROJ-1"]


def test_sync_parent_excludes_unknown_child_state_from_aggregate(jira_env, capsys):
    """A closed/dropped sub-task (unknown state) must not block sync for its
    siblings — it is excluded from the aggregate, not treated as a hard failure."""
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {
            **_fields("Backlog"),
            "subtasks": [_child("PROJ-2", "Refinement"), _child("PROJ-3", "Closed")],
        },
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert executed == ["PROJ-1"]
    err = capsys.readouterr().err
    assert "excluded from the aggregate" in err
    assert "PROJ-3" in err


def test_sync_parent_noop_when_every_child_state_unknown(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Backlog"), "subtasks": [_child("PROJ-2", "Weird State")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert "nothing to sync" in capsys.readouterr().err


def test_no_sync_parent_reads_issue_fields_only_once(jira_env):
    """Regression guard: `_transition_to` must reuse `main`'s `--leaf-only` read via its
    `fields` param, not trigger a second `jira issue view` for the same key."""
    calls = []

    def fake_read_fields(key, verbose):
        calls.append(key)
        return _fields("In Progress")

    jira_env.setattr(jft, "_read_fields", fake_read_fields)
    assert jft.main(["PROJ-1", "In Progress"]) == 0
    assert calls == ["PROJ-1"]


def test_sync_parent_not_attempted_when_primary_transition_fails(jira_env):
    fields_by_key = {"PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}}}
    calls = []

    def fake_read_fields(key, verbose):
        calls.append(key)
        return fields_by_key[key]

    jira_env.setattr(jft, "_read_fields", fake_read_fields)
    assert jft.main(["PROJ-2", "Not A Real State", "--sync-parent"]) == 1
    assert calls == ["PROJ-2"]


def _no_transitions(*a, **k):
    raise AssertionError("no transition may be listed or executed from a terminal state")


def test_closed_ticket_is_terminal_noop_and_parent_still_synced(jira_env, put_calls, capsys):
    """`Closed` is terminal: clean rc 0, never a transition attempt or unblock;
    --sync-parent still runs after that no-op."""
    fields_by_key = {
        "PROJ-2": {**_blocked_fields("Closed"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Code Review"), "subtasks": [_child("PROJ-2", "Closed"), _child("PROJ-3", "In Progress")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", _no_transitions)
    jira_env.setattr(jft, "_execute_transition", _no_transitions)
    assert jft.main(["PROJ-2", "CodeReview", "--leaf-only", "--sync-parent"]) == 0
    assert put_calls == []
    err = capsys.readouterr().err
    assert "no-op: PROJ-2 already terminal" in err
    assert "no-op: PROJ-1 already at or past" in err
    assert "not in the known states" not in err


def test_closed_parent_is_terminal_noop_in_sync_walk(jira_env, capsys):
    fields_by_key = {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_fields("Closed"), "subtasks": [_child("PROJ-2", "Testing"), _child("PROJ-3", "Testing")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", _no_transitions)
    jira_env.setattr(jft, "_execute_transition", _no_transitions)
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 0
    assert "no-op: PROJ-1 already terminal" in capsys.readouterr().err


def test_terminal_state_match_is_normalized(jira_env, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("CLOSED"))
    assert jft.main(["PROJ-1", "In Progress"]) == 0
    assert "already terminal" in capsys.readouterr().err


def test_closed_ticket_dry_run_is_terminal_noop(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("Closed"))
    jira_env.setattr(jft, "_list_transitions", _no_transitions)
    assert jft.main(["PROJ-1", "CodeReview", "--dry-run"]) == 0
    assert put_calls == []
    err = capsys.readouterr().err
    assert "already terminal" in err
    assert "would clear Blocked flag" not in err


def test_closed_is_never_a_transition_target(jira_env, capsys):
    """Regression guard: nothing may walk a ticket INTO Closed."""
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    jira_env.setattr(jft, "_list_transitions", _no_transitions)
    assert jft.main(["PROJ-1", "Closed"]) == 1
    assert "not in the known states" in capsys.readouterr().err


def _no_transitions_while_blocked(*a, **k):
    raise AssertionError("no transition may be listed or executed while the ticket is Blocked and --clear-blocked is absent")


def test_blocked_without_flag_exits_8_and_leaves_ticket_untouched(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("Refinement"))
    jira_env.setattr(jft, "_list_transitions", _no_transitions_while_blocked)
    jira_env.setattr(jft, "_execute_transition", _no_transitions_while_blocked)
    assert jft.main(["PROJ-1", "In Progress"]) == 8
    assert put_calls == []
    err = capsys.readouterr().err
    assert "BLOCKED: PROJ-1 is flagged Blocked (Waiting on another team)" in err
    assert "--clear-blocked" in err
    assert "cleared Blocked flag" not in err


def test_blocked_without_flag_exits_8_even_when_already_at_target(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress"]) == 8
    assert put_calls == []
    assert "BLOCKED: PROJ-1" in capsys.readouterr().err


def test_blocked_without_flag_dry_run_exits_8_without_put(jira_env, put_calls, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _blocked_fields("Refinement"))
    jira_env.setattr(jft, "_list_transitions", _no_transitions_while_blocked)
    assert jft.main(["PROJ-1", "In Progress", "--dry-run"]) == 8
    assert put_calls == []
    err = capsys.readouterr().err
    assert "BLOCKED: PROJ-1" in err
    assert "would clear Blocked flag" not in err


def test_blocked_reason_missing_is_reported_as_such(jira_env, put_calls, capsys):
    fields = {**_fields("Refinement"), "customfield_10001": {"id": "1", "value": "Yes"}}
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields)
    jira_env.setattr(jft, "_list_transitions", _no_transitions_while_blocked)
    jira_env.setattr(jft, "_execute_transition", _no_transitions_while_blocked)
    assert jft.main(["PROJ-1", "In Progress"]) == 8
    assert put_calls == []
    assert "is flagged Blocked (no reason set)" in capsys.readouterr().err


def test_blocked_reason_multi_select_values_are_joined(jira_env, put_calls, capsys):
    fields = {
        **_fields("Refinement"),
        "customfield_10001": {"id": "1", "value": "Yes"},
        "customfield_10002": [{"value": "Dependency"}, {"value": "Missing data"}],
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields)
    jira_env.setattr(jft, "_list_transitions", _no_transitions_while_blocked)
    jira_env.setattr(jft, "_execute_transition", _no_transitions_while_blocked)
    assert jft.main(["PROJ-1", "In Progress"]) == 8
    assert put_calls == []
    assert "is flagged Blocked (Dependency, Missing data)" in capsys.readouterr().err


def test_blocked_leaf_without_flag_skips_parent_sync(jira_env, put_calls):
    calls = []

    def fake_read_fields(key, verbose):
        calls.append(key)
        return {**_blocked_fields("In Progress"), "parent": {"key": "PROJ-1"}}

    jira_env.setattr(jft, "_read_fields", fake_read_fields)
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 8
    assert calls == ["PROJ-2"]
    assert put_calls == []


def _blocked_parent_fields_by_key():
    return {
        "PROJ-2": {**_fields("In Progress"), "parent": {"key": "PROJ-1"}},
        "PROJ-1": {**_blocked_fields("Backlog"), "subtasks": [_child("PROJ-2", "Refinement"), _child("PROJ-3", "To Do")]},
    }


def test_sync_parent_blocked_parent_without_flag_exits_8_untouched(jira_env, put_calls, capsys):
    fields_by_key = _blocked_parent_fields_by_key()
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", _no_transitions_while_blocked)
    jira_env.setattr(jft, "_execute_transition", _no_transitions_while_blocked)
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent"]) == 8
    assert put_calls == []
    assert "BLOCKED: PROJ-1" in capsys.readouterr().err


def test_clear_blocked_on_unblocked_ticket_is_harmless(jira_env, put_calls):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    assert jft.main(["PROJ-1", "In Progress", "--clear-blocked"]) == 0
    assert put_calls == []


def test_sync_parent_clear_blocked_propagates_to_parent(jira_env, put_calls):
    fields_by_key = _blocked_parent_fields_by_key()
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: BACKLOG_TRANSITIONS)
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Refinement")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(key))
    assert jft.main(["PROJ-2", "In Progress", "--sync-parent", "--clear-blocked"]) == 0
    assert [k for k, _ in put_calls] == ["PROJ-1"]
    assert executed == ["PROJ-1"]


def test_configured_states_replace_the_default_order(jira_env, capsys):
    """The flow's own target name ("CodeReview") reaches a state the project calls otherwise."""
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("In Progress"))
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: [_transition("Send", "Peer Check"), _transition("Ship", "Shipped")])
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "Peer Check")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append(name))
    assert jft.main(["SHORT-1", "CodeReview"]) == 0
    assert executed == ["Send"]


def test_unknown_state_names_the_setting_to_change(jira_env, capsys):
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: _fields("Triage"))
    assert jft.main(["PROJ-1", "In Progress"]) == 1
    assert "set `states`" in capsys.readouterr().err


def test_sync_parent_with_configured_states(jira_env, capsys):
    """The state that has "Done" as a synonym is done (rc 7); an order without the lateral states still floors at In Progress."""
    fields_by_key = {
        "SHORT-2": {**_fields("Shipped"), "parent": {"key": "SHORT-1"}},
        "SHORT-1": {**_fields("To Do"), "subtasks": [_child("SHORT-2", "Shipped"), _child("SHORT-3", "Shipped")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    assert jft.main(["SHORT-2", "Shipped", "--sync-parent"]) == 7
    fields_by_key["SHORT-1"]["subtasks"][1] = _child("SHORT-3", "To Do")
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: [_transition("Start", "In Progress")])
    jira_env.setattr(jft, "_read_state", lambda key, verbose: "In Progress")
    executed = []
    jira_env.setattr(jft, "_execute_transition", lambda key, name, verbose: executed.append((key, name)))
    assert jft.main(["SHORT-2", "Shipped", "--sync-parent"]) == 0
    assert executed == [("SHORT-1", "Start")]


@pytest.mark.parametrize("after_done", ["Closed", "Released"])
def test_sync_parent_never_closes_the_parent_when_states_go_past_done(jira_env, tmp_path, after_done):
    config = tmp_path / "tracker.json"
    config.write_text(json.dumps({"LONG": {"type": "jira", "url": "https://jira.example", "states": [
        ["To Do"], ["In Progress"], ["CodeReview"], ["Done", "Ready for Testing"], [after_done]]}}))
    fields_by_key = {
        "LONG-2": {**_fields("Done"), "parent": {"key": "LONG-1"}},
        "LONG-1": {**_fields("In Progress"), "subtasks": [_child("LONG-2", "Done"), _child("LONG-3", "Done")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: pytest.fail("the parent must stay untouched"))
    assert jft.main(["LONG-2", "Ready for Testing", "--sync-parent"]) == 7


def test_sync_parent_refuses_a_hand_written_states_list_without_done(jira_env, tmp_path, capsys):
    """`tracker_config.py set` refuses such a list; the file can still be edited by hand."""
    (tmp_path / "tracker.json").write_text(json.dumps({"HAND": {"type": "jira", "url": "https://jira.example", "states": [
        ["To Do"], ["In Progress"], ["Review"], ["Shipped"]]}}))
    fields_by_key = {
        "HAND-2": {**_fields("In Progress"), "parent": {"key": "HAND-1"}},
        "HAND-1": {**_fields("To Do"), "subtasks": [_child("HAND-2", "In Progress"), _child("HAND-3", "To Do")]},
    }
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields_by_key[key])
    jira_env.setattr(jft, "_list_transitions", lambda key, token, verbose: pytest.fail("the parent must stay untouched"))
    assert jft.main(["HAND-2", "In Progress", "--sync-parent"]) == 1
    err = capsys.readouterr().err
    assert 'no "Done"' in err and "close it" not in err


def test_blocked_reason_reads_a_plain_text_field(jira_env, capsys):
    fields = {**_fields("To Do"), "customfield_10001": {"value": "Yes"}, "customfield_10002": "waiting for vendor"}
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields)
    assert jft.main(["PROJ-1", "In Progress"]) == 8
    assert "(waiting for vendor)" in capsys.readouterr().err


def test_a_flag_list_counts_as_blocked(jira_env, put_calls):
    """Jira's own "Flagged" field is a checkbox list, not a select."""
    fields = {**_fields("To Do"), "customfield_10001": [{"value": "Impediment"}]}
    jira_env.setattr(jft, "_read_fields", lambda key, verbose: fields)
    assert jft.main(["PROJ-1", "In Progress"]) == 8


def test_put_request_shape(jira_env, monkeypatch):
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    sent = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(jft.urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or Response())
    jft._put_issue_fields("PROJ-1", {"f": None}, "tok")
    [req] = sent
    assert (req.get_method(), req.full_url) == ("PUT", "https://jira.example/rest/api/3/issue/PROJ-1")
    assert req.get_header("Authorization").startswith("Basic ")
