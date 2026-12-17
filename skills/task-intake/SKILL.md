---
name: task-intake
description: Use for every development task on a repo (feature, bugfix, refactor, ticket, any change that ends in a commit), before the first edit. Runs it to a merged MR. Not for questions, reads, analysis, subagents, the standalone utility spawn-task or edits outside a repo.
---

# Task intake

Phases run in order. **GATE** = stop, ask, wait for the user's answer. Arguments: a ticket key (`^[A-Z][A-Z0-9]+-[0-9]+$`) or a free-text task.

## Rules that always hold

- The user's CLAUDE.md wins over this file. Follow its "Worktrees" and "Worktree cwd gotcha" sections when present: one worktree per task, literal absolute paths (`git -C "<WT>"`), never `cd` to set context.
- No AI-attribution trailer (`Co-Authored-By` or similar) in any commit, MR or ticket text.
- Commits follow the repo's convention (CLAUDE.md, CONTRIBUTING, recent `git log`), else `<type>(<KEY>): <subject>` (no ticket, no scope). Commits, MR and ticket text in English.
- Merge only after the user's explicit yes for this MR in this session (phase 10). Never force-push a protected branch.
- Driven by `simo-dev:autorun-task-intake`: its SKILL.md answers the GATEs and parks before phase 10.
- Before creating, assigning, transitioning or editing a ticket, read and follow the ticket rules CLAUDE.md points to.
- The MR names the ticket key in its branch, title and body.

## Scripts

`$R` is the plugin root: every Bash call that uses it starts with the `R=` line of phase 1's block. `STOP:` → report it and ask. `ASK:` → ask, then re-run with the flag it names. An unexpected rc → read the script's docstring. A `flow_telemetry.py` failure is one line in chat, never a stop.

Ticket comment `<name>`: with a ticket key and not under phase 3's no-tracker skip, body in a temp file (first line `<name>`, plain English, `*` bullets), `python3 "$R/lib/post_tracker_comment.py" --cwd "<WT>" "<KEY>" "<file>"` (`<TOP>` before phase 5), announce `<name>: <its last stdout line>`.

Phase entry, first entering 2-3 `direction`, 4 `plan` unless small, 5-6 `implement`, 7 `review`, 8 `mr`, 9 `followup`, 10-11 `merge`: `python3 "$R/lib/flow_telemetry.py" event --type step_start --task "<TASK>" --field skill=simo-dev:task-intake/<name>` (a dashboard step), then `mcp__ccd_session__mark_chapter` titled `<Name>` capitalized (no schema after one `ToolSearch` → skip for the task).

## 1. Start

```bash
R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
python3 "$R/lib/resume_point.py" --repo "$(git rev-parse --show-toplevel)"
```

`entry` other than `intake` → read `lib/resume.md`, which replaces this call. Otherwise (rc 2: first say `Resume check: skipped`) run `python3 "$R/lib/flow_telemetry.py" start --session "$CLAUDE_CODE_SESSION_ID" --variant lite`.

Keep the `task:` value as `<TASK>` and the session checkout's `git rev-parse --show-toplevel` as `<TOP>` (tracker calls run in it until `<WT>` exists).

Gate events below use `python3 "$R/lib/flow_telemetry.py" event --type gate --task "<TASK>" --field skill=simo-dev:task-intake --field gate=<name> --field answer=<answer>`.

## 2. Context

- Ticket: `python3 "$R/lib/tracker_config.py" run <PREFIX> scope_fetch_cmd <KEY> 10` prints it with its last 10 comments. No output → `python3 "$R/lib/tracker_config.py" get <PREFIX> fetch_skill` and invoke that skill; neither configured → ask how to fetch it.
- Free text: the prompt is the task.
- Read the repo's `CONTEXT.md` when present and the code the change touches.

## 3. Direction (GATE)

Present, short: what you understood; approach and alternatives, with a recommendation; files; risks; tests; acceptance criteria (3-6 `- ` bullets, each true/false on the finished work); whether it is small (phase 4); a UI change: its mockup (`lib/mockup.md`).

Ticket in the same message:
- Existing ticket: say that on "go" you assign it to the user, move it to In Progress and write to it (below), as the ticket rules allow.
- No ticket: ask whether to create one (not under the no-tracker skip below). Creating: `python3 "$R/lib/tracker_config.py" get <PREFIX> create_skill`, then that skill; description: Why, What, Acceptance (the acceptance criteria), Out of scope, Links.

2-4 open decisions → also offer `simo-dev:grill-me` decisions mode; open scope / architecture → design mode. The user picks. Its outcome is the direction, and the go once the ticket question is answered.

Split signal (several repos or teams, a ticket with sub-tasks, part of the work blocked) → read `lib/split.md` before presenting, or when one shows up later.

Changes asked → revise and ask again. Record `gate=direction answer=<go|revised-go|grill-me>`.

On go, take the ticket in charge: `python3 "$R/lib/tracker_config.py" run --cwd "<TOP>" "<PREFIX>" assign_cmd "<KEY>"`, then `python3 "$R/lib/tracker_config.py" run --cwd "<TOP>" "<PREFIX>" transition_cmd "<KEY>" "In Progress" --sync-parent`, each followed by `|| echo "WARNING: <what> failed rc=$?"` (rc 0 also means "not configured"; transition rc 8 = the ticket is Blocked: tell the user). Skip both with `.claude/no-tracker` or `DEV_FLOW_NO_TRACKER=1`.

Then, same skip, with a ticket key: a pre-existing ticket gets the acceptance criteria in a temp file, `python3 "$R/lib/post_requirements_review.py" "<KEY>" "<file>"`, announce `Requirements: <its last stdout line>`; `skipped: prior requirements block present` → ask whether to replace (yes → re-run with `--replace`). Its result not a final `posted:` → bullets into the next comment. Then ticket comment `Direction`: chosen approach, alternatives dropped and why, decisions.

Then `mcp__ccd_session_mgmt__set_session_title` (`session_id: "self"`), title `<KEY> <ticket title>` (title unknown → `<KEY>`) or, with no ticket, a short task title; under 60 chars, cut at a word. Not loaded → `ToolSearch` it once; no schema → skip silently. Error or decline → one line, no retry.

## 4. Plan (GATE unless small)

Small = you can state the whole change in the direction message: one concern, a few files, no new interface, no data or schema change, obvious tests. Small → no plan; say `plan skipped: <why>` in one line and record `gate=plan answer=skipped`.

Otherwise write the plan in chat (on a file if the user asks, past about 8 steps, or for work spanning sessions: read `lib/plan-file.md` first): ordered steps, each with its files and the test that proves it, plus what is out of scope; revise until approved. Record `gate=plan answer=<approved|revised>`. Then ticket comment `Plan`: the approved steps and what is out of scope.

## 5. Worktree and branch

Branch: `<type>/<KEY>-<slug>` (`<type>/<slug>` with no ticket). Base: the repo default branch (`git -C "<TOP>" symbolic-ref --short refs/remotes/origin/HEAD`, minus `origin/`); `<TOP>` from phase 1. `grill-me` wrote files → `lib/carry.md` part 1 now. Run `python3 "$R/lib/worktree_resolve.py" resolve --dir "<TOP>" --branch "<branch>" --base "<base>"`:

- rc 3 `NEED: shared-check` (a desktop-app tree): call `mcp__ccd_session_mgmt__get_session` (`"self"`) and `mcp__ccd_session_mgmt__list_sessions` (`linked: true`, `limit: 200`), then re-run with `--self-worktree "<worktreePath or empty>"` and one `--linked-cwd "<cwd>"` per listed session; either tool missing → `--no-session-tools`.
- Run every `run:` line in order; a non-zero stops. `wt:` is `<WT>`.
- `next: adopt`: `python3 "$R/lib/worktree_resolve.py" adopt --wt "<WT>" --branch "<branch>" --base "<base>"`, run its `run:` line, then `python3 "$R/lib/park_and_rebase.py" park --repo "<WT>" --base <base>` and `python3 "$R/lib/park_and_rebase.py" restore --repo "<WT>"` (park rc 3 = rebase conflict: resolve, `git -C "<WT>" -c core.hooksPath=/dev/null rebase --continue`, then restore; rc 4 = nothing parked, skip restore; rc 2 = refused, stop).
- `next: close` → go on. Any other `next:`, any `STOP:` or `ASK:` → report it and ask.

Then: `git -C "<WT>" rev-parse --show-toplevel` must print `<WT>`; part 1 carried something → part 2. Record the binding: `python3 "$R/lib/flow_telemetry.py" event --type task_bound --task "<TASK>" --field ticket="<KEY-or-empty>" --field branch="<branch>" --field repo="$(basename "$(dirname "$(git -C "<WT>" rev-parse --path-format=absolute --git-common-dir)")")"`.

## 6. Implement and test

Follow the approved direction, plan and mockup (`lib/mockup.md`); anything outside them → ask first. Testable behavior: failing test first, then the code. Not small: then `simplify` only on files changed from `origin/<base>` or untracked; no such skill → `simplify: skipped`. Run tests with absolute paths into `<WT>`; claim green only from a run after the last edit.

## 7. Review (at most 3 rounds)

Commit first, then dispatch the `simo-dev:code-reviewer` agent and change no file, commit nothing, until its result arrives. Prompt: first line `REPO: <WT>`, then the base, the task in 2-3 lines, and "review `git -C "<WT>" diff origin/<base>...HEAD`; emit severity-tagged findings".

Verify each finding first (the plugin root's `agents/code-reviewer.md`, "For the caller"). Fix every medium-or-worse finding, or reject one with a reason you tell the user; commit the fixes. Round 2 only when round 1 changed code; round 3 only when you fixed a medium-or-worse round-2 finding. Record `gate=review answer=<rounds>-<clean|open>`.

## 8. Push and MR

`git -C "<WT>" push -u origin "<branch>"`, then `python3 "$R/lib/mr_create.py" prepare --repo "<WT>"`.

`ASK: scope_fetch_cmd` (rc 3) → ask which command prints a ticket as text for that prefix ("skip" → `-`), `python3 "$R/lib/tracker_config.py" set <P> scope_fetch_cmd "<answer>"`, re-run. A `request:` line → dispatch the Agent tool with `subagent_type` = `agent_type:`, `model` = `model:`, prompt: "Read `<request path>` with the Read tool, the whole file. Its `prompt` field is your task: follow it exactly. Its `schema` field is the JSON schema of your answer: reply with that JSON object only." Never Read that file yourself. Write the returned object to `<mrtmp>/mr_pres.json`; no `request:`, or no JSON back → write nothing. Then `python3 "$R/lib/mr_create.py" body --repo "<WT>"` and `python3 "$R/lib/mr_create.py" create --repo "<WT>"`: it assigns the user, records `mr_created` and moves the ticket to code review. rc 4 → the MR may exist anyway: never retry the create, check with phase 9's `detect`.

Report: MR link, tests, review rounds, open findings.

## 9. Follow-up

`python3 "$R/lib/mr_followup.py" detect --repo "<WT>"` gives `forge:`, `slug:`, `api_host:`, `iid:` or `pr:`, `url:`. Then, in the background:

- Pipeline: `python3 "$R/lib/pipeline_poll_gitlab.py" "<WT>" "<branch>"` or `python3 "$R/lib/pipeline_poll_github.py" "<pr>" "<WT>"`. rc 0 = final status (read it); 3 = no pipeline; 4/5 = never green.
- Comments: `python3 "$R/lib/fetch_discussions.py" "<slug>" "<iid>" "<api_host>"` or `python3 "$R/lib/fetch_pr_threads.py" "<slug>" "<pr>"`. `UNAVAILABLE` or any non-zero rc = not fetched, never "no comments".

A failure the change caused, or a comment that asks for a fix in scope → fix, test, commit, push with `python3 "$R/lib/mr_followup.py" push --repo "<WT>" --forge <forge> --iteration <fix round>`, then poll again. A failure not ours, a comment needing a decision, or a third round → ask. Done when the pipeline is green (or absent) and no comment is open.

## 10. Merge (GATE)

Read the head SHA and pipeline status, then ask "Merge <MR link>?" with both (pipeline running: merging skips its result). Anything but an explicit yes → stop, the task stays open. Record `gate=merge answer=<yes|no>`. Never an auto-merge.

- GitLab, never `glab mr merge`: `glab api --hostname <api_host> "projects/<slug, URL-encoded>/merge_requests/<iid>"` gives `sha`, `head_pipeline`, `squash`, `force_remove_source_branch`. Merge: `-X PUT` on that path + `/merge` with `-f sha=<sha>`, plus `-F squash=true` / `-F should_remove_source_branch=true` when those fields are true.
- GitHub: `gh pr view "<url>" --json headRefOid,statusCheckRollup` for `<sha>`; `gh pr merge "<url>" --match-head-commit <sha>` plus a method the repo allows (`--squash` when allowed).

Merged only when a fresh read of the MR shows it (`state` `merged` / `MERGED`). Still open → re-read once after a few seconds; still open → phase 11 waits for the user's go once merged. Else → report it verbatim, stop. Note the merge commit SHA.

## 11. Tracking and close

Only after phase 10 read merged. Ticket (none or no-tracker → skip): first ticket comment `What to test` when a tester can see the change (not docs, tests, refactors): `* MR: <url>`, `* Change: <one line>`, then steps needing no session context: what to run, expected vs before. Then `<TARGET>` = the output of `python3 "$R/lib/tracker_config.py" get "<PREFIX>" post_merge_state`, else `Ready for Testing`; `python3 "$R/lib/tracker_config.py" run --cwd "<WT>" "<PREFIX>" transition_cmd "<KEY>" "<TARGET>" --leaf-only --sync-parent --clear-blocked || echo "WARNING: transition failed"`. Worktree: a `<repo>/.worktrees/<name>` tree → `git -C "<repo>" worktree remove "<WT>"` then `git -C "<repo>" branch -D "<branch>"`; a desktop-app tree → leave it, tell the user archiving the session removes it; never touch the main checkout's branch.

Then close the task. A task the user drops at any phase: only these three calls, `result=abandoned`. `python3 "$R/lib/flow_telemetry.py" event --type outcome --task "<TASK>" --field result=<merged|abandoned> --field mr='<mr-url>' --field task='<type + rough size>' --field friction='<concrete issues, or none>' --field notes='<1-2 line takeaway>'`, then `python3 "$R/lib/flow_telemetry.py" render`, then `python3 "$R/lib/flow_telemetry.py" close --session "$CLAUDE_CODE_SESSION_ID" --task "<TASK>"`.

Final report: MR link, merge SHA, ticket state, the `attribution:` cost line, anything left open.

Last, the release hook: `python3 "$R/lib/repo_config.py" get --repo "<repo>" release_skill` (`<repo>`: the main checkout). Empty, rc 0 → say nothing. A value → the Skill tool with that skill, `args` exactly `post-merge`; it owns its gates and output. Non-zero rc or a failed Skill call → one line.
