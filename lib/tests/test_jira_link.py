"""Tests for lib/trackers/jira/jira_link.py (create a "blocks" issue link via REST)."""
import importlib.util
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_link.py"

spec = importlib.util.spec_from_file_location("jira_link", LIB)
jl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jl)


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
    assert jl.main(["PROJ-2", "PROJ-1"]) == 0


def test_usage_error_exits_2(capsys):
    with pytest.raises(SystemExit) as exc_info:
        jl.main(["PROJ-2"])
    assert exc_info.value.code == 2
    assert "usage:" in capsys.readouterr().err


def test_missing_keychain_token_exits_2(monkeypatch, capsys):
    monkeypatch.setattr(jl.jira_auth.keychain, "get_token", lambda service, env_var: ("", f"set {env_var}"))
    with pytest.raises(SystemExit) as exc_info:
        jl.main(["PROJ-2", "PROJ-1"])
    assert exc_info.value.code == 2
    assert "set JIRA_API_TOKEN" in capsys.readouterr().err


def test_existing_link_is_noop(monkeypatch, capsys):
    monkeypatch.setattr(jl.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jl, "_existing_link", lambda blocked, blocker, token, verbose: True)
    def boom(*a, **k):
        raise AssertionError("should not create a link that already exists")
    monkeypatch.setattr(jl, "_create_link", boom)
    assert jl.main(["PROJ-2", "PROJ-1"]) == 0
    assert "no-op" in capsys.readouterr().err


def test_creates_link_with_correct_inward_outward(monkeypatch, capsys):
    monkeypatch.setattr(jl.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jl, "_existing_link", lambda blocked, blocker, token, verbose: False)
    calls = []
    monkeypatch.setattr(jl, "_create_link", lambda blocked, blocker, token: calls.append((blocked, blocker)))
    assert jl.main(["PROJ-2", "PROJ-1"]) == 0
    assert calls == [("PROJ-2", "PROJ-1")]
    assert "PROJ-2 is now blocked by PROJ-1" in capsys.readouterr().err


def test_dry_run_does_not_create(monkeypatch, capsys):
    monkeypatch.setattr(jl.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jl, "_existing_link", lambda blocked, blocker, token, verbose: False)
    def boom(*a, **k):
        raise AssertionError("dry-run must not create anything")
    monkeypatch.setattr(jl, "_create_link", boom)
    assert jl.main(["PROJ-2", "PROJ-1", "--dry-run"]) == 0
    assert "DRY-RUN" in capsys.readouterr().err


def test_issue_link_payload_shape():
    """POST semantics: inwardIssue = blocker, outwardIssue = blocked (opposite of what the names suggest)."""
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
        jl._create_link("PROJ-2", "PROJ-1", "tok")
    finally:
        ur.urlopen = orig

    import json as jsonlib
    payload = jsonlib.loads(captured["body"])
    assert payload["type"]["name"] == "Blocks"
    assert payload["inwardIssue"]["key"] == "PROJ-1"
    assert payload["outwardIssue"]["key"] == "PROJ-2"
    assert captured["method"] == "POST"
    assert captured["url"] == "https://jira.example/rest/api/3/issueLink"


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def _issuelinks_body(links: list[dict]) -> bytes:
    return json.dumps({"fields": {"issuelinks": links}}).encode()


def test_existing_link_matches_observed_get_shape(monkeypatch):
    """Shape observed live 2026-09-29 on the blocked issue: the blocker sits under inwardIssue."""
    body = _issuelinks_body([
        {"type": {"name": "Relates", "inward": "relates to", "outward": "relates to"}, "outwardIssue": {"key": "PROJ-9"}},
        {"type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}, "inwardIssue": {"key": "PROJ-1"}},
    ])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is True


def test_existing_link_inverse_relation_does_not_match(monkeypatch):
    """outwardIssue == blocker on the blocked issue's view means PROJ-2 blocks PROJ-1 -- the opposite link."""
    body = _issuelinks_body([{"type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}, "outwardIssue": {"key": "PROJ-1"}}])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is False


def test_existing_link_realistic_body_no_match_wrong_type(monkeypatch):
    """A "Relates" link to the same key is not a "Blocks" link -- must not match."""
    body = _issuelinks_body([{"type": {"name": "Relates", "inward": "relates to", "outward": "relates to"}, "inwardIssue": {"key": "PROJ-1"}}])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is False


def test_existing_link_realistic_body_no_match_wrong_key(monkeypatch):
    body = _issuelinks_body([{"type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}, "inwardIssue": {"key": "PROJ-9"}}])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is False


def test_existing_link_null_inward_issue_does_not_crash(monkeypatch):
    body = _issuelinks_body([{"type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}, "inwardIssue": None}])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is False


def test_existing_link_no_issuelinks_returns_false(monkeypatch):
    body = _issuelinks_body([])
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(body))
    assert jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False) is False


class _FakeJira:
    """Stores POSTed links with Jira's verified POST semantics (inwardIssue = blocker) and serves GET views of them."""

    def __init__(self):
        self.links = []

    def urlopen(self, req, timeout=None):
        if req.get_method() == "POST":
            p = json.loads(req.data)
            self.links.append((p["type"]["name"], p["inwardIssue"]["key"], p["outwardIssue"]["key"]))
            return _FakeResponse(b"")
        key = req.full_url.split("/issue/")[1].split("?")[0]
        view = []
        for name, blocker, blocked in self.links:
            if key == blocked:
                view.append({"type": {"name": name}, "inwardIssue": {"key": blocker}})
            elif key == blocker:
                view.append({"type": {"name": name}, "outwardIssue": {"key": blocked}})
        return _FakeResponse(_issuelinks_body(view))


def test_round_trip_second_run_is_noop(monkeypatch):
    jira = _FakeJira()
    monkeypatch.setattr(urllib.request, "urlopen", jira.urlopen)
    monkeypatch.setattr(jl.jira_auth, "token", lambda: "tok")
    assert jl.main(["PROJ-2", "PROJ-1"]) == 0
    assert jl.main(["PROJ-2", "PROJ-1"]) == 0
    assert jira.links == [("Blocks", "PROJ-1", "PROJ-2")]


def _http_error(code=404, body=b""):
    import io
    return urllib.error.HTTPError(url="x", code=code, msg="Not Found", hdrs=None, fp=io.BytesIO(body))


def test_existing_link_http_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise _http_error()
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False)
    assert exc_info.value.code == 3
    assert "HTTP 404" in capsys.readouterr().err


def test_existing_link_url_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise urllib.error.URLError("network down")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        jl._existing_link("PROJ-2", "PROJ-1", "tok", verbose=False)
    assert exc_info.value.code == 3
    assert "network error" in capsys.readouterr().err


def test_create_link_http_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise _http_error(code=400)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        jl._create_link("PROJ-2", "PROJ-1", "tok")
    assert exc_info.value.code == 3
    assert "HTTP 400" in capsys.readouterr().err


def test_create_link_url_error_exits_3(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise urllib.error.URLError("network down")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as exc_info:
        jl._create_link("PROJ-2", "PROJ-1", "tok")
    assert exc_info.value.code == 3
    assert "network error" in capsys.readouterr().err
