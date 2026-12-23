"""Tests for lib/trackers/jira/jira_scope_fetch.py."""
import os
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "trackers" / "jira" / "jira_scope_fetch.py"
FAKE = Path(__file__).resolve().parent / "fixtures" / "fake_jira.py"


def run_adapter(args, extra_env=None):
    env = dict(os.environ)
    env["DEV_REVIEW_JIRA_BIN"] = f"{sys.executable} {FAKE}"
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(
        [sys.executable, str(LIB)] + args,
        capture_output=True, text=True, env=env,
    )
    return result.returncode, result.stdout, result.stderr


def test_prints_plain_view_with_comment_count():
    rc, out, err = run_adapter(["PROJ-1234", "0"])
    assert rc == 0, err
    assert "PROJ-1234: Canned summary" in out
    assert "comments_shown=0" in out


def test_passes_comments_count_through():
    rc, out, err = run_adapter(["PROJ-1234", "10"])
    assert rc == 0, err
    assert "comments_shown=10" in out


def test_jira_failure_exit_code_passthrough():
    rc, out, err = run_adapter(["FAIL-1", "0"])
    assert rc == 2
    assert out == ""


def test_missing_args_exits_1():
    rc, out, err = run_adapter(["PROJ-1234"])
    assert rc == 1
    assert "usage:" in err


def test_own_timeout_kills_hung_jira_before_outer_timeout():
    # DEV_REVIEW_JIRA_TIMEOUT=1 -> internal timeout clamps to 1.0s; fake_jira's SLOW
    # path sleeps 5s, so this must return well under 5s with a non-zero rc.
    rc, out, err = run_adapter(["SLOW-1", "0"], extra_env={"DEV_REVIEW_JIRA_TIMEOUT": "1"})
    assert rc != 0
    assert out == ""
