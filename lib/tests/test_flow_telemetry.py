#!/usr/bin/env python3
"""Tests for lib/flow_telemetry.py."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))
import flow_state  # noqa: E402
import flow_telemetry as ft  # noqa: E402

SCRIPT = LIB / "flow_telemetry.py"


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    tel = tmp_path / "dev-flow"
    act = tmp_path / "active"
    monkeypatch.setenv("SIMO_DEV_TELEMETRY_DIR", str(tel))
    monkeypatch.setenv("SIMO_DEV_FLOW_ACTIVE_DIR", str(act))
    monkeypatch.setenv("HOME", str(tmp_path))  # transcript lookups (also in CLI subprocesses) never see the real ~/.claude
    return tel, act


def test_new_task_id_shape():
    now = datetime(2026, 11, 9, 17, 12, tzinfo=timezone.utc)
    assert ft.new_task_id("b78436ac-4fce-4bc1", now) == "20261109T1712-b78436ac"
    assert ft.TASK_ID_RE.match(ft.new_task_id("s"))


@pytest.mark.parametrize("etype,fields,msg", [
    ("nope", {}, "unknown event type"),
    ("gate", {"gate": "plan", "answer": "a", "prompt": "x"}, "not allowed"),
    ("gate", {"gate": "plan"}, "missing"),
    ("gate", {"gate": "plan", "answer": "x" * 121}, "longer than"),
    ("gate", {"gate": "plan", "answer": "a\nb"}, "one line"),
    ("outcome", {"result": "merged", "notes": "y" * 601}, "longer than"),
])
def test_build_event_refuses_bad_fields(etype, fields, msg):
    with pytest.raises(ValueError, match=msg):
        ft.build_event(etype, "t", "s", fields)


def test_record_routes_by_active_task(dirs, tmp_path):
    tel, _ = dirs
    assert ft.record("step_start", "s1", str(tmp_path), {"skill": "simo-dev:commit"}) == tel / "session-s1.jsonl"
    assert ft.record("gate", "s1", str(tmp_path), {"gate": "g", "answer": "a"}) is None
    assert ft.record("step_start", "s1", str(tmp_path), {"skill": "other:x"}) == tel / "session-s1.jsonl"
    tid = ft.start("s1")
    path = ft.record("gate", "s1", str(tmp_path), {"gate": "plan", "answer": "proceed"})
    assert path == tel / f"{tid}.jsonl"
    events = ft.read_events(path)
    assert [e["type"] for e in events] == ["step_start", "task_bound", "gate"]
    assert events[0]["skill"] == "simo-dev:task-intake"
    assert events[2]["task"] == tid and events[2]["session"] == "s1"


def test_start_stores_the_id_and_reuses_a_given_one(dirs):
    tid = ft.start("s2")
    assert ft.current_task("s2", "") == tid
    assert ft.start("s3", task_id=tid) == tid
    assert ft.current_task("s3", "") == tid
    with pytest.raises(ValueError):
        ft.start("s4", task_id="../evil")


@pytest.mark.parametrize("name", ["", "../x", "a/b", ".hidden"])
def test_unsafe_file_names_are_refused(dirs, name):
    with pytest.raises(ValueError, match="unsafe file name"):
        ft.task_file(name)
    with pytest.raises(ValueError, match="unsafe file name"):
        ft.session_file(name)


def test_read_events_skips_bad_lines(dirs):
    tel, _ = dirs
    tel.mkdir(parents=True)
    f = tel / "x.jsonl"
    f.write_text('{"type": "gate"}\nnot json\n[1]\n')
    assert ft.read_events(f) == [{"type": "gate"}]


@pytest.mark.parametrize("sep", [chr(0x85), chr(0x2028), chr(0x2029)])
def test_read_events_keeps_an_event_with_a_raw_unicode_line_separator(dirs, sep):
    # append_event writes ensure_ascii=False, so these stay raw inside the JSON line.
    tel, _ = dirs
    f = tel / "t.jsonl"
    event = ft.build_event("outcome", "t", "s", {"result": "merged", "notes": f"a{sep}b"})
    ft.append_event(f, event)
    assert sep in f.read_text(encoding="utf-8")
    assert ft.read_events(f) == [event]


def test_prune_keeps_finished_tasks_and_recent_files(dirs):
    tel, _ = dirs
    tel.mkdir(parents=True)
    (tel / "active").mkdir()
    stale, done, sess, new = (tel / "stale.jsonl", tel / "done.jsonl",
                              tel / "session-s1.jsonl", tel / "new.jsonl")
    stale.write_text('{"type": "step_start"}\n')
    done.write_text('{"type": "outcome"}\n')
    sess.write_text('{"type": "outcome"}\n')
    new.write_text("{}\n")
    ninety_one = time.time() - 91 * 24 * 3600
    for path in (stale, done, sess):
        os.utime(path, (ninety_one, ninety_one))
    ft.prune(tel)
    assert not stale.exists() and not sess.exists()
    assert done.exists() and new.exists() and (tel / "active").is_dir()


def test_cli_event_current_and_errors(dirs, tmp_path):
    tel, act = dirs
    env = {**os.environ, "SIMO_DEV_TELEMETRY_DIR": str(tel), "SIMO_DEV_FLOW_ACTIVE_DIR": str(act)}

    def run(*a):
        return subprocess.run([sys.executable, str(SCRIPT), *a], env=env, capture_output=True, text=True)

    assert run("current", "--session", "s9").returncode == 1
    out = run("event", "--type", "gate", "--session", "s9", "--field", "gate=g", "--field", "answer=a")
    assert out.returncode == 0 and out.stdout.strip() == "event: skipped (no active task)"
    started = run("start", "--session", "s9")
    tid = started.stdout.strip().removeprefix("task: ")
    assert started.returncode == 0 and ft.TASK_ID_RE.match(tid)
    assert run("current", "--session", "s9").stdout.strip() == tid
    ok = run("event", "--type", "retry", "--session", "s9", "--field", "skill=simo-dev:review-loop",
             "--field", "iteration=2")
    assert ok.returncode == 0
    last = json.loads((tel / f"{tid}.jsonl").read_text().splitlines()[-1])
    assert last["iteration"] == 2
    bad = run("event", "--type", "gate", "--session", "s9", "--field", "gate=g", "--field", "prompt=x")
    assert bad.returncode == 2 and "not allowed" in bad.stderr
    assert run("close", "--session", "s9").stdout.strip() == "task: closed"
    assert json.loads((tel / f"{tid}.jsonl").read_text().splitlines()[-1])["gate"] == "handoff"
    assert run("current", "--session", "s9").returncode == 1
    assert run("close", "--session", "nope").returncode == 1


def test_cli_event_refuses_a_task_that_is_not_a_task_id(dirs):
    tel, act = dirs
    env = {**os.environ, "SIMO_DEV_TELEMETRY_DIR": str(tel), "SIMO_DEV_FLOW_ACTIVE_DIR": str(act)}
    r = subprocess.run([sys.executable, str(SCRIPT), "event", "--type", "gate", "--task", "session-s1",
                        "--field", "gate=g", "--field", "answer=a"], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and "not a task id" in r.stderr
    assert not tel.exists() or not any(tel.glob("*.jsonl"))


def test_close_clears_the_task_even_when_the_event_cannot_be_written(dirs, monkeypatch):
    ft.start("s5")
    monkeypatch.setattr(ft, "record", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    assert ft.main(["close", "--session", "s5"]) == 0
    assert ft.current_task("s5", "") == ""


def test_start_refuses_a_task_id_with_a_trailing_newline(dirs):
    with pytest.raises(ValueError, match="unsafe task id"):
        ft.start("s1", task_id="20261110T1000-parent00\n")


def test_start_records_the_parent_task_link(dirs):
    tel, _ = dirs
    tid = ft.start("s1", task_id="20261110T1000-parent00", parent_task="20261109T0900-parentab")
    assert tid == "20261110T1000-parent00"
    events = ft.read_events(tel / f"{tid}.jsonl")
    assert [e["type"] for e in events] == ["step_start", "task_bound", "task_link"]
    assert events[2]["parent"] == "20261109T0900-parentab"


@pytest.mark.parametrize("parent", ["not a task id", "../x", "20261110T1000-parent00", "20261109T0900-parentab\n"])
def test_start_ignores_a_bad_or_self_parent(dirs, parent, capsys):
    tel, _ = dirs
    assert ft.start("s1", task_id="20261110T1000-parent00", parent_task=parent) == "20261110T1000-parent00"
    events = ft.read_events(tel / "20261110T1000-parent00.jsonl")
    assert [e["type"] for e in events] == ["step_start", "task_bound"]
    assert "parent task ignored" in capsys.readouterr().err


def test_start_cli_takes_parent_task(dirs):
    tel, _ = dirs
    out = subprocess.run([sys.executable, str(SCRIPT), "start", "--session", "s1", "--task-id",
                          "20261110T1000-parent00", "--parent-task", "20261109T0900-parentab"],
                         capture_output=True, text=True, env={**os.environ})
    assert out.returncode == 0, out.stderr
    events = ft.read_events(tel / "20261110T1000-parent00.jsonl")
    assert events[-1] == {**events[-1], "type": "task_link", "parent": "20261109T0900-parentab"}


def test_render_task_names_the_parent_task():
    events = [{"ts": "2026-01-05T10:00:00Z", "type": "step_start", "skill": "simo-dev:task-intake"},
              {"ts": "2026-01-05T10:00:00Z", "type": "task_link", "parent": "20260104T0900-parentab"}]
    assert "- parent task: 20260104T0900-parentab" in ft.render_task("T1", events).splitlines()
    assert not any(line.startswith("- parent task") for line in ft.render_task("T1", events[:1]).splitlines())


def _transcript(tmp_path, *texts):
    path = tmp_path / "t.jsonl"
    rows = [{"type": "user", "isMeta": True, "timestamp": "2026-11-11T08:00:00.250Z",
             "message": {"content": "task id: 20990101T0000-meta"}}]
    rows += [{"type": "user", "message": {"content": [{"type": "text", "text": t}]}} for t in texts]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_a_legacy_flag_or_marker_task_still_resolves(dirs, tmp_path):
    """Tasks the retired full flow bound in flow_state still resolve: nothing writes them any more."""
    _, act = dirs
    act.mkdir(parents=True)
    (act / "s9").write_text("1\t20261101T0900-s9s9s9s9\n")
    assert ft.current_task("s9", "") == "20261101T0900-s9s9s9s9"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".git" / flow_state.MARKER_NAME).write_text("1\t20261101T0900-wtwtwtwt\n")
    assert ft.current_task("s8", str(repo)) == "20261101T0900-wtwtwtwt"


def test_the_retired_adoption_entry_points_are_gone():
    assert not hasattr(ft, "adopt") and not hasattr(ft, "prompt_ids")
    assert not hasattr(flow_state, "set_session") and not hasattr(flow_state, "set_worktree")


def test_prune_drops_old_adopted_ids(dirs):
    tel, _ = dirs
    ft.start("old")
    ft.start("new")
    past = time.time() - ft.PRUNE_AFTER_S - 10
    os.utime(tel / "adopted" / "old", (past, past))
    ft.prune(tel)
    assert sorted(p.name for p in (tel / "adopted").iterdir()) == ["new"]


def test_close_with_task_guard_leaves_a_session_that_moved_on(dirs, capsys):
    old = ft.start("s9", task_id="20261115T1000-s9s9s9s9")
    new = ft.start("s9", task_id="20261115T1100-s9s9s9s9")
    assert ft.main(["close", "--session", "s9", "--task", old]) == 1
    assert "not closed" in capsys.readouterr().out
    assert ft.current_task("s9", "") == new
    assert ft.main(["close", "--session", "s9", "--task", new]) == 0
    assert ft.current_task("s9", "") == ""


def test_lite_start_holds_a_telemetry_only_task(dirs, tmp_path):
    tel, act = dirs
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tid = ft.start("s9", repo=str(repo), variant="lite")
    assert ft.current_task("s9", "") == tid
    assert flow_state.worktree_task(str(repo)) == "" and not (act / "s9").exists()
    events = ft.read_events(tel / f"{tid}.jsonl")
    assert [(e["type"], e.get("skill"), e.get("variant")) for e in events] == [
        ("step_start", "simo-dev:task-intake", None),
        ("task_bound", None, "lite"),
    ]


def test_lite_task_closes_like_a_full_one(dirs):
    tel, _ = dirs
    tid = ft.start("s9", variant="lite")
    assert ft.main(["event", "--type", "outcome", "--session", "s9", "--field", "result=merged",
                    "--field", "mr=https://git.example.com/team/app/-/merge_requests/7"]) == 0
    types = [e["type"] for e in ft.read_events(tel / f"{tid}.jsonl")]
    assert types[-2:] == ["outcome", "attribution"]
    assert ft.main(["close", "--session", "s9"]) == 0
    assert ft.current_task("s9", "") == ""
    assert ft.read_events(tel / f"{tid}.jsonl")[-1]["gate"] == "handoff"


def test_start_cli_takes_the_lite_variant(dirs):
    tel, act = dirs
    env = {**os.environ, "SIMO_DEV_TELEMETRY_DIR": str(tel), "SIMO_DEV_FLOW_ACTIVE_DIR": str(act)}

    def run(*a):
        return subprocess.run([sys.executable, str(SCRIPT), *a], env=env, capture_output=True, text=True)

    out = run("start", "--session", "s9", "--variant", "lite")
    assert out.returncode == 0, out.stderr
    assert run("current", "--session", "s9").stdout.strip() == out.stdout.strip().removeprefix("task: ")
    assert not (act / "s9").exists()
    assert run("start", "--session", "s8", "--variant", "nope").returncode == 2
    assert run("start", "--session", "s7").returncode == 0  # lite is the default
    assert ft.task_variant(run("current", "--session", "s7").stdout.strip()) == "lite"


def test_render_task_reads_a_historical_full_flow_task():
    """A task the retired full flow recorded: no variant, a pre-flight review-loop inside commit."""
    sid = {"session": "s1"}
    events = [{"ts": "2026-01-05T10:00:00Z", "type": "task_bound", "ticket": "ACME-1", "branch": "feat/acme-1-x"},
              {"ts": "2026-01-05T10:00:00Z", "type": "step_start", "skill": "simo-dev:commit", **sid},
              {"ts": "2026-01-05T10:01:00Z", "type": "step_start", "skill": "simo-dev:review-loop", **sid},
              {"ts": "2026-01-05T10:03:00Z", "type": "gate", "skill": "simo-dev:review-loop", "gate": "review_exit",
               "answer": "clean", **sid},
              {"ts": "2026-01-05T10:10:00Z", "type": "outcome", "result": "merged"}]
    lines = ft.render_task("T1", events).splitlines()
    assert "- steps: simo-dev:commit 1m, simo-dev:review-loop 2m, simo-dev:commit 7m" in lines
    assert not any(line.startswith("- variant") for line in lines)


def test_render_task_names_the_variant():
    events = [{"ts": "2026-01-05T10:00:00Z", "type": "step_start", "skill": "simo-dev:task-intake-lite"},
              {"ts": "2026-01-05T10:00:00Z", "type": "task_bound", "variant": "lite"},
              {"ts": "2026-01-05T10:05:00Z", "type": "task_bound", "ticket": "ACME-1", "branch": "fix/acme-1-x"}]
    lines = ft.render_task("T1", events).splitlines()
    assert "- variant: lite" in lines and "- ticket: ACME-1" in lines
    assert not any(line.startswith("- variant") for line in ft.render_task("T1", events[:1]).splitlines())


def test_a_second_lite_task_releases_the_first(dirs):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    second = ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert ft.current_task("s9", "") == second
    assert ft.read_events(tel / f"{first}.jsonl")[-1]["gate"] == "handoff"
    assert [t for t, _ in ft.open_tasks("s9")] == [second]


def _outcome(tel, tid):
    return [e for e in ft.read_events(tel / f"{tid}.jsonl") if e["type"] == "outcome"]


def test_a_second_start_supersedes_a_task_only_this_session_wrote(dirs):
    tel, _ = dirs
    first = ft.start("s9", task_id="20261130T1000-s9s9s9s9")
    second = ft.start("s9", task_id="20261130T1100-s9s9s9s9")
    events = ft.read_events(tel / f"{first}.jsonl")
    assert [(e["result"], e["notes"]) for e in _outcome(tel, first)] == [("superseded", f"superseded by {second}")]
    assert events[-1]["gate"] == "handoff"
    assert _outcome(tel, second) == []
    assert [t for t, _ in ft.open_tasks("s9")] == [second]


def test_an_event_with_no_session_does_not_block_the_supersede(dirs):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    ft.append_event(tel / f"{first}.jsonl", ft.build_event("gate", first, "", {"gate": "plan", "answer": "skipped"}))
    ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert [e["result"] for e in _outcome(tel, first)] == ["superseded"]


@pytest.mark.parametrize("skill", ["simo-dev:task-intake", "simo-dev:task-intake-lite", "simo-dev:autorun-task-intake"])  # today's label, the historical one, autorun's
@pytest.mark.parametrize("gate", ["review", "merge"])
def test_a_lite_task_past_its_review_gate_is_left_open(dirs, gate, skill):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    ft.record("gate", "s9", "", {"skill": skill, "gate": gate, "answer": "1-clean"}, task=first)
    ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert _outcome(tel, first) == []


def test_a_failed_release_does_not_fail_the_new_start(dirs, monkeypatch, capsys):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    monkeypatch.setattr(ft, "_supersede", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    assert ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9") == "20261130T1100-s9s9s9s9"
    assert f"could not release {first}: disk" in capsys.readouterr().err
    assert ft.read_events(tel / f"{first}.jsonl")[-1]["gate"] == "handoff"


@pytest.mark.parametrize("skill", ["simo-dev:commit", "simo-dev:mr-followup",
                                   "simo-dev:task-intake/mr", "simo-dev:task-intake/followup", "simo-dev:task-intake/merge"])
def test_a_task_past_its_commit_step_is_left_open(dirs, skill):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    ft.record("step_start", "s9", "", {"skill": skill}, task=first)
    ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert _outcome(tel, first) == []


def test_a_legacy_flag_task_is_released_and_superseded_by_a_start(dirs):
    tel, act = dirs
    old = "20261101T0900-s9s9s9s9"
    ft.append_event(ft.task_file(old), ft.build_event("step_start", old, "s9", {"skill": "simo-dev:plan-write"}))
    act.mkdir(parents=True)
    (act / "s9").write_text(f"1\t{old}\n")
    new = ft.start("s9", task_id="20261130T2359-s9s9s9s9")
    assert [e["result"] for e in _outcome(tel, old)] == ["superseded"]
    assert ft.read_events(tel / f"{old}.jsonl")[-1]["gate"] == "handoff"
    assert ft.current_task("s9", "") == new  # the new task's events no longer land in the released one


def test_a_task_with_an_open_mr_is_released_but_left_open(dirs):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    ft.record("gate", "s9", "", {"gate": "mr_created", "answer": "created"}, task=first)
    ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert ft.read_events(tel / f"{first}.jsonl")[-1]["gate"] == "handoff"
    assert _outcome(tel, first) == []


def test_restarting_the_same_task_supersedes_nothing(dirs):
    tel, _ = dirs
    tid = ft.start("s9", task_id="20261130T1000-s9s9s9s9")
    ft.start("s9", task_id=tid)
    assert _outcome(tel, tid) == []


def test_a_shared_task_is_released_but_left_open(dirs):
    tel, _ = dirs
    shared = ft.start("s8", task_id="20261130T1000-s8s8s8s8")
    ft.start("s9", task_id=shared)
    ft.start("s9", task_id="20261130T1100-s9s9s9s9")
    assert ft.read_events(tel / f"{shared}.jsonl")[-1]["gate"] == "handoff"
    assert _outcome(tel, shared) == []


def test_a_finished_task_gets_no_second_outcome(dirs):
    tel, _ = dirs
    first = ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    ft.append_event(tel / f"{first}.jsonl", ft.build_event("outcome", first, "s9", {"result": "merged"}))
    ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert [e["result"] for e in _outcome(tel, first)] == ["merged"]


def test_events_without_a_task_land_in_the_lite_task(dirs, tmp_path):
    # mr_create.py create and mr_followup.py push record with --cwd and no --task
    tel, _ = dirs
    tid = ft.start("s9", variant="lite")
    assert ft.main(["event", "--type", "gate", "--session", "s9", "--cwd", str(tmp_path),
                    "--field", "skill=simo-dev:commit", "--field", "gate=mr_created", "--field", "answer=created"]) == 0
    assert ft.read_events(tel / f"{tid}.jsonl")[-1]["gate"] == "mr_created"
    assert ft.task_variant(tid) == "lite" and ft.task_variant("20261130T0000-none0000") == ""


def _gates(tel, tid, name):
    return [e for e in ft.read_events(tel / f"{tid}.jsonl") if e["type"] == "gate" and e["gate"] == name]


def test_a_late_lite_start_opens_its_window_at_the_sessions_first_record(dirs, tmp_path, monkeypatch):
    tel, _ = dirs
    tr = _transcript(tmp_path, "work")
    monkeypatch.setattr(ft.tu, "find_main_transcript", lambda sid: tr if sid == "s9" else None)
    tid = ft.start("s9", variant="lite")
    events = ft.read_events(tel / f"{tid}.jsonl")
    late = _gates(tel, tid, "late_start")
    assert [(g["ts"], g["skill"], g["answer"]) for g in late] == [
        ("2026-11-11T08:00:00Z", "simo-dev:task-intake", "first-record")]
    step = next(e for e in events if e["type"] == "step_start")
    assert step["ts"] > late[0]["ts"]  # the step itself opens at the command: the dashboard dedup keys on it
    assert ft._window(events)[0] == ft._parse_ts("2026-11-11T08:00:00Z")


def test_a_late_lite_start_keeps_the_hooks_session_line_absorbed(dirs, tmp_path, monkeypatch):
    import flow_dashboard as fd
    tel, _ = dirs
    tr = _transcript(tmp_path, "work")
    monkeypatch.setattr(ft.tu, "find_main_transcript", lambda sid: tr)
    ft.record("step_start", "s9", "", {"skill": "simo-dev:task-intake"})  # the Skill hook, before start
    ft.start("s9", variant="lite")
    assert fd.load_orphans(tel, fd.load_tasks(tel)) == []


def test_a_lite_start_after_an_earlier_task_is_not_backdated(dirs, tmp_path, monkeypatch):
    tel, _ = dirs
    monkeypatch.setattr(ft.tu, "find_main_transcript", lambda sid: _transcript(tmp_path, "work"))
    ft.start("s9", variant="lite", task_id="20261130T1000-s9s9s9s9")
    second = ft.start("s9", variant="lite", task_id="20261130T1100-s9s9s9s9")
    assert _gates(tel, second, "late_start") == []


def test_a_lite_start_with_no_transcript_is_not_backdated(dirs, monkeypatch):
    tel, _ = dirs
    monkeypatch.setattr(ft.tu, "find_main_transcript", lambda sid: None)
    tid = ft.start("s9", variant="lite")
    assert _gates(tel, tid, "late_start") == []


def _bound(task, branch, repo="r", variant="lite", **extra):
    if variant:
        ft.record("task_bound", "s1", "", {"variant": variant}, task=task)
    ft.record("task_bound", "s1", "", {"branch": branch, "repo": repo}, task=task)
    for etype, fields in extra.items():
        ft.record(etype, "s1", "", fields, task=task)


def test_find_lists_open_tasks_bound_to_the_branch_newest_first(dirs):
    _bound("20261101T0900-aaaa", "feat/x")
    _bound("20261102T0900-bbbb", "feat/x")
    _bound("20261103T0900-cccc", "feat/y")
    _bound("20261104T0900-dddd", "feat/x", outcome={"result": "abandoned"})
    _bound("20261105T0900-eeee", "feat/x", variant="")  # a full-flow task: never joined by lite
    assert ft.find_tasks("feat/x") == ["20261102T0900-bbbb", "20261101T0900-aaaa"]
    assert ft.find_tasks("feat/none") == []


def test_find_filters_by_repo_and_reads_the_last_bound_branch(dirs):
    _bound("20261101T0900-aaaa", "claude/tmp", repo="r1")
    ft.record("task_bound", "s2", "", {"variant": "lite"}, task="20261101T0900-aaaa")
    _bound("20261101T0900-aaaa", "feat/x", repo="r1")
    ft.record("task_bound", "s2", "", {"variant": "lite"}, task="20261101T0900-aaaa")
    _bound("20261102T0900-bbbb", "feat/x", repo="r2")
    assert ft.find_tasks("feat/x", "r1") == ["20261101T0900-aaaa"]
    assert ft.find_tasks("claude/tmp") == []
    assert ft.find_tasks("feat/x") == ["20261102T0900-bbbb", "20261101T0900-aaaa"]


def test_find_cli(dirs):
    tel, act = dirs
    env = {**os.environ, "SIMO_DEV_TELEMETRY_DIR": str(tel), "SIMO_DEV_FLOW_ACTIVE_DIR": str(act)}
    _bound("20261101T0900-aaaa", "feat/x")

    def run(*a):
        return subprocess.run([sys.executable, str(SCRIPT), "find", *a], env=env, capture_output=True, text=True)

    hit = run("--branch", "feat/x", "--repo", "r")
    assert hit.returncode == 0 and hit.stdout == "task: 20261101T0900-aaaa\n"
    miss = run("--branch", "feat/x", "--repo", "other")
    assert miss.returncode == 1 and miss.stdout == ""
