#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Token usage of the Claude desktop app's scheduled-task runs, read after the fact.

A run is a desktop session whose per-session file (`<account>/<org>/local_*.json` under
$SIMO_DEV_DESKTOP_SESSIONS, default ~/Library/Application Support/Claude/claude-code-sessions)
carries a string `scheduledTaskId`. Its transcripts are `priorCliSessionIds` then `cliSessionId`
(~/.claude/projects/*/<id>.jsonl, found with one glob per collect), with their subagents; `createdAt` (epoch ms) is its
start and its day (UTC). The app's format is not documented: a scheduled session file that is not
valid JSON, lacks `cliSessionId` or a `createdAt` that reads as a time, has a non-string `scheduledTaskId`, or
whose transcripts are all missing is skipped and named with the reason, never dropped silently.
A file with no `scheduledTaskId` is an ordinary session and is not reported.

The run ends at the first human turn after its first turn (a user record, not a tool result, whose
`turnOrigin` or `origin.kind` is `human`; with no readable timestamp, at the last one seen before
it): what the user did in that session afterwards is not the run's cost, and a usage record with no
readable timestamp in a run that has such an end cannot be placed, so it is left out. Background-task
notifications and interruptions stay in the run. A "Run now" is not told apart from a timed run:
older app versions did not mark a scheduled first turn (`turnOrigin`), so that mark cannot tell the two apart.
`outcome` is `notified` when the main thread called the `PushNotification` tool inside the run,
else `quiet`: for a task that notifies only when it finds something, quiet means empty. A task
that never notifies reads quiet on every run.
`models` names the main thread's models and `agents` sums the run's subagents by type, each with its own;
`end` is the run's last main-thread user or assistant record (the app writes other records long after it),
without a background-task notification that got no model reply. `summary` (`postTurnSummary.status_detail`) and `error`
are the app's own words on the session's last turn: left empty when the user went on after the run, when
missing, or in another shape.
Tokens: the four categories of every usage record inside the run (deduped by message id),
priced as the rest of the flow (transcript_usage.cost; `unpriced` names what is estimated).

    scheduled_usage.py [--days N] [--store DIR]
prints, for the runs started in the last N days (default 7, 0 = every run), one row per task (runs, quiet runs,
mean $ and tokens of a quiet run, mean $ of a notified run, $ total, $ per active day), then one
row per task and day; the skipped files go to stderr. rc 0, 2 when the store does not exist.
lib/flow_dashboard.py shows the same figures in its Scheduled view.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_telemetry as ft  # noqa: E402
import transcript_usage as tu  # noqa: E402

PUSH_TOOL = "PushNotification"
SYNTHETIC = "<synthetic>"  # the model of an assistant record the app wrote itself, such as an API error


def store_dir() -> Path:
    return Path(os.environ.get("SIMO_DEV_DESKTOP_SESSIONS")
                or os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions"))


def _tool_result(obj: dict) -> bool:
    content = (obj.get("message") or {}).get("content")
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _turn(obj: dict) -> bool:
    """A user record that opens a turn: not a tool result, not a meta record."""
    return obj.get("type") == "user" and not obj.get("isMeta") and not _tool_result(obj)


def _human(obj: dict) -> bool:
    origin = obj.get("origin")
    return _turn(obj) and (obj.get("turnOrigin") == "human" or (isinstance(origin, dict) and origin.get("kind") == "human"))


def _notification(obj: dict) -> bool:
    origin = obj.get("origin")
    return _turn(obj) and isinstance(origin, dict) and origin.get("kind") == "task-notification"


def _pushes(obj: dict) -> bool:
    content = (obj.get("message") or {}).get("content") if obj.get("type") == "assistant" else None
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == PUSH_TOOL
                                             for b in content)


class _Scan:
    """Fed a run's main-thread records in order (transcript_usage.read_usage's `visit`): its end (the first
    human turn after the first turn), whether it called PUSH_TOOL before that end and `active`, its last
    user or assistant record before it; a notification after the first turn counts once a model replies (`unanswered`)."""

    def __init__(self) -> None:
        self.started, self.end, self.pushed, self.stopped, self.last = False, None, False, False, None
        self.active: datetime | None = None
        self.unanswered = False

    def __call__(self, obj: dict) -> None:
        if self.stopped:
            return
        ts = tu.parse_ts(obj.get("timestamp"))
        if not self.started and _turn(obj):
            self.started = True
        elif self.started and _human(obj):
            self.stopped = True
            self.end = ts or (self.last + timedelta(microseconds=1) if self.last else None)
            return
        elif _notification(obj):
            self.unanswered = True
        elif _pushes(obj):
            self.pushed = True
        if obj.get("type") == "assistant" and (obj.get("message") or {}).get("model") != SYNTHETIC:
            self.unanswered = False
        if ts:
            self.last = ts
            if obj.get("type") in ("user", "assistant") and not self.unanswered:
                self.active = ts


def _start(data: dict) -> datetime | None:
    """`createdAt` (epoch ms) as a time; None when it is missing, not a number, NaN or out of range."""
    created = data.get("createdAt")
    if not isinstance(created, (int, float)) or isinstance(created, bool):
        return None
    try:
        return datetime.fromtimestamp(created / 1000, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _transcripts() -> dict[str, str]:
    """Every main transcript by session id, from one glob (a duplicated id keeps the first path in sort order,
    as transcript_usage.find_main_transcript does)."""
    out: dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".claude", "projects", "*", "*.jsonl"))):
        out.setdefault(Path(path).stem, path)
    return out


def _agents(records: list[dict]) -> list[dict]:
    """One run's subagent records summed by agent type, costliest first."""
    by_type: dict[str, list[dict]] = {}
    for r in records:
        if r["agent"]:
            by_type.setdefault(r["agent"], []).append(r)
    rows = [{"type": kind, "models": tu.models(rs), "tokens": tu.totals(rs), "cost": sum(tu.dollars(tu.cost(r)) for r in rs),
             "unpriced": tu.unpriced(rs)}
            for kind, rs in by_type.items()]
    return sorted(rows, key=lambda a: (-a["cost"], a["type"]))


def _run(path: Path, data: dict, transcripts: dict[str, str]) -> dict | str:
    """One run, or the reason its file is skipped."""
    task, cli, start = data.get("scheduledTaskId"), data.get("cliSessionId"), _start(data)
    if not isinstance(task, str) or not task:
        return "scheduledTaskId is not a string"
    if not isinstance(cli, str) or not cli:
        return "no cliSessionId"
    if not start:
        return "no valid createdAt"
    prior = data.get("priorCliSessionIds")
    ids = [i for i in prior if isinstance(i, str) and i] if isinstance(prior, list) else []
    mains = [transcripts[i] for i in [*ids, cli] if i in transcripts]
    if not mains:
        return "no transcript"
    scan, records = _Scan(), {}
    for main in mains:
        for transcript, visit in ((main, scan), *((sub, None) for sub in tu.find_subagent_transcripts(main))):
            got = tu.read_usage(transcript, visit)
            if got:
                agent = "" if transcript == main else tu.agent_type(transcript)
                records.update({k: {**r, "agent": agent} for k, r in got[0].items()})
    if scan.end:
        records = {k: r for k, r in records.items() if (ts := tu.parse_ts(r.get("ts"))) and ts < scan.end}
    recap = data.get("postTurnSummary")
    summary, error = recap.get("status_detail") if isinstance(recap, dict) else "", data.get("error")
    return {"task": task, "session": data.get("sessionId") or path.stem, "start": start, "day": start.date().isoformat(),
            "end": max(scan.active or start, start), "models": tu.models(r for r in records.values() if not r["agent"]),
            "agents": _agents(list(records.values())),
            "summary": summary if isinstance(summary, str) and not scan.stopped else "",
            "error": error if isinstance(error, str) and not scan.stopped else "",
            "outcome": "notified" if scan.pushed else "quiet",
            "tokens": tu.totals(records.values()), "cost": sum(tu.dollars(tu.cost(r)) for r in records.values()),
            "unpriced": tu.unpriced(records.values())}


def collect(store: Path, since: datetime | None = None) -> tuple[list[dict], list[tuple[str, str]]]:
    """The scheduled runs started at or after `since` (all of them without it), oldest first, and the
    skipped scheduled session files as (path, reason)."""
    runs, skipped, transcripts = [], [], None
    for path in sorted(store.glob("*/*/local_*.json")):
        try:
            raw = path.read_bytes()
        except OSError as exc:
            skipped.append((str(path), f"unreadable: {exc.strerror}"))
            continue
        if b'"scheduledTaskId"' not in raw:  # an ordinary session: skip the JSON parse
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            skipped.append((str(path), "not valid JSON"))
            continue
        if not isinstance(data, dict):
            skipped.append((str(path), "not a JSON object"))
            continue
        if "scheduledTaskId" not in data:
            continue
        start = _start(data)
        if since and start and start < since:
            continue
        if transcripts is None:
            transcripts = _transcripts()
        got = _run(path, data, transcripts)
        if isinstance(got, str):
            skipped.append((str(path), got))
        else:
            runs.append(got)
    runs.sort(key=lambda r: r["start"])
    return runs, skipped


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def by_task(runs: list[dict]) -> list[dict]:
    """One row per task, costliest first: runs, quiet/notified counts, mean $ and tokens of a quiet run,
    mean $ of a notified run (None without one), $ total, active days, $ per active day and the main
    thread's models, the newest run's first."""
    groups: dict[str, list[dict]] = {}
    for r in runs:
        groups.setdefault(r["task"], []).append(r)
    rows = []
    for task, rs in groups.items():
        quiet = [r for r in rs if r["outcome"] == "quiet"]
        loud = [r for r in rs if r["outcome"] != "quiet"]
        days = len({r["day"] for r in rs})
        total = sum(r["cost"] for r in rs)
        rows.append({"task": task, "runs": len(rs), "quiet": len(quiet), "notified": len(loud),
                     "quiet_cost": _mean([r["cost"] for r in quiet]),
                     "quiet_tokens": _mean([float(sum(r["tokens"].values())) for r in quiet]),
                     "notified_cost": _mean([r["cost"] for r in loud]),
                     "cost": total, "days": days, "per_day": total / days,
                     "models": list(dict.fromkeys(m for r in sorted(rs, key=lambda r: r["start"], reverse=True) for m in r["models"]))})
    return sorted(rows, key=lambda r: (-r["cost"], r["task"]))


def by_day(runs: list[dict]) -> list[dict]:
    """One row per (day, task): runs, quiet runs, $ total; newest day first, costliest task first within a day."""
    cells: dict[tuple[str, str], dict] = {}
    for r in runs:
        c = cells.setdefault((r["day"], r["task"]), {"day": r["day"], "task": r["task"], "runs": 0, "quiet": 0, "cost": 0.0})
        c["runs"] += 1
        c["quiet"] += r["outcome"] == "quiet"
        c["cost"] += r["cost"]
    return sorted(cells.values(), key=lambda c: (c["day"], c["cost"]), reverse=True)


def _usd(value: float | None) -> str:
    return "—" if value is None else ft._usd(value)


def _tok(value: float | None) -> str:
    return "—" if value is None else f"{value / 1e3:.0f}k" if value >= 1e3 else f"{value:.0f}"


def report(runs: list[dict], since: datetime | None) -> str:
    approx = "≈" if any(r["unpriced"] for r in runs) else ""
    width = max([len(r["task"]) for r in runs] + [4])
    window = f"started since {since:%Y-%m-%d %H:%M} UTC" if since else "any start"
    lines = [f"scheduled runs, {window}: {len(runs)} "
             f"(quiet = no {PUSH_TOOL} call; days in UTC){' · ≈ some tokens priced as ' + tu.FALLBACK_MODEL if approx else ''}",
             "",
             f"{'task':<{width}}  runs  quiet  $/quiet run  tok/quiet run  $/notified run  $ total  $/active day"]
    for r in by_task(runs):
        lines.append(f"{r['task']:<{width}}  {r['runs']:>4}  {r['quiet']:>5}  {_usd(r['quiet_cost']):>11}  "
                     f"{_tok(r['quiet_tokens']):>13}  {_usd(r['notified_cost']):>14}  {_usd(r['cost']):>7}  {_usd(r['per_day']):>12}")
    lines += ["", f"{'day':<10}  {'task':<{width}}  runs  quiet  $ total"]
    for c in by_day(runs):
        lines.append(f"{c['day']:<10}  {c['task']:<{width}}  {c['runs']:>4}  {c['quiet']:>5}  {_usd(c['cost']):>7}")
    return "\n".join(lines)


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scheduled_usage.py")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--store", default="")
    args = parser.parse_args(argv)
    store = Path(args.store) if args.store else store_dir()
    if not store.is_dir():
        print(f"scheduled_usage: no desktop session store at {store}", file=sys.stderr)
        return 2
    since = (now or datetime.now(timezone.utc)) - timedelta(days=args.days) if args.days else None
    runs, skipped = collect(store, since)
    for path, reason in skipped:
        print(f"scheduled_usage: skipped {path}: {reason}", file=sys.stderr)
    print(report(runs, since))
    return 0


if __name__ == "__main__":
    sys.exit(main())
