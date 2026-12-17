---
name: spawn-task
description: Use when the user wants to spin off a follow-up into its own session via `mcp__ccd_session__start_session`, or you find an out-of-scope follow-up mid-task. Triggers include "spawn task", "spawn this", "spin this off", "background task this". Writes the brief (task, files/area, done criterion) and the minimal start_session fields, then starts it (a proactive follow-up lands as a proposal card).
---

# Spawn Task

Turns "spawn a task for X" into a started session (or a proposal card) without asking the user to dictate fields. Infer everything from context; ask back only when truly ambiguous.

Not for an In-scope improvement (`${CLAUDE_PLUGIN_ROOT}/docs/canonical-flow.md` "In-scope improvements") or a fix that takes seconds here: do those in this session.

## The brief (`prompt`)

The new session has no memory of this conversation. Write it so the session owns an outcome, not a list of edits:

- **Task**: what to achieve and why, the decisions already taken, the constraints. No "as discussed" or "the bug we found".
- **Files / area**: paths, identifiers, repro steps, what was already ruled out.
- **Done**: how the session knows it has finished (tests green, MR ready, a file written).

A development task on a repo: the prompt tells the session to invoke `simo-dev:task-intake` with the Skill tool, the task as its argument (a slash line in a prompt never runs); the decisions above feed its direction gate. A cross-repo part of a split umbrella ticket (`${CLAUDE_PLUGIN_ROOT}/skills/task-intake/lib/split.md`): the prompt says to open a sub-task under the umbrella key, not a standalone ticket.

## Fields

- `initiation`: `user_asked` when the user asked in words ("spawn this" included: it starts now); `own_initiative` for a follow-up you propose (a card; nothing runs until the user starts it).
- `context`: `fresh`.
- `title`: imperative, under 60 chars, starts with a verb (`Fix`, `Add`, `Document`, `Investigate`).
- `prompt`: the brief above.
- `background`: required with `fresh`, ≥80 chars: the overall goal and the constraints so far, for a reader who has not seen this conversation. No paths, no code.
- `cwd`: omit for the current project. Another repo → that repo's root, never a subdirectory (unsure → ask), and only with `user_asked`.

## Call

1. Not callable yet (listed only as deferred, or not listed) → `ToolSearch` `select:mcp__ccd_session__start_session` once. No schema, or no `ToolSearch` → tell the user this session cannot start sessions (start it by hand, or from a session where the tool is available), and stop.
2. Call it directly: no confirmation round, never ask the user to draft the prompt (for `own_initiative` the card is the confirmation). Only exception: a follow-up you propose for another repo. `own_initiative` cannot set `cwd`, so it would start in this project: say it in one line, and on the user's yes start it `user_asked` with `cwd`.
3. One-line ack with the title, then continue the original task.
