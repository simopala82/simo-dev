"""Chain test: lib/jira_scope.py -> the `jira` type's scope_fetch_cmd -> jira CLI (fake).

The other jira_scope.py tests stub scope_fetch_cmd with fixtures/fake_scope_cmd.py, and
test_jira_scope_fetch.py calls the adapter directly.
"""
import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent.parent
JIRA_SCOPE = PLUGIN / "lib" / "jira_scope.py"
TRACKER_CONFIG = PLUGIN / "lib" / "tracker_config.py"
FAKE_JIRA = PLUGIN / "lib" / "tests" / "fixtures" / "fake_jira.py"


def run_chain(tmp_path, args):
    cfg = tmp_path / "tracker.json"
    subprocess.run(
        [sys.executable, str(TRACKER_CONFIG), "set", "PROJ", "type", "jira", "--config", str(cfg)],
        check=True,
    )
    env = dict(os.environ)
    env["SIMO_DEV_TRACKER_CONFIG"] = str(cfg)
    env["DEV_REVIEW_JIRA_BIN"] = f"{sys.executable} {FAKE_JIRA}"
    result = subprocess.run(
        [sys.executable, str(JIRA_SCOPE)] + args,
        capture_output=True, text=True, env=env,
    )
    return result.returncode, result.stdout, result.stderr


def test_light_mode_through_real_adapter(tmp_path):
    rc, out, err = run_chain(tmp_path, ["--mode", "light", "--key", "PROJ-1234"])
    assert rc == 0, err
    assert "PROJ-1234: Canned summary" in out
    assert "comments_shown=0" in out


def test_full_mode_passes_comment_count_through_real_adapter(tmp_path):
    rc, out, err = run_chain(tmp_path, ["--mode", "full", "--key", "PROJ-1234", "--comments", "7"])
    assert rc == 0, err
    assert "PROJ-1234: Canned summary" in out
    assert "comments_shown=7" in out
