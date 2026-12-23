#!/usr/bin/env python3
"""Tests for lib/scheduled_usage.py, on a synthetic desktop session store and transcripts."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))
import scheduled_usage as su  # noqa: E402
import transcript_usage as tu  # noqa: E402

MODEL = "claude-opus-5-5"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    store = tmp_path / "desktop-sessions"
    monkeypatch.setenv("SIMO_DEV_DESKTOP_SESSIONS", str(store))
    return tmp_path


def _ms(ts):
    return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)


def _session(home, name, **fields):
    path = home / "desktop-sessions" / "acct" / "org" / f"local_{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sessionId": f"local_{name}", **fields}))
    return path


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows))


def _usage(mid, ts, tools=(), **usage):
    content = [{"type": "tool_use", "id": f"tu-{mid}-{t}", "name": t, "input": {}} for t in tools]
    return {"type": "assistant", "timestamp": ts,
            "message": {"id": mid, "model": MODEL, "usage": usage, "content": content}}


def _turn(ts, origin="scheduled", text="run the task"):
    rec = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}
    if origin == "scheduled":
        rec.update(turnOrigin="scheduled", origin={"kind": "task-notification", "fireReason": "scheduled"})
    elif origin == "human":
        rec.update(turnOrigin="human", origin={"kind": "human"})
    elif origin == "task":
        rec.update(turnOrigin="task_notification", origin={"kind": "task-notification", "producer": "session-task"})
    return rec


def _tool_result(ts):
    return {"type": "user", "timestamp": ts, "turnOrigin": "human", "origin": {"kind": "human"},
            "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}


def _transcript(home, cli, rows):
    _write(home / ".claude" / "projects" / "-example" / f"{cli}.jsonl", rows)


def _quiet_run(home, name, task, start, cli=None, out=10, read=1000):
    cli = cli or f"cli-{name}"
    _session(home, name, scheduledTaskId=task, cliSessionId=cli, createdAt=_ms(start))
    _transcript(home, cli, [_turn(start), _usage(f"{name}-1", start, output_tokens=out, cache_read_input_tokens=read)])


def test_a_run_sums_main_thread_and_subagents_deduped_by_message_id(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [
        _turn("2026-03-02T10:00:00Z"),
        _usage("m1", "2026-03-02T10:00:05Z", output_tokens=4),
        _usage("m1", "2026-03-02T10:00:06Z", output_tokens=10, cache_read_input_tokens=500),
        _tool_result("2026-03-02T10:00:07Z"),
        _usage("m2", "2026-03-02T10:00:08Z", input_tokens=3, cache_creation_input_tokens=200),
    ])
    _write(env / ".claude" / "projects" / "-example" / "cli-a" / "subagents" / "agent-x.jsonl",
           [_usage("s1", "2026-03-02T10:00:09Z", output_tokens=7)])
    runs, skipped = su.collect(su.store_dir())
    assert skipped == []
    (run,) = runs
    assert run["task"] == "inbox-check" and run["outcome"] == "quiet"
    assert run["day"] == "2026-03-02"
    assert run["tokens"] == {"input_tokens": 3, "cache_creation_input_tokens": 200,
                             "cache_read_input_tokens": 500, "output_tokens": 17}
    expected = sum(tu.dollars(tu.cost({"usage": u, "model": MODEL})) for u in (
        {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 500, "output_tokens": 10},
        {"input_tokens": 3, "cache_creation_input_tokens": 200, "cache_read_input_tokens": 0, "output_tokens": 0},
        {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 7}))
    assert run["cost"] == pytest.approx(expected)


def test_a_push_notification_in_the_run_makes_it_notified(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"),
                               _usage("m1", "2026-03-02T10:00:05Z", tools=("Bash", "PushNotification"), output_tokens=4)])
    (run,), _ = su.collect(su.store_dir())
    assert run["outcome"] == "notified"


def test_the_run_ends_at_the_first_later_human_turn(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [
        _turn("2026-03-02T10:00:00Z"),
        _usage("m1", "2026-03-02T10:00:05Z", output_tokens=4),
        _turn("2026-03-02T10:00:30Z", origin="task", text="<task-notification>done</task-notification>"),
        _usage("m2", "2026-03-02T10:00:35Z", output_tokens=6),
        _turn("2026-03-02T10:00:40Z", origin=None, text="[Request interrupted by user for tool use]"),
        _turn("2026-03-02T11:00:00Z", origin="human", text="retry please"),
        _usage("m3", "2026-03-02T11:00:05Z", tools=("PushNotification",), output_tokens=1000),
    ])
    (run,), _ = su.collect(su.store_dir())
    assert run["tokens"]["output_tokens"] == 10
    assert run["outcome"] == "quiet"


def test_a_human_turn_with_no_timestamp_still_ends_the_run(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    late = _turn("2026-03-02T11:00:00Z", origin="human", text="retry please")
    del late["timestamp"]
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:05Z", output_tokens=4), late,
                               _usage("m3", "2026-03-02T11:00:05Z", tools=("PushNotification",), output_tokens=1000)])
    (run,), _ = su.collect(su.store_dir())
    assert run["tokens"]["output_tokens"] == 4 and run["outcome"] == "quiet"


def test_a_run_whose_first_turn_is_not_marked_scheduled_is_kept(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z", origin="human"),
                               _usage("m1", "2026-03-02T10:00:05Z", output_tokens=4)])
    (run,), _ = su.collect(su.store_dir())
    assert run["tokens"]["output_tokens"] == 4


def test_prior_cli_sessions_are_read_before_the_current_one(env):
    _session(env, "a", scheduledTaskId="perf", cliSessionId="cli-new", priorCliSessionIds=["cli-old"],
             createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-old", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:05Z", output_tokens=4)])
    _transcript(env, "cli-new", [_usage("m2", "2026-03-02T10:05:00Z", output_tokens=6),
                                 _turn("2026-03-02T10:06:00Z", origin="human"),
                                 _usage("m3", "2026-03-02T10:07:00Z", output_tokens=100)])
    (run,), _ = su.collect(su.store_dir())
    assert run["tokens"]["output_tokens"] == 10


def test_sessions_that_are_not_scheduled_are_ignored_silently(env):
    _session(env, "plain", cliSessionId="cli-p", createdAt=_ms("2026-03-02T10:00:00Z"))
    assert su.collect(su.store_dir()) == ([], [])


@pytest.mark.parametrize("fields, reason", [
    ({"scheduledTaskId": "t", "createdAt": 1}, "no cliSessionId"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-a"}, "no valid createdAt"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-a", "createdAt": "yesterday"}, "no valid createdAt"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-a", "createdAt": float("nan")}, "no valid createdAt"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-a", "createdAt": 1e300}, "no valid createdAt"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-a", "createdAt": -1e300}, "no valid createdAt"),
    ({"scheduledTaskId": 7, "cliSessionId": "cli-a", "createdAt": 1}, "scheduledTaskId is not a string"),
    ({"scheduledTaskId": "t", "cliSessionId": "cli-missing", "createdAt": 1}, "no transcript"),
])
def test_a_scheduled_session_missing_a_field_is_skipped_with_a_reason(env, fields, reason):
    path = _session(env, "a", **fields)
    _quiet_run(env, "ok", "inbox-check", "2026-03-02T10:00:00Z")
    runs, skipped = su.collect(su.store_dir())
    assert [r["task"] for r in runs] == ["inbox-check"]
    assert skipped == [(str(path), reason)]


def test_a_session_file_that_is_not_json_is_skipped_with_a_reason(env):
    path = env / "desktop-sessions" / "acct" / "org" / "local_bad.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"scheduledTaskId": "t", ')
    runs, skipped = su.collect(su.store_dir())
    assert runs == [] and skipped == [(str(path), "not valid JSON")]


def test_a_session_file_that_is_not_an_object_is_skipped_with_a_reason(env):
    path = _session(env, "a")
    path.write_text('["scheduledTaskId"]')
    assert su.collect(su.store_dir()) == ([], [(str(path), "not a JSON object")])


def test_an_unreadable_session_file_is_named(env):
    path = _session(env, "a", scheduledTaskId="t")
    path.chmod(0)
    try:
        runs, skipped = su.collect(su.store_dir())
    finally:
        path.chmod(0o600)
    assert runs == [] and [(p, r.split(":")[0]) for p, r in skipped] == [(str(path), "unreadable")]


def test_since_drops_older_runs_before_reading_their_transcripts(env):
    _quiet_run(env, "old", "inbox-check", "2026-02-01T10:00:00Z")
    _quiet_run(env, "new", "inbox-check", "2026-03-02T10:00:00Z")
    (env / ".claude" / "projects" / "-example" / "cli-old.jsonl").unlink()  # would be "no transcript" if read
    runs, skipped = su.collect(su.store_dir(), since=datetime(2026, 3, 1, tzinfo=timezone.utc))
    assert [r["session"] for r in runs] == ["local_new"] and skipped == []


def test_a_missing_store_has_no_runs(env):
    assert su.collect(env / "nowhere") == ([], [])


def _run(task, day, outcome, cost, tokens=100, models=()):
    t = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": tokens, "output_tokens": 0}
    return {"task": task, "day": day, "outcome": outcome, "cost": cost, "tokens": t, "unpriced": [], "models": list(models),
            "start": datetime.fromisoformat(f"{day}T10:00:00+00:00")}


def test_by_task_gives_the_mean_quiet_run_and_the_mean_per_active_day():
    runs = [_run("inbox", "2026-03-01", "quiet", 0.4, 100), _run("inbox", "2026-03-01", "quiet", 0.6, 300),
            _run("inbox", "2026-03-02", "notified", 1.0), _run("alerts", "2026-03-02", "quiet", 0.3)]
    rows = su.by_task(runs)
    assert [r["task"] for r in rows] == ["inbox", "alerts"]  # costliest first
    inbox = rows[0]
    assert inbox["runs"] == 3 and inbox["quiet"] == 2 and inbox["notified"] == 1
    assert inbox["quiet_cost"] == pytest.approx(0.5) and inbox["quiet_tokens"] == pytest.approx(200)
    assert inbox["notified_cost"] == pytest.approx(1.0)
    assert inbox["cost"] == pytest.approx(2.0) and inbox["days"] == 2 and inbox["per_day"] == pytest.approx(1.0)
    assert rows[1]["notified_cost"] is None


def test_by_day_sums_each_task_per_day_newest_first():
    runs = [_run("inbox", "2026-03-01", "quiet", 0.4), _run("inbox", "2026-03-01", "notified", 0.6),
            _run("alerts", "2026-03-02", "quiet", 0.3)]
    assert su.by_day(runs) == [
        {"day": "2026-03-02", "task": "alerts", "runs": 1, "quiet": 1, "cost": pytest.approx(0.3)},
        {"day": "2026-03-01", "task": "inbox", "runs": 2, "quiet": 1, "cost": pytest.approx(1.0)},
    ]


def test_the_cli_prints_both_tables_and_the_skipped_files(env, capsys):
    _quiet_run(env, "a", "inbox-check", "2026-03-02T10:00:00Z")
    bad = _session(env, "b", scheduledTaskId="t", createdAt=_ms("2026-03-02T11:00:00Z"))
    _session(env, "c", scheduledTaskId="t", createdAt=1)  # outside --days: not read, not reported
    now = datetime(2026, 3, 3, tzinfo=timezone.utc)
    assert su.main(["--days", "7"], now=now) == 0
    out, err = capsys.readouterr()
    assert "inbox-check" in out and "2026-03-02" in out and "$/quiet run" in out
    assert err.splitlines() == [f"scheduled_usage: skipped {bad}: no cliSessionId"]


def test_the_cli_refuses_a_missing_store(env, capsys):
    assert su.main(["--store", str(env / "nowhere")]) == 2
    assert "no desktop session store" in capsys.readouterr().err


def test_the_cli_days_zero_means_every_run(env, capsys):
    _quiet_run(env, "old", "inbox-check", "2025-01-02T10:00:00Z")
    assert su.main(["--days", "0"], now=datetime(2026, 3, 3, tzinfo=timezone.utc)) == 0
    out = capsys.readouterr().out
    assert "scheduled runs, any start: 1" in out and "2025-01-02" in out


def _with(rec, model):
    rec["message"]["model"] = model
    return rec


def test_a_run_carries_its_end_models_and_subagents(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"),
             postTurnSummary={"status_detail": "nothing new"})
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:01Z"), _usage("m1", "2026-03-02T10:00:05Z", output_tokens=10),
                               _tool_result("2026-03-02T10:04:00Z")])
    sub = env / ".claude" / "projects" / "-example" / "cli-a" / "subagents"
    for name, kind, model, out in (("x", "Explore", "claude-haiku-5-5", 7), ("y", "reviewer", "claude-sonnet-5-5", 5),
                                   ("z", "reviewer", "claude-sonnet-5-5", 6)):
        _write(sub / f"agent-{name}.jsonl", [_with(_usage(f"s{name}", "2026-03-02T10:00:09Z", output_tokens=out), model)])
        (sub / f"agent-{name}.meta.json").write_text(json.dumps({"agentType": kind}))
    (run,), _ = su.collect(su.store_dir())
    assert run["end"] == datetime(2026, 3, 2, 10, 4, tzinfo=timezone.utc)
    assert run["models"] == [MODEL]  # the main thread's: a subagent's are on its own row
    assert [(a["type"], a["models"], a["tokens"]["output_tokens"]) for a in run["agents"]] == [
        ("reviewer", ["claude-sonnet-5-5"], 11), ("Explore", ["claude-haiku-5-5"], 7)]  # costliest first
    assert [a["unpriced"] for a in run["agents"]] == [[], []]
    assert run["tokens"]["output_tokens"] == 28
    assert run["summary"] == "nothing new" and run["error"] == ""


def test_a_failed_run_carries_its_error(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"),
             error="limit reached")
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z")])
    (run,), _ = su.collect(su.store_dir())
    assert run["error"] == "limit reached" and run["models"] == [] and run["agents"] == [] and run["cost"] == 0


def test_the_apps_summary_and_error_are_dropped_when_the_user_went_on_in_the_session(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"),
             postTurnSummary={"status_detail": "answered the user"}, error="limit reached")
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:05Z", output_tokens=1),
                               _turn("2026-03-02T11:00:00Z", origin="human"),
                               _usage("m2", "2026-03-02T11:00:05Z", output_tokens=1)])
    (run,), _ = su.collect(su.store_dir())
    assert run["summary"] == "" and run["error"] == ""
    assert run["end"] == datetime(2026, 3, 2, 10, 0, 5, tzinfo=timezone.utc)


@pytest.mark.parametrize("fields", [{"postTurnSummary": "text", "error": {"a": 1}}, {"postTurnSummary": {"status_detail": 3}}])
def test_a_summary_or_error_in_another_shape_is_left_out(env, fields):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"), **fields)
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z")])
    (run,), skipped = su.collect(su.store_dir())
    assert run["summary"] == "" and run["error"] == "" and skipped == []


def test_by_task_lists_the_models_of_the_newest_run_first():
    runs = [_run("inbox", "2026-03-01", "quiet", 0.4, models=["claude-opus-5-5"]),
            _run("inbox", "2026-03-02", "quiet", 0.1, models=["claude-haiku-5-5"]),
            _run("inbox", "2026-03-03", "quiet", 0.1, models=["claude-haiku-5-5"])]
    assert su.by_task(runs)[0]["models"] == ["claude-haiku-5-5", "claude-opus-5-5"]


@pytest.mark.parametrize("kind", ["queue-operation", "attachment", "system"])
def test_the_apps_bookkeeping_after_the_last_reply_does_not_move_the_end(env, kind):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:40Z", output_tokens=1),
                               {"type": kind, "timestamp": "2026-03-02T10:15:40Z"}])
    (run,), _ = su.collect(su.store_dir())
    assert run["end"] == datetime(2026, 3, 2, 10, 0, 40, tzinfo=timezone.utc)


def test_only_the_subagent_with_an_unknown_model_is_unpriced(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:05Z", output_tokens=1)])
    sub = env / ".claude" / "projects" / "-example" / "cli-a" / "subagents"
    for kind, model in (("Explore", "claude-haiku-5-5"), ("reviewer", "future-model")):
        _write(sub / f"agent-{kind}.jsonl", [_with(_usage(f"s-{kind}", "2026-03-02T10:00:09Z", output_tokens=5), model)])
        (sub / f"agent-{kind}.meta.json").write_text(json.dumps({"agentType": kind}))
    (run,), _ = su.collect(su.store_dir())
    assert {a["type"]: a["unpriced"] for a in run["agents"]} == {"Explore": [], "reviewer": ["future-model"]}


@pytest.mark.parametrize("model, end", [("<synthetic>", (10, 0, 40)), (MODEL, (18, 0, 5))])
def test_a_late_notification_moves_the_end_only_with_a_real_reply(env, model, end):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _usage("m1", "2026-03-02T10:00:40Z", output_tokens=1),
                               _turn("2026-03-02T18:00:00Z", origin="task"),
                               _with(_usage("m2", "2026-03-02T18:00:05Z"), model)])
    (run,), _ = su.collect(su.store_dir())
    assert run["end"] == datetime(2026, 3, 2, *end, tzinfo=timezone.utc)


def test_an_error_reply_to_the_first_turn_ends_the_run(env):
    _session(env, "a", scheduledTaskId="inbox-check", cliSessionId="cli-a", createdAt=_ms("2026-03-02T10:00:00Z"))
    _transcript(env, "cli-a", [_turn("2026-03-02T10:00:00Z"), _with(_usage("m1", "2026-03-02T10:03:00Z"), "<synthetic>")])
    (run,), _ = su.collect(su.store_dir())
    assert run["end"] == datetime(2026, 3, 2, 10, 3, tzinfo=timezone.utc)
