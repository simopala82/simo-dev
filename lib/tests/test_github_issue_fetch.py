"""Tests for github_issue_fetch.py (the github-issues type's scope_fetch_cmd)."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("github_issue_fetch", LIB / "trackers" / "github" / "github_issue_fetch.py")
gif = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gif)


@pytest.fixture(autouse=True)
def _restore_gh_host(monkeypatch):
    """The scripts set GH_HOST for their process, which here is pytest's."""
    monkeypatch.setenv("GH_HOST", "")


ISSUE = {
    "number": 5, "title": "Search is slow", "state": "OPEN", "url": "https://github.com/owner/repo/issues/5",
    "labels": [{"name": "bug"}], "body": "It takes 5s.\n",
    "comments": [{"author": {"login": "ann"}, "createdAt": "2026-01-01T00:00:00Z", "body": "first"},
                 {"author": None, "createdAt": "2026-01-02T00:00:00Z", "body": "second"}],
}


def _fake_gh(monkeypatch, issue=ISSUE, repo_rc=0, view_rc=0):
    calls = []

    def fake(args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, repo_rc, stdout="https://github.com/owner/repo\n", stderr="no remote")
        out = issue if isinstance(issue, str) else json.dumps(issue)
        return subprocess.CompletedProcess(args, view_rc, stdout=out, stderr="not found")
    monkeypatch.setattr(gif, "run_gh", fake)
    return calls


def test_prints_the_issue_and_its_latest_comments(monkeypatch, capsys):
    calls = _fake_gh(monkeypatch)
    assert gif.main(["UP-5", "1"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("UP-5: Search is slow\nStatus: OPEN\nURL: https://github.com/owner/repo/issues/5\nLabels: bug\n\nIt takes 5s.\n")
    assert "last 1 of 2 comments" in out and "unknown, 2026-01-02T00:00:00Z:\nsecond" in out
    assert "first" not in out
    assert "owner/repo#5" in err
    assert calls[-1][:5] == ["issue", "view", "5", "--repo", "owner/repo"]


def test_zero_comments_prints_none(monkeypatch, capsys):
    _fake_gh(monkeypatch)
    assert gif.main(["UP-5", "0"]) == 0
    out = capsys.readouterr().out
    assert "second" not in out and "comments" not in out


@pytest.mark.parametrize("args", [["UP-5"], ["UP-5", "many"], ["up5", "1"]])
def test_bad_arguments_return_1_without_calling_gh(monkeypatch, args):
    calls = _fake_gh(monkeypatch)
    assert gif.main(args) == 1
    assert calls == []


@pytest.mark.parametrize("fake", [{"repo_rc": 1}, {"view_rc": 1}, {"issue": "not json"}, {"issue": {}}])
def test_gh_failure_returns_3_and_prints_nothing(monkeypatch, capsys, fake):
    _fake_gh(monkeypatch, **fake)
    assert gif.main(["UP-5", "1"]) == 3
    assert capsys.readouterr().out == ""


def test_jira_scope_runs_the_adapter_in_the_target_repo(tmp_path):
    """The repo comes from the working directory, so the MR context must fetch from --repo-root, not the caller's cwd."""
    repo, bin_dir = tmp_path / "repo", tmp_path / "bin"
    repo.mkdir()
    bin_dir.mkdir()
    (tmp_path / "issue.json").write_text(json.dumps(ISSUE))
    gh = bin_dir / "gh"
    gh.write_text(f'#!/bin/sh\nif [ "$1" = repo ]; then echo "https://github.com/owner/$(basename "$PWD")"; else cat "{tmp_path}/issue.json"; echo "$5" > "{tmp_path}/repo-used"; fi\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "tracker.json").write_text('{"UP": {"type": "github-issues"}}')
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "SIMO_DEV_TRACKER_CONFIG": str(tmp_path / "tracker.json")}
    result = subprocess.run([sys.executable, str(LIB / "jira_scope.py"), "--mode", "light", "--key", "UP-5", "--repo-root", str(repo)],
                            capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "UP-5: Search is slow" in result.stdout, result.stderr
    assert (tmp_path / "repo-used").read_text().strip() == "owner/repo"
