#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Poll the builds of an Azure Repos PR until each one has concluded. Same exit codes, env vars and use as
lib/pipeline_poll_github.py: run it in the background, never piped.

Usage: pipeline_poll_azure.py <pr_number> <worktree-abs>
  0  every build of HEAD concluded, a failed one too: the poll reports, it does not judge
  1  refused to start: bad arguments, no HEAD, or not signed in
  3  no builds for HEAD, and Azure DevOps said so
  4  no conclusion: builds still running at the ceiling, or the PR moved off HEAD after its builds were seen
  5  UNVERIFIED: the last read failed, or builds exist and none can be tied to HEAD

Which builds count: `builds_of` in lib/azure_devops.py. While the latest build of some pipeline is not on HEAD, a new one
may be about to start, so an early conclusion waits for POLL_NOPIPE_MAX_WAIT and then names those left out.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import azure_devops as az  # noqa: E402
from pipeline_poll_github import _coerce_int, _head_sha  # noqa: E402


def _dump(builds: list[dict]) -> str:
    return "\n".join("  {}: status={} result={} {}".format(
        b["definition"].get("name"), b["status"], b.get("result"), ((b.get("_links") or {}).get("web") or {}).get("href", ""))
        for b in builds)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0].isdigit() or not argv[1]:
        print("pipeline_poll_azure: usage: pipeline_poll_azure.py <pr_number> <worktree-abs>", file=sys.stderr)
        return 1
    number, worktree = argv
    sha = _head_sha(worktree)
    if not sha:
        print(f"pipeline_poll_azure: cannot resolve HEAD in '{worktree}': refusing to poll", file=sys.stderr)
        return 1
    try:
        slug = az.slug_of(worktree)
        az.authorization()
    except az.AzureError as e:
        print(f"pipeline_poll_azure: {e}", file=sys.stderr)
        return 1

    interval = _coerce_int(os.environ.get("POLL_INTERVAL", ""), 30) or 30
    max_wait = _coerce_int(os.environ.get("POLL_MAX_WAIT", ""), 1800)
    first_wait = min(_coerce_int(os.environ.get("POLL_NOPIPE_MAX_WAIT", ""), 300), max_wait)
    start, seen = time.monotonic(), False
    while True:
        head, builds, elsewhere, error = "", [], [], ""
        try:
            pr = az.get_pr(slug, number)
            head = az.summary(slug, pr)["head"]
            if head == sha:
                builds, elsewhere = az.builds_of(slug, pr, sha)
        except az.AzureError as e:
            error = str(e)
        elapsed = int(time.monotonic() - start)
        seen = seen or bool(builds)
        running = sum(b["status"] != "completed" for b in builds)
        print(f"{time.strftime('%H:%M:%S')} builds={len(builds)} running={running} not_on_head={len(elsewhere)} "
              f"head={head[:12] or 'unknown'} read_ok={int(not error)} ({elapsed}s)", flush=True)

        if builds and not running and (not elsewhere or elapsed >= first_wait):
            print(f"All builds concluded: {az.verdict(builds, elsewhere)}.")
            if elsewhere:
                print(az.NOT_ON_HEAD + ", ".join(elsewhere))
            print(_dump(builds))
            return 0
        if seen and head and head != sha:
            print(f"HEAD MOVED after {elapsed}s: PR !{number} is now at {head[:12]}, not {sha[:12]}. No conclusion was read.")
            return 4
        if elapsed >= (max_wait if seen else first_wait):
            if error:
                print(f"UNKNOWN after {elapsed}s: the builds of PR !{number} could not be read, not a green build. {error}")
                return 5
            if seen:
                print(f"TIMED OUT after {elapsed}s: running={running}. No conclusion was read; go look at the PR.")
                print(_dump(builds))
                return 4
            if head != sha:
                print(f"NO BUILDS for {sha[:12]} on PR !{number} after {elapsed}s: the PR is at {head[:12]}, not HEAD. "
                      "Not a build result.")
                return 3
            if elsewhere:
                print(f"UNKNOWN after {elapsed}s: PR !{number} has builds, none tied to {sha[:12]} ({', '.join(elsewhere)}). Not a green build.")
                return 5
            print(f"NO BUILDS on PR !{number} at {sha[:12]} after {elapsed}s. Not a build result.")
            return 3
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
