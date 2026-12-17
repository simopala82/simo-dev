# Plan on a file

Read at phase 4 when the plan goes to a file. When the user asks for one later (e.g. before a pause), write it from the approved plan with the steps already done ticked and commit it as below (after phase 8, push it too), with no new gate event or `Plan` comment. Bash calls that use `$R` start with the `R=` line of phase 1.

## Where

- Run phase 5 now (it needs nothing from the plan) and skip it after the plan gate. Task dropped at the gate → delete the plan file, then remove the worktree and branch as phase 11 does. Write `<WT>/docs/plans/YYYY-MM-DD-<key-lowercase>-<slug>.md` (no ticket: drop the key segment). Create `docs/plans/` if missing.
- `git -C "<WT>" check-ignore -q "docs/plans/<file>"` rc 0, or the user asks not to commit it → it stays uncommitted: it lives only in the worktree, resume tools do not find it, and it never carries `**MR draft:**`. Say so at the gate. In the second case add its path on its own line to the file `git -C "<WT>" rev-parse --path-format=absolute --git-path info/exclude` prints.

## Shape

Example values:

```markdown
# CSV export plan

> Plan of a `simo-dev:task-intake` task. Tick a step (`- [x]`) once its check passes. After a compaction, re-read that skill's `lib/plan-file.md` and resume at the first unticked step.

**Goal:** Let users export the report table as CSV.
**Ticket:** none
**Task:** 20260101T0900-1a2b3c4d
**Branch:** feat/csv-export
**Base:** main

### Task 1: CSV writer

**Files:**
- Create: `src/report/csv_export.py`
- Test: `tests/report/test_csv_export.py`

- [x] Failing test for quoting and empty rows: `pytest tests/report/test_csv_export.py` fails
- [ ] Writer: the same test passes

### Task 2: Export button

**Files:**
- Modify: `src/report/page.py`
- Test: `tests/report/test_page.py`

- [ ] Failing test: the page offers a CSV link
- [ ] Button wired to the writer: `pytest tests/report` passes

## Out of scope

- Excel export.
```

- `**Task:**` is phase 1's `<TASK>`, kept for a later resume; it also marks the plan as task-intake's, the only kind whose ticks a resume reads. `### Task N:` headings; `**Files:**` bullets (`- Create:` / `- Modify:` / `- Test:`) with literal repo-relative paths, never `<P>/…`; one `- [ ]` per action, with the check that proves it. `$R/lib/plan_summary.py` parses this shape, `$R/lib/check_base_freshness.py --plan-files` takes its Files bullets, `$R/lib/resume_point.py` finds a plan the branch adds under `docs/plans/` and proposes its first unticked step.
- A prose edit names the spot (a heading, an option, a command) and what must change, never the final wording.
- `**MR draft:** yes` (the bare word, in the header block next to `**Base:**`) only in a committed plan whose MR must open as Draft: `$R/lib/mr_create.py prepare` reads it there.

## Gate

- Show the clickable path, the output of `python3 "$R/lib/plan_summary.py" "<plan>"` and the out of scope. Changes asked → edit the file, show it again.
- Critique only when the user asks, one round (another only on request), the user's pick: the Agent tool (change no file until its result arrives), `subagent_type: simo-dev:code-reviewer`, prompt: first line `REPO: <WT>`, the plan's absolute path, the direction in 3-5 lines, "review this plan, not a diff: read it and the code it names; flag gaps, missing edge cases, wrong file scoping, prose edits that paste the final wording instead of naming the spot; emit severity-tagged findings". Fix a medium-or-worse finding the direction already settles; show at the gate one that is a choice of direction or scope, and the lows. Or `simo-dev:grill-me` on the plan.
- Record the plan gate event with `--field plan=file` added. On approval, unless it stays uncommitted, commit the plan alone (`docs` type). No push: phase 8 pushes.
- Ticket comment `Plan`, in place of phase 4's: the Goal and the task titles as `*` bullets, the out of scope and, for a committed plan, `* Plan file: docs/plans/<file>`.

## Execute (phase 6)

- The file is the source of truth: re-read it before each task, and first thing after a compaction. Work resumes at the first unticked step; check the ticked ones against `git -C "<WT>" diff origin/<base>...HEAD --stat` and `git -C "<WT>" status --short` first.
- A step's check passes → tick it. A step changed or dropped, after the user's ok → edit it in the file, ending it with ` — changed: <why>` or ` — dropped: <why>`.
- The ticks reach git with phase 7's commit.

## End

Before phase 7's commit every step is ticked or marked dropped. The file stays in the MR as the record of the work: never delete it.
