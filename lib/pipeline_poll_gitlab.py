#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Poll GitLab pipelines for <branch> until a terminal status or a ceiling comes
due. Python port of the GitLab poll body formerly embedded in the retired
mr-followup skill's pipeline-scripts.md (OSS migration step 7c) -- same env
vars, same exit-code contract, same sticky SEEN flag, same unanchored -- but now
literal, not regex -- substring match against <branch> (the bash predecessor used
`grep`, a BRE, so a branch containing `.`/`+` matched as a regex wildcard; this
port narrows that to a plain substring check, deliberately, since the regex
reading only ever produced unwanted extra matches).

Unlike the bash predecessor, this is a static file taking <worktree-abs>/<branch>
as argv instead of being rewritten per-task with substituted literals (approved
design, Decision 2) -- matching how pipeline_poll_github.py is invoked.

Usage: pipeline_poll_gitlab.py <worktree-abs> <branch> [<mr-iid>]
Exit codes (the verdict):
  0  a pipeline reached a terminal status -- a `failed` one is still 0: the poll
     reports, it does not judge
  1  refused to start (missing argv, empty <branch> or <worktree-abs>, an <mr-iid> that
     is not a number, <worktree-abs> does not resolve to a real directory, or HEAD does
     not resolve in it), or glab cannot run in <worktree-abs> (worktree gone mid-poll,
     glab missing or not executable)
  3  no pipeline exists for <branch> at HEAD, and a reachable forge said so -- after the
     POLL_NOPIPE_MAX_WAIT ceiling, or at once (a `NO CI CONFIG` line) when the no-CI
     probe below finds no CI config for <branch>. With <mr-iid>: the merge request has
     no head pipeline, or its head commit is not HEAD
  4  a ceiling came due with no terminal status -- still transitional, a pipeline
     that vanished from the list, or a line matched with an unparseable status. With
     <mr-iid>, also at once: the merge request's head moved off HEAD after HEAD's
     pipeline was seen
  5  the read that hit the ceiling could not be verified, so the state is
     UNVERIFIED -- never treated as green. With <mr-iid>, also: the merge request is at
     HEAD and its head pipeline runs on another commit (at the POLL_NOPIPE_MAX_WAIT
     ceiling, or at once after HEAD's pipeline was seen)

With <mr-iid> the verdict is the merge request's `head_pipeline`, read on every poll with
`glab api projects/:id/merge_requests/<mr-iid>`; `glab pipeline list` is not called. It is
the field `mr_followup.py merge-info` prints. Here it counts only while its `sha` and
the merge request's own are both HEAD, which merge-info does not check. Why not the
list: a project that runs a push pipeline and a merge request pipeline has two on one
commit, and the second has ref `refs/merge-requests/<iid>/head`, which the match
against <branch> skips -- the poll said `success` for the push one while the other was
still running (one case, 2026-12-25).
Measured that day on one self-hosted GitLab, 28 merge requests on 10 projects:
`head_pipeline` was the `merge_request_event` pipeline where the project runs one (4
merge requests, 2 projects), else the push pipeline, each time on the merge request's
own `sha`. A merged-results pipeline runs on a merge commit GitLab makes, so its `sha`
should not be HEAD and the poll should end 5: read from GitLab's documentation, not
measured. A terminal status on the poll's first read is read again one interval later
unless the pipeline's `source` is `merge_request_event`: a merge request opened after
its branch's push pipeline concluded may show that pipeline as head until its own
exists. That window is assumed, not measured on a forge. When POLL_MAX_WAIT is already
due on that first read (set to 0, or a read slower than it) there is no second read
and the poll ends 4. Without <mr-iid> nothing below changes.

Two ceilings: POLL_NOPIPE_MAX_WAIT (default 300s) bounds "nothing matches <branch>
yet"; POLL_MAX_WAIT (default 1800s) bounds "a pipeline is visible but has not
concluded" -- these are different waits, gated on a sticky SEEN flag. POLL_INTERVAL
(default 30s) is the gap between polls. Both ceilings and the interval are wall
clock (time.monotonic()), not a count of sleeps, so per-poll `glab` latency counts
against them.

Pinned to HEAD: the SHA of <worktree-abs>'s HEAD is resolved once at startup and the
list is filtered server-side with `glab pipeline list --sha <HEAD>`. Right after a push
the newest pipeline on the branch is still the previous commit's, often already
concluded; unfiltered, the poll reported it as the verdict. Until HEAD's own pipeline
appears, nothing is seen, so POLL_NOPIPE_MAX_WAIT bounds the wait. The substring match
against <branch> stays: a tag pipeline can share the SHA. With <mr-iid> the pin is the
head pipeline's `sha`.

No-CI probe: on the first successful read (`glab pipeline list`, or the merge request)
that shows nothing for HEAD while nothing has been seen yet, the poll asks GitLab once
whether a pipeline can exist at all (Auto DevOps off, ci_config_path empty or local,
config file missing on <branch>). When it finds no CI config, the poll ends with rc 3
at once instead of waiting the POLL_NOPIPE_MAX_WAIT ceiling; any other answer keeps the
ceiling. It is skipped while the merge request shows a head pipeline on another commit:
a pipeline exists, and that case ends 5. Known cases the probe cannot see, each an
early (never green) rc 3 -- an observed list, not a closed one: pipeline/scan execution
policies (GitLab Ultimate), `external` pipelines a CI outside GitLab creates by posting
a commit status, and merged-results pipelines whose merge ref carries a config this
branch lacks. A `glab` without `--sha` fails every read, ending rc 5.

Launch it in the background and never pipe it: the exit code is the verdict, and a
pipe swallows it. Env vars, same names and defaults on both forges: POLL_INTERVAL
(30s), POLL_NOPIPE_MAX_WAIT (300s, nothing seen for HEAD yet), POLL_MAX_WAIT (1800s,
seen but not concluded); POLL_NOPIPE_MAX_WAIT is clamped down to POLL_MAX_WAIT. Both
ceilings are gated on the CURRENT read's success: a forge that dies mid-poll ends
rc 5, never a stale 3 or 4 from an earlier read. Observed limits, not a closed set:
when the remote branch is ahead of the local HEAD (another session pushed), GitLab
without <mr-iid> reports the local HEAD's own, possibly older, pipeline; with it GitLab
ends 3, or 4 at once when HEAD's pipeline had been seen, and so does GitHub (`NO CHECKS
for <sha>`, `HEAD MOVED`).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import NamedTuple
from urllib.parse import quote

TRANSITIONAL = {"running", "pending", "created", "preparing",
                "waiting_for_resource", "scheduled", "canceling"}
STATUS_RE = re.compile(r"\(([a-z_]+)\)")
NO_FILE_MESSAGE = "404 File Not Found"


def _coerce_int(value: str, default: int) -> int:
    """Digit-only, length-capped at 9 (a deliberate margin under the 19-digit wall
    where a signed 64-bit comparison would otherwise misbehave). `isascii()`
    matters: `str.isdigit()` alone also accepts non-ASCII digit characters (e.g.
    the superscript '²') that `int()` cannot parse, which would crash instead of
    falling back to the default -- bash's `[[ =~ ^[0-9]+$ ]]` is ASCII-only, so
    this keeps the same, narrower acceptance set."""
    if not (value.isascii() and value.isdigit()) or len(value) > 9:
        return default
    return int(value)


def _head_sha(worktree: str) -> str:
    """The commit the poll is about: the worktree's HEAD, just pushed. "" when it
    cannot be resolved (not a repo, unborn HEAD, missing directory)."""
    try:
        result = subprocess.run(["git", "-C", worktree, "rev-parse", "--verify", "--quiet", "HEAD"],
                                capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _glab_api(worktree: str, endpoint: str) -> tuple[int, object]:
    try:
        result = subprocess.run(["glab", "api", endpoint], cwd=worktree, capture_output=True, text=True)
    except OSError:
        return 1, None  # ambiguous; the next `pipeline list` reports the vanished worktree
    try:
        body = json.loads(result.stdout)
    except ValueError:
        body = None
    return result.returncode, body


def _no_ci_reason(worktree: str, branch: str) -> str:
    """Non-empty only when the probe finds no CI config for <branch>:
    Auto DevOps off, ci_config_path empty or local, and the config file answering
    `404 File Not Found` on <branch> (glab 1.119.0, measured 2026-09-30; a missing ref
    answers `404 Commit Not Found` instead). Every other outcome -- an api error, a
    remote/cross-project config path, a response without the ci_config_path key, any
    other 404 -- returns "" so the caller keeps the ceiling."""
    rc, project = _glab_api(worktree, "projects/:id")
    if rc != 0 or not isinstance(project, dict) or project.get("auto_devops_enabled") is not False:
        return ""
    if "ci_config_path" not in project:
        return ""
    path = project["ci_config_path"] or ".gitlab-ci.yml"
    if "@" in path or "://" in path:
        return ""
    rc, body = _glab_api(worktree, "projects/:id/repository/files/{}?ref={}".format(
        quote(path, safe=""), quote(branch, safe="")))
    if rc != 0 and isinstance(body, dict) and body.get("message") == NO_FILE_MESSAGE:
        return "no {} on the branch, no remote ci_config_path, Auto DevOps off".format(path)
    return ""


NOT_A_RESULT = "Nothing to wait for: this is not a pipeline result."


class Read(NamedTuple):
    """One read of the forge about HEAD's pipeline."""
    rc: int              # glab's exit code; 1 as well when its answer is not what was asked for
    err: str             # what rc 5 reports
    line: str = ""       # HEAD's pipeline as printed on every poll; "" when this read shows none
    status: str = ""
    absent: tuple = ()   # the verdict when nothing was seen by the ceiling: (exit code, text before the elapsed time, text after)
    gone: tuple = ()     # the verdict, same shape, as soon as this read follows one that saw HEAD's pipeline
    unsettled: bool = False  # a terminal status here may be replaced: not a merge request pipeline


def _read_branch(worktree: str, sha: str, branch: str) -> Read:
    """One read of the pipelines of <sha>: the first line naming <branch>."""
    result = subprocess.run(["glab", "pipeline", "list", "--sha", sha], cwd=worktree,
                            capture_output=True, text=True)
    # Literal substring, not the bash predecessor's `grep "<branch>"` (BRE) --
    # deliberately narrower: a branch containing `.`/`+` no longer matches as a
    # regex wildcard, which only ever caused unwanted extra matches there.
    line = next((candidate for candidate in result.stdout.splitlines() if branch in candidate), "")
    match = STATUS_RE.search(line)
    absent = (3, "NO PIPELINE for '{}' at {}".format(branch, sha[:12]),
              "glab listed pipelines and none matched. " + NOT_A_RESULT)
    return Read(result.returncode, result.stderr, line, match.group(1) if match else "", absent)


def _read_mr(worktree: str, sha: str, iid: str) -> Read:
    """One read of merge request <iid>: the line and status are its head pipeline's, and
    empty unless that pipeline runs on <sha>. An answer that is not a merge request (no
    JSON object, no `sha`) is a failed read, rc 1."""
    result = subprocess.run(["glab", "api", "projects/:id/merge_requests/{}".format(iid)], cwd=worktree,
                            capture_output=True, text=True)
    try:
        mr = json.loads(result.stdout)
    except ValueError:
        mr = None
    if result.returncode != 0:
        return Read(result.returncode, result.stderr)
    if not isinstance(mr, dict) or not mr.get("sha"):
        return Read(1, "no merge request with a head commit in its answer")
    pipeline = mr.get("head_pipeline") or {}
    head, at = str(mr["sha"]), str(pipeline.get("sha") or "")
    if head == sha and at == sha:
        status = str(pipeline.get("status") or "")
        return Read(0, result.stderr, "({}) • #{} {}".format(status, pipeline.get("id"), pipeline.get("ref")), status,
                    unsettled=pipeline.get("source") != "merge_request_event")
    where = "NO PIPELINE for {} on MR !{}".format(sha[:12], iid)
    if head != sha:
        absent = (3, where, "the MR head is {}, not HEAD: the push has not reached the MR, HEAD was never pushed, "
                            "or the remote branch moved past the local HEAD. {}".format(head[:12], NOT_A_RESULT))
        gone = (4, "HEAD MOVED", "the head of MR !{} is now {}, not {}, whose pipeline was seen without a final "
                                 "verdict. Go look at the MR.".format(iid, head[:12], sha[:12]))
    elif at:
        absent = gone = (5, "UNKNOWN", "MR !{} is at {} but its head pipeline runs on {}, so the pipeline state of "
                                       "HEAD is unverified. Not a green pipeline; go look at the MR.".format(
                                           iid, sha[:12], at[:12]))
    else:
        absent, gone = (3, where, "the MR has no head pipeline. " + NOT_A_RESULT), ()
    return Read(0, result.stderr, absent=absent, gone=gone)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("pipeline_poll_gitlab: usage: pipeline_poll_gitlab.py <worktree-abs> <branch> [<mr-iid>]",
              file=sys.stderr)
        return 1
    worktree, branch = argv[0], argv[1]
    iid = argv[2] if len(argv) > 2 else ""
    if iid and not (iid.isascii() and iid.isdigit()):
        print("pipeline_poll_gitlab: <mr-iid> '{}' is not a number — refusing to poll".format(iid),
              file=sys.stderr)
        return 1
    if not branch:
        print("pipeline_poll_gitlab: empty <branch> literal — refusing to poll: "
              "an unanchored substring match against it would match every pipeline",
              file=sys.stderr)
        return 1
    if not worktree:
        print("pipeline_poll_gitlab: empty <worktree-abs> literal — refusing to poll: "
              "git -C \"\" would read the process cwd's HEAD", file=sys.stderr)
        return 1
    sha = _head_sha(worktree)
    if not sha:
        print("pipeline_poll_gitlab: cannot resolve HEAD in '{}' — refusing to poll: without "
              "the pushed commit's SHA the newest pipeline on the branch may belong to an "
              "older commit".format(worktree), file=sys.stderr)
        return 1

    interval = _coerce_int(os.environ.get("POLL_INTERVAL", ""), 30)
    max_wait = _coerce_int(os.environ.get("POLL_MAX_WAIT", ""), 1800)
    nopipe_max_wait = _coerce_int(os.environ.get("POLL_NOPIPE_MAX_WAIT", ""), 300)
    if interval < 1:
        interval = 30
    if nopipe_max_wait > max_wait:
        nopipe_max_wait = max_wait

    if iid:
        read, what = (lambda: _read_mr(worktree, sha, iid)), "read MR !" + iid
    else:
        read, what = (lambda: _read_branch(worktree, sha, branch)), "list pipelines"

    start = time.monotonic()
    seen = False
    probed = False
    first = True
    while True:
        try:
            rc, err, line, status, absent, gone, unsettled = read()
        except OSError as exc:
            print("pipeline_poll_gitlab: cannot reach worktree '{}' (worktree gone or unusable, or "
                  "glab missing) — refusing to poll: {}".format(
                worktree, exc), file=sys.stderr)
            return 1
        elapsed = int(time.monotonic() - start)
        if line:
            seen = True

        print("{} status={} glab_rc={} elapsed={}s | {}".format(
            time.strftime("%H:%M:%S"), status or "none", rc, elapsed, line))

        if rc == 0 and not line and not seen and not probed and absent[0] == 3:
            probed = True
            reason = _no_ci_reason(worktree, branch)
            if reason:
                print("NO CI CONFIG for '{}' after {}s — {}. No pipeline is expected: "
                      "this is not a pipeline result.".format(
                          branch, int(time.monotonic() - start), reason))
                return 3

        if status in TRANSITIONAL:
            pass
        elif status == "":
            if line:
                print("Pipeline line matched but its status did not parse — retrying")
        elif unsettled and first:
            print("Status {} on the first read, from a pipeline that is not a merge request pipeline — "
                  "reading again: the merge request's own may not exist yet".format(status))
        else:
            print("Pipeline done: {}".format(status))
            return 0
        first = False

        if seen and gone:
            code, before, after = gone
            print("{} after {}s — {}".format(before, elapsed, after))
            return code

        if not seen and elapsed >= nopipe_max_wait:
            due = "nopipe"
        elif elapsed >= max_wait:
            due = "maxwait"
        else:
            due = ""

        if due:
            if rc != 0:
                cause = " ".join(err.split())
                print("UNKNOWN after {}s — glab could not {} (rc={}), so the "
                      "pipeline state for '{}' is unverified. Not a green pipeline. "
                      "glab said: {}".format(elapsed, what, rc, branch, cause))
                return 5
            if due == "nopipe":
                code, before, after = absent
                print("{} after {}s — {}".format(before, elapsed, after))
                return code
            print("TIMED OUT after {}s — last status={}, pipeline_seen={}. No terminal "
                  "status was read; go look at the MR.".format(
                      elapsed, status or "none", int(seen)))
            return 4

        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
