#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tests for lib/flow_state.py: the full flow's task bindings, read-only today (plus clear_session_task)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))
import flow_state  # noqa: E402

TASK = "20261109T1712-abcd1234"


@pytest.fixture
def active(tmp_path, monkeypatch):
    d = tmp_path / "active"
    monkeypatch.setenv("SIMO_DEV_FLOW_ACTIVE_DIR", str(d))
    return d


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "-C", str(r), "init", "-q"], check=True)
    return r


def _flag(active, session, line):
    active.mkdir(parents=True, exist_ok=True)
    (active / session).write_text(line)


def test_no_task_by_default(active, tmp_path):
    assert flow_state.session_task("s1") == ""
    assert flow_state.worktree_task(str(_repo(tmp_path))) == ""


def test_a_session_flag_with_a_task_is_read(active):
    _flag(active, "s1", f"1\t{TASK}\n")
    assert flow_state.session_task("s1") == TASK


def test_a_worktree_marker_is_read_from_any_subdir(active, tmp_path):
    repo = _repo(tmp_path)
    (repo / ".git" / flow_state.MARKER_NAME).write_text(f"1\t{TASK}\n")
    sub = repo / "sub"
    sub.mkdir()
    assert flow_state.worktree_task(str(sub)) == TASK


def test_linked_worktree_marker_is_per_worktree(active, tmp_path):
    repo = _repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "i"],
                   check=True, env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(wt), "-b", "feat/x"], check=True)
    git_dir = subprocess.run(["git", "-C", str(wt), "rev-parse", "--path-format=absolute", "--git-dir"],
                             capture_output=True, text=True, check=True).stdout.strip()
    (Path(git_dir) / flow_state.MARKER_NAME).write_text(f"1\t{TASK}\n")
    assert flow_state.worktree_task(str(wt)) == TASK
    assert flow_state.worktree_task(str(repo)) == ""


def test_non_repo_path_has_no_task(active, tmp_path):
    assert flow_state.worktree_task(str(tmp_path)) == ""


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b", "../x"])
def test_unsafe_session_ids_rejected(active, bad):
    assert flow_state.session_task(bad) == ""
    assert not flow_state.clear_session_task(bad)
    assert not active.exists() or not any(active.iterdir())


def test_legacy_epoch_only_flag_holds_no_task(active):
    _flag(active, "old", "123\n")
    assert flow_state.session_task("old") == ""


def test_clear_session_task_keeps_the_flag(active):
    _flag(active, "s1", f"1\t{TASK}\n")
    assert flow_state.clear_session_task("s1")
    assert (active / "s1").is_file()
    assert flow_state.session_task("s1") == ""
    assert not flow_state.clear_session_task("missing")
