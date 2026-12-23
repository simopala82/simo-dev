"""Tests for lib/trackers/jira/jira_assign.py (assign a JIRA issue to the current user via REST)."""
import importlib.util
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_assign.py"

spec = importlib.util.spec_from_file_location("jira_assign", LIB)
ja = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ja)


@pytest.fixture(autouse=True)
def _jira_env(monkeypatch, tmp_path):
    """A site and a user for every test, never the machine's own tracker.json or `jira` login."""
    config = tmp_path / "tracker.json"
    config.write_text('{"PROJ": {"type": "jira", "url": "https://jira.example"}}')
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(config))
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    monkeypatch.delenv("DEV_FLOW_NO_JIRA", raising=False)


def test_no_jira_env_var_short_circuits(monkeypatch):
    monkeypatch.setenv("DEV_FLOW_NO_JIRA", "1")
    assert ja.main(["PROJ-2"]) == 0


def test_usage_error_exits_2(capsys):
    with pytest.raises(SystemExit) as exc_info:
        ja.main([])
    assert exc_info.value.code == 2
    assert "usage:" in capsys.readouterr().err


def test_missing_keychain_token_exits_2(monkeypatch, capsys):
    monkeypatch.setattr(ja.jira_auth.keychain, "get_token", lambda service, env_var: ("", f"set {env_var}"))
    with pytest.raises(SystemExit) as exc_info:
        ja.main(["PROJ-2"])
    assert exc_info.value.code == 2
    assert "set JIRA_API_TOKEN" in capsys.readouterr().err


def test_already_assigned_is_noop(monkeypatch, capsys):
    monkeypatch.setattr(ja.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(ja, "_current_account_id", lambda key, token: "acc-1")
    monkeypatch.setattr(ja, "_current_assignee", lambda key, token: "acc-1")
    def boom(*a, **k):
        raise AssertionError("should not re-assign when already assigned to me")
    monkeypatch.setattr(ja, "_assign", boom)
    assert ja.main(["PROJ-2"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_assigns_when_unassigned(monkeypatch, capsys):
    monkeypatch.setattr(ja.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(ja, "_current_account_id", lambda key, token: "acc-1")
    monkeypatch.setattr(ja, "_current_assignee", lambda key, token: None)
    calls = []
    monkeypatch.setattr(ja, "_assign", lambda key, account_id, token: calls.append((key, account_id)))
    assert ja.main(["PROJ-2"]) == 0
    assert calls == [("PROJ-2", "acc-1")]
    assert "PROJ-2 is now assigned" in capsys.readouterr().err


def test_assigns_when_assigned_to_someone_else(monkeypatch, capsys):
    monkeypatch.setattr(ja.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(ja, "_current_account_id", lambda key, token: "acc-1")
    monkeypatch.setattr(ja, "_current_assignee", lambda key, token: "acc-9")
    calls = []
    monkeypatch.setattr(ja, "_assign", lambda key, account_id, token: calls.append((key, account_id)))
    assert ja.main(["PROJ-2"]) == 0
    assert calls == [("PROJ-2", "acc-1")]


def test_dry_run_does_not_assign(monkeypatch, capsys):
    monkeypatch.setattr(ja.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(ja, "_current_account_id", lambda key, token: "acc-1")
    monkeypatch.setattr(ja, "_current_assignee", lambda key, token: None)
    def boom(*a, **k):
        raise AssertionError("dry-run must not assign anything")
    monkeypatch.setattr(ja, "_assign", boom)
    assert ja.main(["PROJ-2", "--dry-run"]) == 0
    assert "DRY-RUN" in capsys.readouterr().err


def test_assign_payload_shape():
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["body"] = req.data
        return FakeResponse()

    import urllib.request as ur
    orig = ur.urlopen
    ur.urlopen = fake_urlopen
    try:
        ja._assign("PROJ-2", "acc-1", "tok")
    finally:
        ur.urlopen = orig

    payload = json.loads(captured["body"])
    assert payload["accountId"] == "acc-1"
    assert captured["method"] == "PUT"
    assert captured["url"] == "https://jira.example/rest/api/3/issue/PROJ-2/assignee"


def _http_error(code=404, body=b""):
    import io
    return urllib.error.HTTPError(url="x", code=code, msg="Not Found", hdrs=None, fp=io.BytesIO(body))


def test_current_account_id_http_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise _http_error()
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        ja._current_account_id("PROJ-1", "tok")
    assert exc_info.value.code == 3
    assert "HTTP 404" in capsys.readouterr().err


def test_assign_http_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise _http_error(code=400)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        ja._assign("PROJ-2", "acc-1", "tok")
    assert exc_info.value.code == 3
    assert "HTTP 400" in capsys.readouterr().err
