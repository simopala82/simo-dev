# Step agents

`simo-dev:autorun-task-intake` phase 6 with a plan file: each `### Task N:` runs in a fresh subagent. The driver follows "Driver"; the subagent follows "Agent".

## Driver

A step is dropped when it contains ` — dropped:` (`$R/skills/task-intake/lib/plan-file.md`, `R` from the `R=` line of this skill's SKILL.md); dropped steps count as done.

- Notes, so a compaction or a re-fire loses nothing: `[gate] Task N: dispatch` before each dispatch, `[gate] Task N: result <done|failed|blocked|cut-off>` once the checks below ran (any check failing → `failed`), `blocked` at once.
- A dispatch note with no later result note and no completion notification = still running → dispatch nothing, end the turn. The first time, note `[gate] Task N: still running`; that note already there after the last dispatch note → park with `[blocker] step agent for Task N may still be writing in <WT>`. While it runs, change no file and commit nothing.
- Dispatch for the first task with a step neither ticked nor dropped: the Agent tool, `subagent_type: general-purpose`, no `model` (the session's, unless a default subagent model is configured). Prompt: "Read `<this file's absolute path>` and follow its Agent section", then the plan's absolute path, `N`, `<WT>`, the approved mockup's absolute path when there is one (`$R/skills/task-intake/lib/mockup.md`, "Gate and after": task-intake's or grill-me's), and on a retry the tail of the failed check (after a compaction, re-run the check for it).
- When it returns:
  - Note each `Red:` line first, for task-intake's phase 8 report: `[gate] Task N: red <its text>`; no such line → `red none: not reported`. Across retries, a failure wins over a `none`.
  - `Task N: blocked` or a `[blocker]` → note each `[fork]` / `[deferred]` / `[blocker]` it reported, then `result blocked`, and park, before the checks below.
  - `git -C "<WT>" status --porcelain --untracked-files=all`: every path must be the plan file, a file grill-me wrote before Task 1 (spec, mockup, `CONTEXT.md`, ADRs: carried per `$R/skills/task-intake/lib/carry.md`, or written in place when `<WT>` is that checkout), a `**Files:**` path of tasks 1..N, or one an agent of tasks 1..N reported under `Files:` (note `[fork] extra file <path>`). Any other → park.
  - Every step of Task N ticked or dropped; not → a failure.
  - Re-run the check of Task N's last step that is not dropped yourself, output tail only on failure. No runnable command there → the tests of its `- Test:` files; none → note `[gate] Task N: no runnable check` and go on.
  - Note each `[fork]` / `[deferred]` it reported.
- A failure → one fresh agent for the same task, given the tail; a second `result failed` note for Task N → park. An agent cut off by a usage limit is `result cut-off`, not a failure: dispatch it again.

## Agent

Your prompt gives the plan's absolute path, `N`, `<WT>` (the worktree), the approved UI mockup's absolute path when there is one, and on a retry the tail of the check that failed.

- Do only Task N: its `- [ ]` steps that do not contain ` — dropped:`, and its `**Files:**`. A file outside that list that a step needs → change it and name it under `Files:`.
- A mockup path given: a UI the task builds or changes → build what it shows. A step whose UI has to differ from the mockup → stop, reported `[blocker]`.
- Work in `<WT>` with literal absolute paths: `git -C "<WT>"`, absolute paths for files and tests. Never `cd`.
- An earlier run may have left part of this task in the tree. The ticked steps say what is done; `git -C "<WT>" status --porcelain --untracked-files=all -- <Task N's files>` shows which of its files hold changes (the tree also holds earlier tasks' uncommitted work). Continue from there.
- Testable behavior: failing test first, see it fail, then the code. Tick a step (`- [x]`) once its check passes in a run after your last edit. Edit nothing else in the plan.
- Never commit, never push, never stash, reset, discard changes (`checkout --`, `restore`, `clean`) or switch the branch.
- A choice the plan leaves open → the most conservative, reversible option, reported `[fork]`. Work the task needs that the plan does not hold → not done, reported `[deferred]`. A step that cannot pass without a decision → stop, reported `[blocker]`.
- Nobody is at the keyboard: never ask, never dispatch other agents.
- Throwaway files only under a fresh `mktemp -d /tmp/claude_step-agent.XXXXXX` of your own, never in the repo. Never write into the Scratchpad directory your environment lists: it belongs to the caller's session.

### Final message

Only this, as plain text:

```
Task N: done | blocked
Files: <each path you changed or created>
Red: <command> → <failure>   (the test seen failing before the code, one line each, or `none: <why>`; test and code already there → `none: written by an earlier run`)
Checks: <command> → rc <n>   (one line each, last run only)
[fork] <choice> → <what you picked>
[deferred] <what> — <why>
[blocker] <what>
```
