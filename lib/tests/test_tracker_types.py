"""Tests for tracker_config.py's `type` field: the built-in trackers' defaults and their override."""
import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent
spec = importlib.util.spec_from_file_location("tracker_config", PLUGIN_ROOT / "lib" / "tracker_config.py")
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)


def _config(tmp_path, entry):
    path = tmp_path / "tracker.json"
    path.write_text(json.dumps({"PROJ": entry}))
    return path


@pytest.mark.parametrize("tracker_type", sorted(tc.TRACKER_TYPES))
def test_every_default_command_names_a_shipped_script(tracker_type):
    commands = {f: v for f, v in tc.TRACKER_TYPES[tracker_type].items() if f.endswith("_cmd")}
    assert commands
    for field, value in commands.items():
        program, script = tc.command_argv(value)
        assert program == "python3" and Path(script).is_file(), (field, script)


@pytest.mark.parametrize("tracker_type", sorted(tc.TRACKER_TYPES))
def test_every_default_is_a_known_field(tracker_type):
    assert set(tc.TRACKER_TYPES[tracker_type]) <= set(tc.FIELDS)


def test_type_alone_supplies_the_defaults(tmp_path):
    path = _config(tmp_path, {"type": "github-issues"})
    assert tc.get_field("PROJ", "transition_cmd", path).endswith("/github/github_issue_transition.py")
    assert tc.get_field("PROJ", "post_merge_state", path) == "Closed"
    assert tc.get_field("PROJ", "supports_subtasks", path) == "true"
    assert tc.ticket_line("PROJ-7", path) == "\nCloses #7\n"


def test_azure_boards_defaults(tmp_path):
    path = _config(tmp_path, {"type": "azure-boards", "url": "https://dev.azure.com/acme/shop/"})
    assert tc.get_field("PROJ", "create_skill", path) == "simo-dev:azure-boards"
    assert tc.get_field("PROJ", "supports_subtasks", path) == "true"
    assert tc.get_field("PROJ", "browse_url", path) == "https://dev.azure.com/acme/shop/_workitems/edit/{number}"
    assert tc.ticket_line("PROJ-7", path) == "\n#7\n"


def test_explicit_field_wins_over_the_type_default(tmp_path):
    path = _config(tmp_path, {"type": "jira", "transition_cmd": "my-move"})
    assert tc.get_field("PROJ", "transition_cmd", path) == "my-move"
    assert tc.get_field("PROJ", "comment_cmd", path).endswith("/jira/jira_comment.py")


def test_explicit_empty_or_false_switches_a_default_off(tmp_path):
    path = _config(tmp_path, {"type": "github-issues", "create_skill": "", "supports_subtasks": False})
    assert tc.get_field("PROJ", "create_skill", path) == ""
    assert tc.get_field("PROJ", "supports_subtasks", path) == "false"


def test_no_type_means_no_defaults(tmp_path):
    path = _config(tmp_path, {"fetch_skill": "team:tracker"})
    assert tc.get_field("PROJ", "transition_cmd", path) == ""


def test_unknown_type_in_the_file_warns_and_gives_no_defaults(tmp_path, capsys):
    path = _config(tmp_path, {"type": "jirra"})
    assert tc.get_field("PROJ", "transition_cmd", path) == ""
    err = capsys.readouterr().err
    assert "jirra" in err and "github-issues" in err


def test_jira_browse_url_needs_the_url_field(tmp_path):
    assert tc.get_field("PROJ", "browse_url", _config(tmp_path, {"type": "jira"})) == ""
    path = _config(tmp_path, {"type": "jira", "url": "https://tracker.example/"})
    assert tc.get_field("PROJ", "browse_url", path) == "https://tracker.example/browse/{key}"


def test_set_refuses_an_unknown_type(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        tc.set_field("PROJ", "type", "jirra", tmp_path / "tracker.json")
    assert exc.value.code == 2
    assert "github-issues" in capsys.readouterr().err


def test_states_roundtrip_as_json(tmp_path):
    path = tmp_path / "tracker.json"
    states = [["To Do"], ["In Progress"], ["Code Review", "Peer Review"], ["Done"]]
    tc.set_field("PROJ", "states", json.dumps(states), path)
    assert json.loads(path.read_text())["PROJ"]["states"] == states
    assert json.loads(tc.get_field("PROJ", "states", path)) == states


@pytest.mark.parametrize("value", ["not json", '"To Do"', '["To Do"]', "[[]]", "[[1]]", "[]", '[["To Do"], ["Done"]]', '[["In Progress"], ["Resolved"], ["Closed"]]'])
def test_set_refuses_malformed_states(tmp_path, value):
    with pytest.raises(SystemExit) as exc:
        tc.set_field("PROJ", "states", value, tmp_path / "tracker.json")
    assert exc.value.code == 2


@pytest.mark.parametrize("value", ["not json", '"customfield_1"', "[1]"])
def test_set_refuses_malformed_blocked_reason_fields(tmp_path, value):
    with pytest.raises(SystemExit) as exc:
        tc.set_field("PROJ", "blocked_reason_fields", value, tmp_path / "tracker.json")
    assert exc.value.code == 2


def test_run_hands_its_config_file_to_the_command(tmp_path, capfd):
    script = tmp_path / "show.py"
    script.write_text("import os; print(os.environ['SIMO_DEV_TRACKER_CONFIG'])\n")
    path = _config(tmp_path, {"comment_cmd": f"python3 {script}"})
    assert tc.run_field("PROJ", "comment_cmd", [], path) == 0
    assert capfd.readouterr().out.strip() == str(path)


def test_run_treats_a_declined_command_as_unconfigured(tmp_path, capsys):
    path = tmp_path / "tracker.json"
    tc.set_field("PROJ", "scope_fetch_cmd", "-", path)
    assert tc.run_field("PROJ", "scope_fetch_cmd", ["PROJ-1", "10"], path) == 0
    assert capsys.readouterr() == ("", "")


def test_states_accept_any_spelling_the_transition_script_accepts(tmp_path):
    path = tmp_path / "tracker.json"
    tc.set_field("PROJ", "states", '[["Todo"], ["In-Progress"], ["Done"]]', path)
    assert tc.get_entry("PROJ", path)["states"][1] == ["In-Progress"]


@pytest.mark.parametrize("field", ["type", "states", "blocked_field", "blocked_reason_fields", "url"])
def test_an_empty_value_clears_a_field(tmp_path, field):
    path = tmp_path / "tracker.json"
    value = {"type": "jira", "states": '[["In Progress"], ["Done"]]', "blocked_reason_fields": '["f1"]'}.get(field, "x")
    tc.set_field("PROJ", field, value, path)
    tc.set_field("PROJ", field, "", path)
    assert tc.get_field("PROJ", field, path) == ""
