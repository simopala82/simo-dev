"""Tests for lib/trackers/jira/jira_requirements_review.py (append a draft AC block to the description ADF)."""
import importlib.util
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_requirements_review.py"

spec = importlib.util.spec_from_file_location("jira_requirements_review", LIB)
jrr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jrr)


@pytest.fixture(autouse=True)
def _jira_env(monkeypatch, tmp_path):
    """A site and a user for every test, never the machine's own tracker.json or `jira` login."""
    config = tmp_path / "tracker.json"
    config.write_text('{"PROJ": {"type": "jira", "url": "https://jira.example"}}')
    monkeypatch.setenv("SIMO_DEV_TRACKER_CONFIG", str(config))
    monkeypatch.setenv("JIRA_USER", "dev@example.com")
    monkeypatch.delenv("DEV_FLOW_NO_JIRA", raising=False)


def _existing_doc(content):
    return {"type": "doc", "version": 1, "content": content}


def test_missing_keychain_token_exits_2(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("- one\n")
    monkeypatch.setattr(jrr.jira_auth.keychain, "get_token", lambda service, env_var: ("", f"set {env_var}"))
    with pytest.raises(SystemExit) as exc:
        jrr.main(["PROJ-1", str(body)])
    assert exc.value.code == 2
    assert "set JIRA_API_TOKEN" in capsys.readouterr().err


def test_fetch_failure_exits_3(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("- one\n")
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: None)
    rc = jrr.main(["PROJ-1", str(body)])
    assert rc == 3
    assert "failed to fetch description" in capsys.readouterr().err


def test_put_failure_exits_3(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("- one\n")
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([]))
    monkeypatch.setattr(jrr, "_put_description", lambda key, desc, token: False)
    rc = jrr.main(["PROJ-1", str(body)])
    assert rc == 3
    assert "failed to update description" in capsys.readouterr().err


def test_clean_append_no_prior_block(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("- first requirement\n- second requirement\n")
    author_para = {"type": "paragraph", "content": [{"type": "text", "text": "Author's original text."}]}
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([author_para]))
    captured = {}
    def fake_put(key, desc, token):
        captured["desc"] = desc
        return True
    monkeypatch.setattr(jrr, "_put_description", fake_put)
    rc = jrr.main(["PROJ-1", str(body)])
    assert rc == 0
    content = captured["desc"]["content"]
    assert content[0] == author_para
    assert content[1]["type"] == "heading"
    assert jrr.MARKER in content[1]["content"][0]["text"]
    assert content[2]["type"] == "bulletList"
    assert len(content[2]["content"]) == 2


def test_prior_block_replaced_author_text_untouched(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("- new requirement\n")
    author_para = {"type": "paragraph", "content": [{"type": "text", "text": "Author's original text."}]}
    old_heading = {
        "type": "heading",
        "attrs": {"level": 4},
        "content": [{"type": "text", "text": f"Draft Requirements / Acceptance Criteria ({jrr.MARKER} — 2026-01-01 00:00 UTC)"}],
    }
    old_list = {"type": "bulletList", "content": [{"type": "listItem", "content": []}]}
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([author_para, old_heading, old_list]))
    captured = {}
    def fake_put(key, desc, token):
        captured["desc"] = desc
        return True
    monkeypatch.setattr(jrr, "_put_description", fake_put)
    rc = jrr.main(["PROJ-1", str(body), "--replace"])
    assert rc == 0
    content = captured["desc"]["content"]
    assert content[0] == author_para
    assert len(content) == 3
    assert content[2]["type"] == "bulletList"
    assert len(content[2]["content"]) == 1


def test_prior_block_without_replace_exits_4_and_skips_put(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("- new requirement\n")
    old_heading = {
        "type": "heading",
        "attrs": {"level": 4},
        "content": [{"type": "text", "text": f"Draft Requirements / Acceptance Criteria ({jrr.MARKER} — 2026-01-01 00:00 UTC)"}],
    }
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([old_heading]))
    calls = []
    monkeypatch.setattr(jrr, "_put_description", lambda key, desc, token: calls.append(desc) or True)
    rc = jrr.main(["PROJ-1", str(body)])
    assert rc == 4
    assert calls == []
    assert "prior requirements block" in capsys.readouterr().err


def test_replace_without_prior_block_appends(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("- one\n")
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([]))
    captured = {}
    def fake_put(key, desc, token):
        captured["desc"] = desc
        return True
    monkeypatch.setattr(jrr, "_put_description", fake_put)
    rc = jrr.main(["PROJ-1", str(body), "--replace"])
    assert rc == 0
    content = captured["desc"]["content"]
    assert content[0]["type"] == "heading"
    assert content[1]["type"] == "bulletList"


def test_bad_third_arg_is_usage_error(capsys):
    rc = jrr.main(["PROJ-1", "body.txt", "--force"])
    assert rc == 1
    assert "usage:" in capsys.readouterr().err


def test_usage_error_exits_1(capsys):
    rc = jrr.main(["PROJ-1"])
    assert rc == 1
    assert "usage:" in capsys.readouterr().err


def test_mixed_body_preserves_intro_paragraph_and_bullets(monkeypatch, tmp_path):
    body = tmp_path / "body.txt"
    body.write_text("Intro line.\n- one\n- two\n")
    monkeypatch.setattr(jrr.jira_auth, "token", lambda: "tok")
    monkeypatch.setattr(jrr, "_fetch_description", lambda key, token: _existing_doc([]))
    captured = {}
    def fake_put(key, desc, token):
        captured["desc"] = desc
        return True
    monkeypatch.setattr(jrr, "_put_description", fake_put)
    rc = jrr.main(["PROJ-1", str(body)])
    assert rc == 0
    content = captured["desc"]["content"]
    assert content[0]["type"] == "heading"
    assert content[1]["type"] == "paragraph"
    assert content[1]["content"][0]["text"] == "Intro line."
    assert content[2]["type"] == "bulletList"
    assert len(content[2]["content"]) == 2


def test_fetch_description_fallback_when_no_existing_description(monkeypatch):
    class FakeResp:
        def read(self):
            return b'{"fields": {}}'
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr(jrr.urllib.request, "urlopen", lambda req, timeout=15: FakeResp())
    result = jrr._fetch_description("PROJ-1", "tok")
    assert result == {"type": "doc", "version": 1, "content": []}
