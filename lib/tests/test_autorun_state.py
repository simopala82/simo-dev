"""Tests for lib/autorun_state.py (per-(repo+branch) autorun liveness state)."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "autorun_state.py"

spec = importlib.util.spec_from_file_location("autorun_state", LIB)
aut = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aut)

NOW = 1765370000


def test_parse_valid_active_entry():
    assert aut._parse("gitlab.example/team/repo:feat/x:active:1765370000") == (
        "gitlab.example/team/repo", "feat/x", "active", 1765370000)


def test_parse_valid_stopped_entry():
    assert aut._parse("gitlab.example/team/repo:master:stopped:1765370000") == (
        "gitlab.example/team/repo", "master", "stopped", 1765370000)


def test_parse_entry_with_colon_in_repo_id():
    assert aut._parse("host:8080/team/repo:master:active:1765370000") == (
        "host:8080/team/repo", "master", "active", 1765370000)


def test_parse_unknown_state_returns_none():
    assert aut._parse("repo:branch:running:1765370000") is None


def test_parse_non_numeric_epoch_returns_none():
    assert aut._parse("repo:branch:active:notanumber") is None


def test_parse_legacy_three_field_entry_returns_none():
    # a legacy auto-publish-style 3-field line must never be read as autorun state
    assert aut._parse("gitlab.example/team/repo:master:1765370000") is None


@pytest.fixture
def state(tmp_path, monkeypatch):
    """Isolated state file, frozen clock, stubbed git context (repo-a / master)."""
    f = tmp_path / "state"
    monkeypatch.setenv("AUTORUN_STATE_FILE", str(f))
    monkeypatch.setattr(aut, "_now", lambda: float(NOW))
    monkeypatch.setattr(aut, "repo_id", lambda repo=None: "gitlab.example/team/repo-a")
    monkeypatch.setattr(aut, "current_branch", lambda repo=None: "master")
    return f


def test_arm_writes_active_entry(state):
    assert aut.arm() == 0
    assert state.read_text() == f"gitlab.example/team/repo-a:master:active:{NOW}\n"


def test_stop_writes_stopped_entry(state):
    assert aut.stop() == 0
    assert state.read_text() == f"gitlab.example/team/repo-a:master:stopped:{NOW}\n"


def test_arm_then_stop_replaces_own_entry(state):
    aut.arm()
    aut.stop()
    assert state.read_text() == f"gitlab.example/team/repo-a:master:stopped:{NOW}\n"


def test_arm_refreshes_epoch(state):
    state.write_text(f"gitlab.example/team/repo-a:master:active:{NOW - 100}\n")
    aut.arm()
    assert state.read_text() == f"gitlab.example/team/repo-a:master:active:{NOW}\n"


def test_status_active(state):
    aut.arm()
    assert aut.status() == 0  # prints "active"


def test_is_stopped_true_when_stopped(state):
    aut.stop()
    assert aut.is_stopped() == 0


def test_is_stopped_false_when_active(state):
    aut.arm()
    assert aut.is_stopped() == 1


def test_is_stopped_false_when_absent(state):
    assert aut.is_stopped() == 1


def test_other_repo_stop_does_not_stop_this_repo(state):
    # THE bug this helper fixes: repo-b parking ('stopped') must NOT make repo-a
    # report stopped — repo-a simply has no entry, so is-stopped exits 1.
    state.write_text(f"gitlab.example/team/repo-b:master:stopped:{NOW}\n")
    assert aut.is_stopped() == 1
    assert aut._state_of("gitlab.example/team/repo-a", "master", NOW) == "absent"


def test_other_branch_stop_does_not_stop_this_branch(state, monkeypatch):
    state.write_text(f"gitlab.example/team/repo-a:feat/other:stopped:{NOW}\n")
    assert aut.is_stopped() == 1  # current branch is 'master', untouched


def test_stop_preserves_other_repo_entry(state):
    state.write_text(f"gitlab.example/team/repo-b:master:active:{NOW}\n")
    aut.stop()
    assert state.read_text() == (
        f"gitlab.example/team/repo-b:master:active:{NOW}\n"
        f"gitlab.example/team/repo-a:master:stopped:{NOW}\n"
    )


def test_expired_stopped_entry_is_absent(state):
    state.write_text(f"gitlab.example/team/repo-a:master:stopped:{NOW - aut.TTL_SECONDS - 1}\n")
    assert aut.is_stopped() == 1  # expired → absent


def test_arm_purges_expired_and_malformed_entries(state):
    state.write_text(
        "garbage-line\n"
        "gitlab.example/team/repo-a:master:1765370000\n"  # legacy 3-field, dropped
        f"gitlab.example/team/repo-b:old:active:{NOW - aut.TTL_SECONDS - 1}\n"  # expired
        f"gitlab.example/team/repo-b:live:active:{NOW - 100}\n"  # kept
    )
    aut.arm()
    assert state.read_text() == (
        f"gitlab.example/team/repo-b:live:active:{NOW - 100}\n"
        f"gitlab.example/team/repo-a:master:active:{NOW}\n"
    )


def test_status_missing_state_file_prints_absent(state):
    assert not state.exists()
    assert aut.status() == 0  # prints "absent", no crash


def test_main_dispatch(state):
    assert aut.main(["arm"]) == 0
    assert aut.main(["is-stopped"]) == 1
    assert aut.main(["stop"]) == 0
    assert aut.main(["is-stopped"]) == 0
    assert aut.main(["status"]) == 0


def test_arm_with_explicit_repo_threads_path_to_identity_calls(state, monkeypatch):
    seen = {}

    def fake_repo_id(repo=None):
        seen["repo_id_arg"] = repo
        return "gitlab.example/team/repo-a"

    def fake_current_branch(repo=None):
        seen["current_branch_arg"] = repo
        return "master"

    monkeypatch.setattr(aut, "repo_id", fake_repo_id)
    monkeypatch.setattr(aut, "current_branch", fake_current_branch)
    assert aut.arm(repo="/some/worktree") == 0
    assert seen["repo_id_arg"] == "/some/worktree"
    assert seen["current_branch_arg"] == "/some/worktree"


def test_arm_without_repo_arg_passes_none_to_identity_calls(state, monkeypatch):
    seen = {}

    def fake_repo_id(repo=None):
        seen["repo_id_arg"] = repo
        return "gitlab.example/team/repo-a"

    monkeypatch.setattr(aut, "repo_id", fake_repo_id)
    assert aut.arm() == 0
    assert seen["repo_id_arg"] is None


def test_main_dispatch_forwards_repo_flag(state, monkeypatch, tmp_path):
    seen = {}

    def fake_repo_id(repo=None):
        seen["repo_id_arg"] = repo
        return "gitlab.example/team/repo-a"

    monkeypatch.setattr(aut, "repo_id", fake_repo_id)
    repo_dir = str(tmp_path)
    assert aut.main(["arm", "--repo", repo_dir]) == 0
    assert seen["repo_id_arg"] == repo_dir


def test_main_dispatch_without_repo_flag_passes_none(state, monkeypatch):
    seen = {}

    def fake_repo_id(repo=None):
        seen["repo_id_arg"] = repo
        return "gitlab.example/team/repo-a"

    monkeypatch.setattr(aut, "repo_id", fake_repo_id)
    assert aut.main(["arm"]) == 0
    assert seen["repo_id_arg"] is None


def test_main_rejects_nonexistent_repo_path(state):
    with pytest.raises(SystemExit) as exc_info:
        aut.main(["is-stopped", "--repo", "/definitely/not/a/real/path"])
    assert exc_info.value.code == 2


def test_main_rejects_repo_that_is_not_a_git_repository(tmp_path, capsys):
    # a real, existing directory that is not a git repo — repo_identity's own
    # sys.exit("not inside a git repository") must be remapped to rc=2, not left
    # at rc=1 (indistinguishable from is-stopped's legitimate "absent" answer).
    # Also pins the forwarded message text (via stderr — argparse's parser.error
    # prints the message and exits with a bare int code, not a message-bearing
    # SystemExit), not just the exit code — a regression to a fixed message
    # here would silently mask the real cause.
    with pytest.raises(SystemExit) as exc_info:
        aut.main(["is-stopped", "--repo", str(tmp_path)])
    assert exc_info.value.code == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_main_reports_detached_head_as_the_real_cause_not_missing_repo(tmp_path, capsys):
    # a real, valid git repo on a detached HEAD raises a DIFFERENT
    # repo_identity SystemExit ("no current branch") than the not-a-git-repo
    # case above — the forwarded message must say so, not the fixed
    # "not a git repository" string a prior iteration used.
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init"],
        cwd=tmp_path, check=True,
    )
    subprocess.run(["git", "checkout", "-q", "--detach"], cwd=tmp_path, check=True)
    with pytest.raises(SystemExit) as exc_info:
        aut.main(["is-stopped", "--repo", str(tmp_path)])
    assert exc_info.value.code == 2
    assert "no current branch" in capsys.readouterr().err


def test_arm_and_status_non_ascii_repo_id_on_cp1252(tmp_path):
    from cp1252_run import run_cp1252
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "feat/ü", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "git@gitlab.example:tëam/→★.git"], check=True)
    state = tmp_path / "state"
    env = {"AUTORUN_STATE_FILE": str(state)}
    arm = run_cp1252(LIB, ["arm", "--repo", str(repo)], extra_env=env)
    assert arm.returncode == 0, arm.stderr.decode("utf-8", "replace")
    assert arm.stdout.decode("utf-8") == "autorun: active gitlab.example/tëam/→★:feat/ü\n"
    assert state.read_bytes().startswith("gitlab.example/tëam/→★:feat/ü:active:".encode("utf-8"))
    st = run_cp1252(LIB, ["status", "--repo", str(repo)], extra_env=env)
    assert st.returncode == 0, st.stderr.decode("utf-8", "replace")
    assert st.stdout.decode("utf-8") == "active\n"


def test_bad_repo_error_keeps_non_ascii_path_on_cp1252_stderr(tmp_path):
    from cp1252_run import run_cp1252
    missing = tmp_path / "gone→★ü"
    res = run_cp1252(LIB, ["arm", "--repo", str(missing)], extra_env={"AUTORUN_STATE_FILE": str(tmp_path / "state")})
    assert res.returncode == 2
    assert f"--repo: not a directory: {missing}".encode("utf-8") in res.stderr


TASK = "20260101T0900-1a2b3c4d"


@pytest.fixture
def notes_dir(tmp_path, monkeypatch):
    d = tmp_path / "notes"
    monkeypatch.setenv("AUTORUN_NOTES_DIR", str(d))
    return d


def _stdin(monkeypatch, text):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_is_active_is_gone():
    with pytest.raises(SystemExit) as exc_info:
        aut.main(["is-active"])
    assert exc_info.value.code == 2


def test_note_appends_one_entry_per_call_and_creates_parents(notes_dir, monkeypatch):
    _stdin(monkeypatch, "- [gate] direction → recommended approach\n")
    assert aut.main(["note", "--task", TASK]) == 0
    _stdin(monkeypatch, "- [fork] helper name → kept the existing one")
    assert aut.main(["note", "--task", TASK]) == 0
    assert (notes_dir / f"{TASK}.md").read_text(encoding="utf-8") == (
        "- [gate] direction → recommended approach\n- [fork] helper name → kept the existing one\n")


def test_note_with_empty_input_writes_nothing(notes_dir, monkeypatch):
    _stdin(monkeypatch, "  \n\n")
    assert aut.main(["note", "--task", TASK]) == 4
    assert not notes_dir.exists()


def test_notes_prints_the_file(notes_dir, monkeypatch, capsys):
    _stdin(monkeypatch, "- [park] merge gate\n")
    aut.main(["note", "--task", TASK])
    capsys.readouterr()
    assert aut.main(["notes", "--task", TASK]) == 0
    assert capsys.readouterr().out == "- [park] merge gate\n"


def test_notes_without_a_file_exits_3(notes_dir, capsys):
    assert aut.main(["notes", "--task", TASK]) == 3
    assert capsys.readouterr().out == ""


def test_notes_are_per_task(notes_dir, monkeypatch, capsys):
    _stdin(monkeypatch, "- [gate] plan → self-approved\n")
    aut.main(["note", "--task", TASK])
    assert aut.main(["notes", "--task", "20260101T0900-ffffffff"]) == 3


@pytest.mark.parametrize("bad", ["../escape", "feat/x", "", "20260101T0900-1a2b3c4d/../x", "20260101T0900-1a2b3c4d\n"])
def test_note_refuses_a_task_that_is_not_a_task_id(notes_dir, monkeypatch, bad):
    _stdin(monkeypatch, "- x\n")
    with pytest.raises(SystemExit) as exc_info:
        aut.main(["note", "--task", bad])
    assert exc_info.value.code == 2
    assert not notes_dir.exists()


def test_notes_default_dir_is_under_autorun_state(monkeypatch):
    monkeypatch.delenv("AUTORUN_NOTES_DIR", raising=False)
    monkeypatch.delenv("AUTORUN_STATE_FILE", raising=False)
    assert aut._notes_file(TASK) == Path("~/.claude/state/autorun/notes").expanduser() / f"{TASK}.md"
    assert aut._state_file() == Path("~/.claude/state/autorun/state").expanduser()
