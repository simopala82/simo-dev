"""Tests for lib/trackers/jira/jira_comment.py (post one ticket comment, CLI then REST fallback)."""
import importlib.util
import json
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_comment.py"

spec = importlib.util.spec_from_file_location("jira_comment", LIB)
jc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jc)


@pytest.fixture(autouse=True)
def _jira_env(monkeypatch, tmp_path):
    """A site and a user for every test, never the machine's own tracker.json or `jira` login."""
    config = tmp_path / "tracker.json"
    config.write_text('{"PROJ": {"type": "jira", "url": "https://jira.example"}}')
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(config))
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    monkeypatch.delenv("DEV_FLOW_NO_JIRA", raising=False)


def test_cli_success_short_circuits_rest(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("h4. Test\n")
    monkeypatch.setattr(jc, "_post_via_cli", lambda key, f: True)
    def boom(*a, **k):
        raise AssertionError("should not call REST")
    monkeypatch.setattr(jc, "_post_via_rest", boom)
    assert jc.main(["PROJ-1", str(body)]) == 0


def test_cli_fails_falls_back_to_rest_success(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("h4. Test\n")
    monkeypatch.setattr(jc, "_post_via_cli", lambda key, f: False)
    monkeypatch.setattr(jc.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jc, "_post_via_rest", lambda key, text, token: True)
    assert jc.main(["PROJ-1", str(body)]) == 0


def test_cli_and_rest_both_fail_exits_3(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("h4. Test\n")
    monkeypatch.setattr(jc, "_post_via_cli", lambda key, f: False)
    monkeypatch.setattr(jc.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jc, "_post_via_rest", lambda key, text, token: False)
    rc = jc.main(["PROJ-1", str(body)])
    assert rc == 3
    assert "both the CLI and the REST fallback failed" in capsys.readouterr().err


def test_missing_keychain_token_exits_2(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("h4. Test\n")
    monkeypatch.setattr(jc, "_post_via_cli", lambda key, f: False)
    monkeypatch.setattr(jc.jira_auth.keychain, "get_token", lambda service, env_var: ("", f"set {env_var}"))
    with pytest.raises(SystemExit) as exc:
        jc.main(["PROJ-1", str(body)])
    assert exc.value.code == 2
    assert "set JIRA_API_TOKEN" in capsys.readouterr().err


def test_usage_error_exits_1(capsys):
    rc = jc.main(["PROJ-1"])
    assert rc == 1
    assert "usage:" in capsys.readouterr().err


def test_post_via_cli_timeout_returns_false(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("h4. Test\n")
    def timeout(*a, **k):
        raise jc.subprocess.TimeoutExpired(cmd="jira", timeout=15)
    monkeypatch.setattr(jc.subprocess, "check_call", timeout)
    assert jc._post_via_cli("PROJ-1", str(body)) is False


def test_rest_body_reads_file_content(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("h4. Exact body\n* one\n")
    monkeypatch.setattr(jc, "_post_via_cli", lambda key, f: False)
    monkeypatch.setattr(jc.jira_auth, "token", lambda: "tok")
    captured = {}
    def fake_rest(key, text, token):
        captured["text"] = text
        return True
    monkeypatch.setattr(jc, "_post_via_rest", fake_rest)
    jc.main(["PROJ-1", str(body)])
    assert captured["text"] == "h4. Exact body\n* one\n"


def test_rest_request_shape(monkeypatch):
    sent = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(jc.urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or Response())
    assert jc._post_via_rest("PROJ-1", "text", "tok") is True
    [req] = sent
    assert req.full_url == "https://jira.example/rest/api/2/issue/PROJ-1/comment"
    assert json.loads(req.data) == {"body": "text"}
    assert req.get_header("Authorization").startswith("Basic ")
    assert req.get_header("Content-type") == "application/json"
