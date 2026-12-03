## 2.0.0 (2026-12-03)

### Breaking Changes
- The full flow is removed. `task-intake` is now the former `task-intake-lite`: direction, plan, implementation, review by `code-reviewer`, MR, follow-up and merge gate in one skill.
- Removed skills: `afk` (replaced by `autorun-task-intake`), `code-review-protocol`, `commit`, `model-strategy`, `mr-followup`, `mr-review`, `onboard-repo`, `plan-execute`, `plan-write`, `review-loop`, `tdd`, `verify-done`.
- Removed agents: `plan-executor`, `plan-reviewer`, `plan-writer`.
- Removed hooks: `base_freshness_warn`, `flow_session_start`, `mr_followup_remind`, `review_loop_warn`, `review_record`.

### Features
- feat(simo-dev): add autorun-task-intake, unattended task-intake up to the merge gate
- feat(simo-dev): flow dashboard with sticky header and side panel
- feat(simo-dev): one period select for every dashboard view
- feat(simo-dev): simplify the flow dashboard UI
- feat(simo-dev): let task-intake-lite resume a task already started
- feat(simo-dev): show archived sessions' tasks as archived in the dashboard
- feat(simo-dev): let task-intake-lite write large plans to a file
- feat(simo-dev): let task-intake-lite split a ticket into tracker sub-tasks
- feat(simo-dev): write to the ticket at task-intake-lite gates
- feat(simo-dev): rename desktop session in task-intake-lite
- feat(simo-dev): add the post-merge release hook to task-intake-lite
- feat(simo-dev): allow a third lite review round after a round-2 medium fix
- feat(simo-dev): date a late lite start at the session's first record; spawn-task starts lite tasks by Read
- feat(simo-dev): let task-intake-lite offer grill-me at the direction gate
- feat(simo-dev): dashboard shows task-intake-lite tasks as intake path lite
- feat(simo-dev): add task-intake-lite skill and lite telemetry variant

### Bug Fixes
- fix(simo-dev): absorb autorun launch lines into the task their session opens
- fix(simo-dev): close a task that a new start supersedes
- fix(simo-dev): skip lite's post-merge transition under no-tracker
- fix(simo-dev): make task-intake-lite follow the repo's commit convention

### Other Changes
- docs(simo-dev): wait for the code-reviewer's result, no edits or commits meanwhile
- refactor(simo-dev): slim spawn-task to the session brief
- refactor(simo-dev): drop the skills and agent the lite flow no longer uses
- refactor(simo-dev): prune what only the retired full flow used
- refactor(simo-dev): rename task-intake-lite to task-intake
- refactor(simo-dev): remove the full flow, task-intake-lite is the only one
- refactor(simo-dev): move the forge poll and comment scripts to lib/
- test(simo-dev): cap the task-intake-lite body at 12,000 characters
- refactor(task-intake): split body so a resume skips steps 2.5-8
