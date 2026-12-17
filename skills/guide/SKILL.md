---
name: guide
description: Routes to the simo-dev flow and its reference docs — the task skill, gates, ticket marker, worktrees, tracker and repo config. On-demand reference, not always-on.
---

# simo-dev flow conventions

Full details: `${CLAUDE_PLUGIN_ROOT}/docs/canonical-flow.md` (read on demand).

## The flow

`simo-dev:task-intake` (invoked on any dev task on a repo, or `/simo-dev:task-intake`) runs a whole task: direction (gate), plan (gate unless small), worktree, implementation, review by `simo-dev:code-reviewer`, MR, follow-up, merge (gate), tracking. Interview step: `simo-dev:grill-me`. Unattended, up to the merge gate: `/loop simo-dev:autorun-task-intake`. The longer chain of earlier versions (a different `task-intake` … `mr-followup`, `afk`) was removed in 0.1.318.

## Domain glossary

At task start, read `CONTEXT.md` if present (use its terms). Update when a term crystallizes — active capture in `simo-dev:grill-me`. Glossary only, no implementation detail.

## Worktrees

Worktree policy, path convention and the never-a-second-worktree invariant: CLAUDE.md "Worktrees" (always-on; this file is not). The decision table lives in `${CLAUDE_PLUGIN_ROOT}/lib/worktree_resolve.py`, run by task-intake phase 5. Mechanism behind the `git -C` discipline: CLAUDE.md "Worktree cwd gotcha".

## Ticket marker

Personal repos with no linked tracker project drop a `.claude/no-tracker` marker (or `DEV_FLOW_NO_TRACKER=1`) to skip every tracker call. An explicit ticket key always wins.

## Gates that always require explicit permission

**Merge** (the publication gate) and **force-push** — CLAUDE.md owns both; they hold on any repo, in the flow or out of it.

## Post-merge

task-intake phase 11 moves the ticket, removes a `.worktrees/` tree, closes the task in the telemetry and regenerates the journal, then invokes the repo's configured `release_skill` with args `post-merge` (unset = silent no-op; `${CLAUDE_PLUGIN_ROOT}/docs/canonical-flow.md` "Configuring per-repo settings").
