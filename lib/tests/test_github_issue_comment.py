"""Tests for github_issue_comment.py (the github-issues type's comment_cmd)."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "trackers" / "github" / "github_issue_comment.py"

spec = importlib.util.spec_from_file_location("github_issue_comment", LIB)
gic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gic)


@pytest.fixture(autouse=True)
def _restore_gh_host(monkeypatch):
    """The scripts set GH_HOST for their process, which here is pytest's."""
    monkeypatch.setenv("GH_HOST", "")


def _fake_gh(calls, comment_rc=0, repo_rc=0):
    def fake(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, repo_rc, stdout="https://github.com/owner/repo\n", stderr="no remote" if repo_rc else "")
        return subprocess.CompletedProcess(args, comment_rc, stdout="", stderr="boom" if comment_rc else "")
    return fake


def test_usage_error_wrong_arg_count(capsys):
    assert gic.main(["UP-5"]) == 1
    assert "usage:" in capsys.readouterr().err


def test_bad_ticket_key_returns_1(monkeypatch, tmp_path, capsys):
    calls = []
    monkeypatch.setattr(gic, "run_gh", _fake_gh(calls))
    assert gic.main(["not-a-key", str(tmp_path / "body.txt")]) == 1
    assert "not a <PREFIX>-<N> ticket key" in capsys.readouterr().err
    assert calls == []


def test_posts_body_file_on_resolved_repo(monkeypatch, tmp_path, capsys):
    body = tmp_path / "body.txt"
    body.write_text("Direction\n* one\n")
    calls = []
    monkeypatch.setattr(gic, "run_gh", _fake_gh(calls))
    assert gic.main(["UP-5", str(body)]) == 0
    assert calls[-1] == ["issue", "comment", "5", "--repo", "owner/repo", "--body-file", str(body)]
    assert "owner/repo#5" in capsys.readouterr().err


def test_repo_resolution_failure_returns_3_without_commenting(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(gic, "run_gh", _fake_gh(calls, repo_rc=1))
    assert gic.main(["UP-5", str(tmp_path / "body.txt")]) == 3
    assert all(c[:2] != ["issue", "comment"] for c in calls)


def test_comment_failure_returns_3(monkeypatch, tmp_path, capsys):
    calls = []
    monkeypatch.setattr(gic, "run_gh", _fake_gh(calls, comment_rc=1))
    assert gic.main(["UP-5", str(tmp_path / "body.txt")]) == 3
    assert "boom" in capsys.readouterr().err
