#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
r"""MR follow-up and merge helpers of simo-dev:task-intake phases 9-10.

  mr_followup.py detect --repo W [--number N]
  mr_followup.py push   --repo W --forge <forge> --iteration N
  mr_followup.py pipeline|comments|merge-info --repo W --number N

What differs between forges (CLI calls, field names, messages) is in lib/forges/.

Stdout is `key: value` lines only (`note:`, `warning:`, `ahead:`, `drops:`, `candidate:` repeat), except pipeline and comments;
sibling scripts' and forge CLIs' stderr passes through. --repo: as lib/mr_create.py (an absolute
worktree toplevel on a branch, else STOP before git or the forge is asked). Shared with that script:
repo/branch resolution, forge detection, the MR/PR view and the CodeReview transition. Every glab/gh call runs with cwd=W and no -R (mr_create.py docstring), except in
merge-info, whose printed command must work from any directory.

detect  rc 0 done; 1 STOP; 2 bad args (also python's rc when the plugin root was unbound and this
        file cannot be opened: re-issue the block); 3 ASK; 4 STOP: no MR/PR (nothing to follow up).
  1. `forge:`, `slug:`, `api_host:`, `branch:` (detect_remote.detect; unknown forge -> STOP).
  2. View: `glab mr view <branch> -F json` / `gh pr view <branch> --json ...`. A failed view proves
     nothing (expired token, network, wrong cwd all fail alike), so check_mr_state.py decides:
     no MR/PR -> rc 4 with the create hint; anything but an answer (missing guard, empty stdout,
     rc 2) -> STOP "NOT verified"; an answer -> the first call was transient: re-view once, a second
     failure -> STOP. Source/head branch other than <branch> -> ASK (the CLI resolved another MR).
     GitHub: more than one same-repo open PR for the head (`gh pr list --head`; cross-repository
     PRs from a fork with a same-named branch are ignored) -> `candidate:` lines + ASK; a failed list
     only warns. --number N (the IID / PR number the user picked after an ASK) views that MR/PR
     instead of <branch> and skips the second-PR check, so the re-run prints the fields an ASK
     withheld; its source branch name must still be <branch> (else STOP: this worktree pushes
     <branch>, which never reaches that MR/PR; a fork PR with the same branch name is not told
     apart here) and a number that does not exist STOPs. Later steps still look the MR/PR up by
     <branch> (the push guard, the head-SHA read): with several open PRs on one head they may answer
     about another of them, which only matters for the state check - all share the head branch.
     A branch named with digits only STOPs in detect and push: the forge CLIs read it as an MR/PR number,
     so every branch-keyed lookup would answer about an unrelated MR/PR.
  3. `base:`, `iid:` (GitLab) or `pr:` (GitHub), `url:`, `draft: yes|no`, `state:`, `open:
     yes|no|unknown`. GitLab: check_mr_state.py is the authority (the view's state is
     informational): empty stdout, a missing guard or an unknown rc -> `warning:` NOT verified and
     `open: unknown`, never a fabricated state; rc 1 -> `open: no`. GitHub: the view's state.
     Warn-only: the push guard (push below) is what stops.
  4. CodeReview transition of derive_ticket_key.py's key (mr_create.codereview: `transition:` or
     `warning:`, never a stop) - catches MRs opened by hand after the push.
  5. Unless `open: no`: `git fetch origin --prune`, stack_record.py check --base <base>. rc 0 ->
     record --target <base> (refreshes the fork point; clears the record when <base> is the default
     branch), `stack: ok`; rc 1 -> its `rebase:`/`drops:` lines, `stack: parent-merged` (the caller
     asks before rebasing); other rc -> `warning:`, `stack: unverified`.

push  rc 0 pushed; 1 STOP MR/PR not open; 2 STOP the guard never ran or never answered (also bad
      args, or this file unreachable); 3 STOP the guard answered "could not verify"; 4 STOP push rejected.
  check_mr_state.py <branch> --forge F --cwd W; the file missing or empty stdout -> rc 2 before any
  rc is read (a truncated script exits 0 with empty stdout, which would read as open); rc 0 (open)
  or 3 (not found, warned: unexpected mid-loop) -> `git push -u origin <branch>` (never a force push),
  `pushed:`, then flow_telemetry.py event --type retry iteration=N (`retry:`, failure warns); rc 1
  -> rc 1, nothing pushed (pushing after a mid-session merge recreates the deleted branch as an
  orphan, incident 2026-07-17); any other rc -> rc 3. A rejected push -> rc 4: fetch, rebase, retry.

--number N below is the IID / PR number detect printed as `iid:` or `pr:`; an unknown forge STOPs, rc 1.

pipeline    runs the forge's poll script (`pipeline_argv`) and exits with its rc; the rcs are the same on every
            forge, see lib/pipeline_poll_gitlab.py. Run it in the background, never piped.
comments    runs the forge's open review comments script (`comments_argv`) and exits with its rc.
merge-info  reads the MR/PR and merges nothing; one whose source branch is not <branch> STOPs. `url:`, `state: open|merged|closed` (else the forge's own word), `sha:` the
            head, `pipeline:` its status (`none` = no pipeline; GitHub: open only), `merge_sha:` once merged, `note:` lines, and only when open
            `run:`, the merge command. It is pinned to `sha:`: a push after this read makes the forge refuse it.
            The caller runs it, so the merge stays a command of its own, visible to permission checks. rc 1 STOP: no answer.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys

import mr_create as mc
from mr_create import FORGES, ForgeError, Stop, put

LIB = mc.LIB


class Ask(Stop):
    key = "ASK"

    def __init__(self, reason: str) -> None:
        super().__init__(reason, 3)


def guard_state(repo: str, branch: str, tool: str) -> tuple[str, int, str]:
    """check_mr_state.py's verdict: ("missing"|"silent"|"answer", rc, state)."""
    guard = LIB / "check_mr_state.py"
    if not guard.is_file():
        return "missing", 0, str(guard)
    res = mc.sib("check_mr_state.py", branch, "--forge", tool, "--cwd", repo)
    state = (res.stdout or "").strip()
    return ("answer" if state else "silent"), res.returncode, state


def numeric_branch(branch: str) -> None:
    if branch.isdigit():
        raise Stop(f"branch '{branch}' is digits only: the forge CLIs read it as an MR/PR number, so every lookup by branch "
                   "would answer about an unrelated MR/PR — rename the branch")


def first_view(repo: str, kind: str, branch: str, ref: str, slug: str):
    f = FORGES[kind]
    noun = f.NOUN
    view = mc.view_fields(repo, kind, ref)
    if view is not None:
        return view, None
    verdict = guard_state(repo, ref, kind)
    how, rc, state = verdict
    if how == "answer" and rc == 3 and ref != branch:
        raise Stop(f"{noun} {ref} not found on `{slug}` — the picked number is wrong; ask again")
    if how == "answer" and rc == 3:
        raise Stop(f"No {noun} for branch `{branch}` on `{slug}`. To open one: `{f.CREATE_HINT}`, then re-invoke this skill.", 4)
    if how != "answer" or rc not in (0, 1):
        why = {"missing": f"guard unreachable at {state}", "silent": f"rc {rc}, no output: the helper never answered"}
        raise Stop(f"{noun} state NOT verified for '{branch}' — {why.get(how, f'rc {rc}, reported {state!r}')}; "
                   "the view failed too (stderr above), so nothing was established")
    view = mc.view_fields(repo, kind, ref)
    if view is None:
        raise Stop(f"{' '.join(f.view_argv(ref)[:3])} failed twice for '{branch}' (stderr above) "
                   f"while the {noun} exists — re-invoke once the forge answers")
    put("note", f"the first {f.CLI} view call failed and was retried once (the state check reached the {noun})")
    return view, verdict


def open_by_guard(repo: str, kind: str, branch: str, ref: str, number: str, verdict) -> str:
    f = FORGES[kind]
    noun = f.NOUN
    how, rc, state = verdict or guard_state(repo, ref, kind)
    if how == "missing":
        put("warning", f"{noun} state NOT verified — guard unreachable at {state}. State unknown: restart the session.")
    elif how == "silent":
        put("warning", f"{noun} state NOT verified for '{branch}' — rc {rc}, no output: the helper never answered.")
    elif rc == 0:
        return "yes"
    elif rc == 1:
        put("warning", f"{noun} {f.MARK}{number} for branch '{branch}' is in state '{state}' (expected '{f.OPEN_STATE}').")
        return "no"
    elif rc == 3:
        put("warning", f"no {noun} found for branch '{branch}' by the state check — nothing to follow up on yet.")
    else:
        put("warning", f"{noun} state NOT verified for '{branch}' — rc {rc}, reported '{state}'.")
    return "unknown"


def one_open(repo: str, kind: str, branch: str) -> None:
    f = FORGES[kind]
    argv = f.open_list_argv(branch)
    if argv is None:
        return
    res = mc.forge(repo, *argv)
    try:
        prs = json.loads(res.stdout) if res is not None and res.returncode == 0 else None
    except json.JSONDecodeError:
        prs = None
    if not isinstance(prs, list):
        mc.relay(res)
        put("warning", f"{' '.join(argv[:3])} failed — could not check for a second open {f.NOUN} on this head (continuing)")
        return
    prs = f.open_list(prs)
    if len(prs) > 1:
        for number, url in prs:
            put("candidate", f"{f.MARK}{number} {url}")
        raise Ask(f"{len(prs)} open {f.NOUN}s for '{branch}' — ask which one to follow, then re-run detect with --number <its number>")


def stack(repo: str, base: str) -> None:
    if mc.git(repo, "fetch", "origin", "--prune", "--quiet").returncode != 0:
        put("warning", "git fetch origin failed — the stack check reads possibly stale refs (continuing)")
    res = mc.sib("stack_record.py", "check", "--repo", repo, "--base", base)
    if res.returncode == 1:
        for line in (res.stdout or "").splitlines():
            key, sep, value = line.partition(": ")
            put(key, value) if sep and key in ("rebase", "drops") else put("note", line)
        put("stack", "parent-merged")
        return
    if res.returncode != 0:
        put("warning", f"stack_record.py check failed (rc {res.returncode}) — a parent merged rewritten would go "
                       "unnoticed (continuing)")
        put("stack", "unverified")
        return
    rec = mc.sib("stack_record.py", "record", "--repo", repo, "--target", base)
    if rec.returncode != 0:
        put("warning", f"stack_record.py record failed (rc {rec.returncode}) — the stacked-parent record was not "
                       "refreshed (continuing)")
    put("stack", "ok")


def remote(repo: str) -> tuple[str, str, str]:
    found = mc.detect_remote(repo)
    if not found:
        raise Stop("could not detect the forge from origin (detect_remote stderr above)")
    return found


def detect(repo: str, branch: str, number: str) -> int:
    kind, slug, api_host = remote(repo)
    put("forge", kind)
    put("slug", slug)
    put("api_host", api_host)
    put("branch", branch)
    f = FORGES[kind]
    noun, mark = f.NOUN, f.MARK
    numeric_branch(branch)
    ref = number or branch
    view, verdict = first_view(repo, kind, branch, ref, slug)
    if number and view["source"] != branch:
        raise Stop(f"{noun} {mark}{number}'s source branch is '{view['source']}', not the local branch '{branch}' — "
                   f"this worktree cannot push to it: follow it from a checkout of '{view['source']}'")
    if number:
        put("note", f"following {noun} {mark}{number} as picked; no second-PR check")
    elif view["source"] != branch:
        raise Ask(f"{f.CLI} resolved {noun} {mark}{view['number']} with source branch '{view['source']}', not "
                  f"'{branch}' — ask which {noun} to follow; only one whose source branch is '{branch}' can be "
                  "followed from here: re-run detect with --number <it>")
    if not number:
        one_open(repo, kind, branch)
    if not view["base"]:
        raise Stop(f"the {noun} view of '{branch}' carries no target branch — cannot follow up")
    put("base", view["base"])
    put(f.NUMBER_KEY, view["number"])
    put("url", view["url"])
    put("draft", "yes" if view["draft"] else "no")
    put("state", view["state"])
    if f.STATE_FROM_GUARD:
        is_open = open_by_guard(repo, kind, branch, ref, view["number"], verdict)
    elif view["state"].upper() == f.OPEN_STATE.upper():
        is_open = "yes"
    else:
        put("warning", f"{noun} {mark}{view['number']} for branch '{branch}' is in state '{view['state']}' (expected '{f.OPEN_STATE}').")
        is_open = "no"
    put("open", is_open)
    mc.codereview(mc.sib("derive_ticket_key.py", branch, "--cwd", repo).stdout.strip(), repo)
    if is_open == "no":
        put("stack", "skipped (MR not open)")
    else:
        stack(repo, view["base"])
    return 0


def push(repo: str, branch: str, forge: str, iteration: int) -> int:
    numeric_branch(branch)
    lost = "Pushing blind risks recreating a merged branch as an orphan. The fix commit is local."
    how, rc, state = guard_state(repo, branch, forge)
    if how == "missing":
        raise Stop(f"could not verify MR state for '{branch}' — the guard is not at {state}, so it never ran: the plugin "
                   f"dir is incomplete, restart the session to rebind the plugin root. {lost}", 2)
    if how == "silent":
        raise Stop(f"could not verify MR state for '{branch}' — the guard exited rc {rc} but printed nothing, so it "
                   "never answered: a crashing or truncated check_mr_state.py (a crash leaves a line on stderr above, "
                   f"a truncation nothing), not a bad token. {lost}", 2)
    if rc == 1:
        raise Stop(f"MR/PR for '{branch}' is now '{state}' (not open) — likely merged/closed mid-session; pushing would recreate "
                   f"'{branch}' as an orphan. The fix commit is local, ready to cherry-pick onto a fresh branch.", 1)
    if rc not in (0, 3):
        raise Stop(f"could not verify MR state for '{branch}' (rc {rc}, '{state}': forge CLI missing, bad token, network "
                   f"down or a transient forge error). {lost} Re-run once the guard can verify again.", 3)
    if rc == 3:
        put("warning", f"no MR found for '{branch}' mid-loop — an MR should exist by now.")
    res = subprocess.run(["git", "-C", repo, "push", "-u", "origin", branch], capture_output=True, text=True)
    sys.stderr.write(res.stdout + res.stderr)
    if res.returncode != 0:
        raise Stop(f"git push rejected (rc {res.returncode}, git's error above) — fetch, rebase onto origin/{branch} "
                   "and retry the round; never force-push", 4)
    put("pushed", branch)
    event = mc.sib("flow_telemetry.py", "event", "--type", "retry", "--cwd", repo, "--field",
                   "skill=simo-dev:mr-followup", "--field", f"iteration={iteration}")
    if event.returncode != 0:
        put("warning", f"flow_telemetry.py event failed (rc {event.returncode}, continuing)")
    else:
        put("retry", iteration)
    return 0


def merge_info(repo: str, branch: str, number: str) -> int:
    kind, slug, api_host = remote(repo)
    f = FORGES[kind]
    try:
        info = f.merge_info(lambda *argv: mc.forge(repo, *argv), slug, number, api_host)
    except ForgeError as e:
        raise Stop(f"{f.NOUN} {f.MARK}{number} not read: {e}")
    if info["source"] != branch:
        raise Stop(f"{f.NOUN} {f.MARK}{number}'s source branch is '{info['source']}', not '{branch}' — wrong number, or wrong worktree")
    if info["state"] == "open" and not info["sha"]:
        raise Stop(f"{f.NOUN} {f.MARK}{number} is open but the forge gave no head SHA to pin the merge to")
    for key in ("url", "state", "sha", "pipeline", "merge_sha"):
        if info[key]:
            put(key, info[key])
    for note in info["notes"]:
        put("note", note)
    if info["run"]:
        put("run", shlex.join(info["run"]))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("detect", "push", "pipeline", "comments", "merge-info"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True)
        if name != "push":
            p.add_argument("--number", type=int, required=name != "detect")
        else:
            p.add_argument("--forge", required=True, choices=[*FORGES])
            p.add_argument("--iteration", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        repo, branch = mc.resolve_repo(args.repo)
        if args.cmd == "detect":
            return detect(repo, branch, "" if args.number is None else str(args.number))
        if args.cmd == "push":
            return push(repo, branch, args.forge, args.iteration)
        number = str(args.number)
        if args.cmd == "merge-info":
            return merge_info(repo, branch, number)
        kind, slug, api_host = remote(repo)
        if args.cmd == "pipeline":
            script = FORGES[kind].pipeline_argv(repo, branch, number)
        else:
            script = FORGES[kind].comments_argv(slug, number, api_host)
        return mc.sib(*script, out=sys.stdout).returncode
    except Stop as stop:
        put(getattr(stop, "key", "STOP"), stop.reason)
        return stop.rc


if __name__ == "__main__":
    sys.exit(main())
