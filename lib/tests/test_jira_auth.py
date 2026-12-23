"""Tests for lib/trackers/jira/jira_auth.py (site, user and token of the Jira scripts)."""
import base64
import importlib.util
import json
import os
import stat
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_auth.py"
spec = importlib.util.spec_from_file_location("jira_auth", LIB)
auth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth)


@pytest.fixture(autouse=True)
def _fresh_user_cache():
    auth.jira_user.cache_clear()
    yield
    auth.jira_user.cache_clear()


def _fake_jira(tmp_path, monkeypatch, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "jira"
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def test_env_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    _fake_jira(tmp_path, monkeypatch, 'echo other@example.com\n')
    assert auth.jira_user() == "dev@example.com"


def test_falls_back_to_jira_cli_login(monkeypatch, tmp_path):
    monkeypatch.delenv("JIRA_USER", raising=False)
    _fake_jira(tmp_path, monkeypatch, 'echo "  cli@example.com  "\n')
    assert auth.jira_user() == "cli@example.com"


def test_no_user_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("JIRA_USER", raising=False)
    _fake_jira(tmp_path, monkeypatch, "exit 1\n")
    with pytest.raises(SystemExit) as exc:
        auth.basic_credentials("tok")
    assert exc.value.code == 2
    assert "JIRA_USER" in capsys.readouterr().err


def test_no_jira_cli_on_path_gives_no_user(monkeypatch, tmp_path):
    monkeypatch.delenv("JIRA_USER", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert auth.jira_user() == ""


def test_user_is_resolved_once_per_process(monkeypatch, tmp_path):
    monkeypatch.delenv("JIRA_USER", raising=False)
    calls = tmp_path / "calls"
    _fake_jira(tmp_path, monkeypatch, f'echo x >> "{calls}"\necho cli@example.com\n')
    assert auth.jira_user() == auth.jira_user() == "cli@example.com"
    assert calls.read_text().count("x") == 1


def test_basic_credentials_encodes_user_and_token(monkeypatch):
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    assert base64.b64decode(auth.basic_credentials("tok")).decode() == "dev@example.com:tok"


@pytest.fixture
def config(monkeypatch, tmp_path):
    """Write tracker.json; no `jira` CLI config unless a test adds one."""
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(tmp_path / "tracker.json"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("JIRA_CONFIG_FILE", raising=False)
    return lambda entry: (tmp_path / "tracker.json").write_text(json.dumps({"PROJ": entry}))


def _cli_config(path, server):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"auth_type: basic\nproject:\n    server: https://nested.example\nserver: {server}\n")


def test_host_is_the_url_field(config, tmp_path):
    config({"url": "https://jira.example/"})
    _cli_config(tmp_path / "xdg/.jira/.config.yml", "https://cli.example")
    assert auth.jira_host("PROJ-1") == "https://jira.example"


@pytest.mark.parametrize("server", ["https://cli.example", '"https://cli.example"', "https://cli.example/"])
def test_host_falls_back_to_the_jira_cli_server(config, tmp_path, server):
    config({"type": "jira"})
    _cli_config(tmp_path / "xdg/.jira/.config.yml", server)
    assert auth.jira_host("PROJ-1") == "https://cli.example"


def test_jira_config_file_env_names_the_cli_config(config, monkeypatch, tmp_path):
    _cli_config(tmp_path / "other.yml", "https://other.example")
    monkeypatch.setenv("JIRA_CONFIG_FILE", str(tmp_path / "other.yml"))
    assert auth.jira_host("PROJ-1") == "https://other.example"


def test_no_host_exits_2_and_says_how_to_set_it(config, capsys):
    config({"type": "jira"})
    with pytest.raises(SystemExit) as exc:
        auth.jira_host("PROJ-1")
    assert exc.value.code == 2
    assert "set PROJ url" in capsys.readouterr().err


def test_fallback_fills_only_what_the_entry_lacks(config, monkeypatch):
    monkeypatch.setattr(auth, "FALLBACK", {"": {"url": "https://all.example"}, "PROJ": {"blocked_field": "f1"}})
    config({})
    assert auth.settings("PROJ-1") == {"url": "https://all.example", "blocked_field": "f1"}
    assert auth.settings("OTHER-1") == {"url": "https://all.example"}
    config({"url": "https://jira.example"})
    assert auth.jira_host("proj-1") == "https://jira.example"


def test_token_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "tok")
    assert auth.token() == "tok"
