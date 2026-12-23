"""Tests for lib/tracker_config.py (global tracker adapter config)."""
import importlib.util
import json
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "tracker_config.py"

spec = importlib.util.spec_from_file_location("tracker_config", LIB)
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)


def test_get_absent_prefix_returns_empty(tmp_path):
    path = tmp_path / "tracker.json"
    assert tc.get_field("ACME", "fetch_skill", path) == ""


def test_get_absent_field_returns_empty(tmp_path):
    path = tmp_path / "tracker.json"
    path.write_text(json.dumps({"ACME": {"fetch_skill": "team:jira-ops"}}))
    assert tc.get_field("ACME", "transition_cmd", path) == ""


def test_set_then_get_roundtrip(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "fetch_skill", "team:jira-ops", path)
    assert tc.get_field("ACME", "fetch_skill", path) == "team:jira-ops"


def test_set_creates_parent_dir(tmp_path):
    path = tmp_path / "nested" / "tracker.json"
    tc.set_field("ACME", "fetch_skill", "team:jira-ops", path)
    assert path.exists()


def test_prefix_is_uppercased(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("acme", "fetch_skill", "team:jira-ops", path)
    assert tc.get_field("ACME", "fetch_skill", path) == "team:jira-ops"


def test_set_second_field_preserves_first(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "fetch_skill", "team:jira-ops", path)
    tc.set_field("ACME", "transition_cmd", "python3 /x.py", path)
    assert tc.get_field("ACME", "fetch_skill", path) == "team:jira-ops"
    assert tc.get_field("ACME", "transition_cmd", path) == "python3 /x.py"


def test_scope_fetch_cmd_roundtrip(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "scope_fetch_cmd", "python3 /x/jira_scope_fetch.py", path)
    assert tc.get_field("ACME", "scope_fetch_cmd", path) == "python3 /x/jira_scope_fetch.py"


def test_supports_subtasks_true(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "supports_subtasks", "true", path)
    assert tc.get_field("ACME", "supports_subtasks", path) == "true"


def test_supports_subtasks_invalid_value_exits_2(tmp_path):
    path = tmp_path / "tracker.json"
    import pytest
    with pytest.raises(SystemExit) as exc:
        tc.set_field("ACME", "supports_subtasks", "yes", path)
    assert exc.value.code == 2


def test_get_invalid_existing_json_exits_1(tmp_path):
    path = tmp_path / "tracker.json"
    path.write_text("{not json")
    import pytest
    with pytest.raises(SystemExit) as exc:
        tc.get_field("ACME", "fetch_skill", path)
    assert exc.value.code == 1


def test_cli_get_prints_empty_and_exits_0(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    rc = tc.main(["get", "ACME", "fetch_skill", "--config", str(path)])
    assert rc == 0
    assert capsys.readouterr().out == ""


def test_cli_set_then_cli_get(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    assert tc.main(["set", "ACME", "fetch_skill", "team:jira-ops", "--config", str(path)]) == 0
    assert tc.main(["get", "ACME", "fetch_skill", "--config", str(path)]) == 0
    assert capsys.readouterr().out == "team:jira-ops"


def test_config_path_env_override(monkeypatch, tmp_path):
    target = tmp_path / "custom.json"
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(target))
    assert tc.config_path() == target


def test_config_path_default_no_override(monkeypatch):
    monkeypatch.delenv("SIMO_DEV_TRACKER_CONFIG", raising=False)
    assert tc.config_path() == Path.home() / ".claude" / "simo-dev" / "tracker.json"


def test_run_field_empty_cmd_is_noop(tmp_path):
    path = tmp_path / "tracker.json"
    assert tc.run_field("ACME", "transition_cmd", ["KEY", "State"], path) == 0


def test_run_field_splits_and_invokes(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    target = tmp_path / "echo_args.py"
    target.write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
    tc.set_field("ACME", "transition_cmd", f"python3 {target}", path)
    rc = tc.run_field("ACME", "transition_cmd", ["KEY-1", "CodeReview", "--leaf-only"], path)
    assert rc == 0
    assert capfd.readouterr().out.strip() == "KEY-1 CodeReview --leaf-only"


def test_run_field_propagates_nonzero_exit(tmp_path):
    path = tmp_path / "tracker.json"
    target = tmp_path / "fail.py"
    target.write_text("import sys\nsys.exit(3)\n")
    tc.set_field("ACME", "transition_cmd", f"python3 {target}", path)
    assert tc.run_field("ACME", "transition_cmd", [], path) == 3


def test_run_field_malformed_quoting_exits_1(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "transition_cmd", 'python3 "unterminated', path)
    rc = tc.run_field("ACME", "transition_cmd", [], path)
    assert rc == 1
    assert "not a valid shell command" in capsys.readouterr().err


def test_run_field_whitespace_only_cmd_exits_1(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "transition_cmd", "   ", path)
    rc = tc.run_field("ACME", "transition_cmd", [], path)
    assert rc == 1
    assert "not a valid shell command" in capsys.readouterr().err


def test_run_field_missing_executable_exits_1(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "transition_cmd", "/no/such/binary-xyz", path)
    rc = tc.run_field("ACME", "transition_cmd", [], path)
    assert rc == 1
    assert "not found" in capsys.readouterr().err


def _cwd_printer(tmp_path, path):
    target = tmp_path / "print_cwd.py"
    target.write_text("import os\nprint(os.getcwd())\n")
    tc.set_field("PROJ", "comment_cmd", f"python3 {target}", path)


def test_run_field_runs_the_command_in_the_given_cwd(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    _cwd_printer(tmp_path, path)
    repo = tmp_path / "repo"
    repo.mkdir()
    assert tc.run_field("PROJ", "comment_cmd", [], path, cwd=str(repo)) == 0
    assert capfd.readouterr().out.strip() == str(repo.resolve())


def test_run_field_without_cwd_inherits_the_process_cwd(tmp_path, capfd, monkeypatch):
    path = tmp_path / "tracker.json"
    _cwd_printer(tmp_path, path)
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    assert tc.run_field("PROJ", "comment_cmd", [], path) == 0
    assert capfd.readouterr().out.strip() == str(here.resolve())


def test_run_field_missing_cwd_exits_1_and_names_the_dir(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    _cwd_printer(tmp_path, path)
    missing = tmp_path / "nope"
    assert tc.run_field("PROJ", "comment_cmd", [], path, cwd=str(missing)) == 1
    out = capfd.readouterr()
    assert out.out == ""
    assert f"--cwd {str(missing)!r} is not a directory" in out.err


def test_run_field_empty_cwd_exits_1_not_as_a_missing_command(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    _cwd_printer(tmp_path, path)
    assert tc.run_field("PROJ", "comment_cmd", [], path, cwd="") == 1
    err = capfd.readouterr().err
    assert "--cwd '' is not a directory" in err and "not found" not in err


def test_run_field_unconfigured_with_missing_cwd_stays_a_noop(tmp_path):
    path = tmp_path / "tracker.json"
    assert tc.run_field("PROJ", "comment_cmd", [], path, cwd=str(tmp_path / "nope")) == 0


def test_cli_run_cwd_runs_the_command_there(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    _cwd_printer(tmp_path, path)
    repo = tmp_path / "repo"
    repo.mkdir()
    assert tc.main(["run", "--config", str(path), "--cwd", str(repo), "PROJ", "comment_cmd", "PROJ-1"]) == 0
    assert capfd.readouterr().out.strip() == str(repo.resolve())


def test_run_field_expands_plugin_root(tmp_path, capfd, monkeypatch):
    path = tmp_path / "tracker.json"
    root = tmp_path / "plugin dir"
    (root / "private").mkdir(parents=True)
    (root / "private" / "echo_args.py").write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
    monkeypatch.setattr(tc, "PLUGIN_ROOT", root)
    tc.set_field("ACME", "transition_cmd", 'python3 "{plugin_root}/private/echo_args.py"', path)
    rc = tc.run_field("ACME", "transition_cmd", ["KEY-1", "{plugin_root}"], path)
    assert rc == 0
    assert capfd.readouterr().out.strip() == "KEY-1 {plugin_root}"


def test_command_argv_without_placeholder_is_plain_split():
    assert tc.command_argv("python3 /a/b.py --x 'y z'") == ["python3", "/a/b.py", "--x", "y z"]


def test_plugin_root_is_this_plugins_root():
    assert (tc.PLUGIN_ROOT / "lib" / "tracker_config.py").is_file()


def test_cli_run_empty_cmd_exits_0(tmp_path):
    path = tmp_path / "tracker.json"
    assert tc.main(["run", "--config", str(path), "ACME", "transition_cmd", "KEY", "State"]) == 0


def test_cli_run_invokes_and_forwards_args(tmp_path, capfd):
    path = tmp_path / "tracker.json"
    target = tmp_path / "echo_args.py"
    target.write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
    tc.main(["set", "ACME", "transition_cmd", f"python3 {target}", "--config", str(path)])
    rc = tc.main(["run", "--config", str(path), "ACME", "transition_cmd", "KEY-1", "CodeReview", "--leaf-only"])
    assert rc == 0
    assert capfd.readouterr().out.strip() == "KEY-1 CodeReview --leaf-only"


def test_set_rejects_versioned_plugin_cache_path(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    pinned = "python3 /Users/x/.claude/plugins/cache/simo-local/simo-dev/0.1.140/lib/jira_forward_transition.py"
    import pytest
    with pytest.raises(SystemExit) as exc:
        tc.set_field("ACME", "transition_cmd", pinned, path)
    assert exc.value.code == 2
    assert "versioned plugin cache path" in capsys.readouterr().err


def test_set_rejects_versioned_plugin_cache_path_in_scope_fetch_cmd(tmp_path):
    path = tmp_path / "tracker.json"
    pinned = "python3 /Users/x/.claude/plugins/cache/simo-local/simo-dev/0.1.140/lib/jira_scope_fetch.py"
    import pytest
    with pytest.raises(SystemExit) as exc:
        tc.set_field("ACME", "scope_fetch_cmd", pinned, path)
    assert exc.value.code == 2


def test_set_rejects_versioned_plugin_cache_path_generic_marketplace(tmp_path):
    path = tmp_path / "tracker.json"
    pinned = "python3 /Users/x/.claude/plugins/cache/some-other-marketplace/some-plugin/2.3.10/lib/thing.py"
    import pytest
    with pytest.raises(SystemExit) as exc:
        tc.set_field("ACME", "transition_cmd", pinned, path)
    assert exc.value.code == 2


def test_set_accepts_source_working_tree_path(tmp_path):
    path = tmp_path / "tracker.json"
    stable = "python3 /Users/x/projects/myrepo/.claude/local-marketplace/simo-dev/lib/jira_forward_transition.py"
    tc.set_field("ACME", "transition_cmd", stable, path)
    assert tc.get_field("ACME", "transition_cmd", path) == stable


def test_set_accepts_near_miss_cache_mentions(tmp_path):
    path = tmp_path / "tracker.json"
    no_version = "python3 /Users/x/.claude/plugins/cache/simo-local/simo-dev/lib/jira_forward_transition.py"
    tc.set_field("ACME", "transition_cmd", no_version, path)
    assert tc.get_field("ACME", "transition_cmd", path) == no_version

    path2 = tmp_path / "tracker2.json"
    prose_mention = "the cache dir 0.1.140 was cleaned up, see docs"
    tc.set_field("ACME", "fetch_skill", prose_mention, path2)
    assert tc.get_field("ACME", "fetch_skill", path2) == prose_mention


def test_set_rejected_value_is_not_persisted(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "fetch_skill", "team:jira-ops", path)
    pinned = "python3 /Users/x/.claude/plugins/cache/simo-local/simo-dev/0.1.140/lib/jira_forward_transition.py"
    import pytest
    with pytest.raises(SystemExit):
        tc.set_field("ACME", "transition_cmd", pinned, path)
    assert tc.get_field("ACME", "transition_cmd", path) == ""
    assert tc.get_field("ACME", "fetch_skill", path) == "team:jira-ops"


def test_comment_cmd_roundtrip(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "comment_cmd", "python3 /x/jira_comment.py", path)
    assert tc.get_field("ACME", "comment_cmd", path) == "python3 /x/jira_comment.py"


def test_link_cmd_roundtrip(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("ACME", "link_cmd", "python3 /x/jira_link.py", path)
    assert tc.get_field("ACME", "link_cmd", path) == "python3 /x/jira_link.py"


def test_assign_cmd_roundtrip(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    assert tc.main(["set", "ACME", "assign_cmd", "python3 /x/jira_assign.py", "--config", str(path)]) == 0
    assert tc.main(["get", "ACME", "assign_cmd", "--config", str(path)]) == 0
    assert capsys.readouterr().out == "python3 /x/jira_assign.py"


def test_requirements_review_cmd_roundtrip(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    assert tc.main(["set", "ACME", "requirements_review_cmd", "python3 /x/jira_requirements_review.py", "--config", str(path)]) == 0
    assert tc.main(["get", "ACME", "requirements_review_cmd", "--config", str(path)]) == 0
    assert capsys.readouterr().out == "python3 /x/jira_requirements_review.py"


@pytest.mark.parametrize("field", ["post_merge_state_no_deploy", "next_subtask_cmd"])
def test_the_retired_full_flow_fields_are_refused(tmp_path, field):
    with pytest.raises(SystemExit) as exc:
        tc.main(["get", "ACME", field, "--config", str(tmp_path / "tracker.json")])
    assert exc.value.code == 2


def test_browse_url_roundtrips_through_the_cli(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    template = "https://tracker.example/browse/{key}"
    assert tc.main(["set", "AB", "browse_url", template, "--config", str(path)]) == 0
    assert tc.main(["get", "AB", "browse_url", "--config", str(path)]) == 0
    assert capsys.readouterr().out == template


def test_ticket_line_renders_key_and_number(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("AB", "pr_body_ticket_line", "Closes #{number} ({key})", path)
    assert tc.main(["ticket-line", "AB-42", "--config", str(path)]) == 0
    assert capsys.readouterr().out == "\nCloses #42 (AB-42)\n"


def test_ticket_line_unconfigured_prints_nothing(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("AB", "fetch_skill", "x", path)
    assert tc.main(["ticket-line", "AB-42", "--config", str(path)]) == 0
    assert capsys.readouterr().out == ""


def test_ticket_line_empty_key_prints_nothing(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("AB", "pr_body_ticket_line", "Closes #{number}", path)
    assert tc.main(["ticket-line", "", "--config", str(path)]) == 0
    assert capsys.readouterr().out == ""


def test_ticket_line_lowercase_key_matches_prefix(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("AB", "pr_body_ticket_line", "Closes #{number}", path)
    assert tc.main(["ticket-line", "ab-42", "--config", str(path)]) == 0
    assert capsys.readouterr().out == "\nCloses #42\n"


def test_ticket_line_non_numeric_suffix_prints_nothing(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("AB", "pr_body_ticket_line", "Closes #{number}", path)
    for key in ("AB", "AB-", "AB-7 extra"):
        assert tc.main(["ticket-line", key, "--config", str(path)]) == 0
    assert capsys.readouterr().out == ""


def test_ticket_line_invalid_config_exits_1(tmp_path):
    path = tmp_path / "tracker.json"
    path.write_text("{not json")
    try:
        tc.main(["ticket-line", "AB-1", "--config", str(path)])
    except SystemExit as e:
        assert e.code == 1
    else:
        raise AssertionError("expected SystemExit(1)")
