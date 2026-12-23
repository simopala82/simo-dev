---
name: autorun-task-intake
description: Use when the user steps away and wants simo-dev:task-intake driven to its merge gate unattended — "autorun", "run it while I'm away", "/loop simo-dev:autorun-task-intake". Answers task-intake's gates itself, keeps a wakeup armed for usage limits, never merges.
---

# Autorun task-intake

Drives `simo-dev:task-intake` with nobody at the keyboard, up to its phase 10 merge gate, which stays the user's. task-intake's phases, scripts and rules all hold; this file only answers what they would ask the user. `<WT>`, `<TASK>`: task-intake's.

Every Bash call below starts with the `R=` line of this block (shell variables die between calls):

```bash
R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
python3 "$R/lib/autorun_state.py" note --task "<TASK>" <<'NOTE'
- [fork] helper name left open by the plan → kept the existing one
NOTE
```

## Launch

`/loop simo-dev:autorun-task-intake [ticket key or task text]`: a self-paced loop, the only place `ScheduleWakeup` works. On the launch turn only, not launched by `/loop` (no loop started this turn with this skill as its prompt) → print `⚠ autorun without /loop: no wakeup after a usage limit. Relaunch as /loop simo-dev:autorun-task-intake.`, repeat it in the park recap, go on.

## Entry (every turn this skill starts)

1. A re-fire is a prompt naming this skill followed by `(… re-fire, not a user message)`: this skill's wakeup prompt, or a host watchdog's. It is a no-argument entry: never a user message, its trailing text never task arguments.
2. Stop-check, once `<WT>` is bound: `python3 "$R/lib/autorun_state.py" is-stopped --repo "<WT>"`.
   - rc 0 (tombstone): the user typed the launch in this turn's own message (a `/loop` or `/simo-dev:autorun-task-intake` command, no re-fire marker) → go on, step 4's `arm` lifts it; else print `autorun is off for this task.`, end the loop (`ScheduleWakeup` with `stop: true`) and the turn. A re-fire never counts as a launch, even though its text names this skill.
   - rc 1 → go on.
   - Any other rc (detached HEAD mid-rebase, unbound `R`) → park. Never read it as "not stopped".
   - Before phase 5 there is no tombstone: a stop request or a park earlier in this conversation counts as one.
3. With arguments → the Skill tool on `simo-dev:task-intake` with them. Without → the task-intake phase this session is in; none → task-intake's phase 1 resume check, its gate answered with the recommended option; nothing to resume → park.
4. `python3 "$R/lib/autorun_state.py" arm --repo "<WT>"`, only after phase 5: before it the checkout's branch is not the task's yet.

## Every turn

- A turn that does not park ends with `arm` (after phase 5) and a fresh `ScheduleWakeup` (prompt `simo-dev:autorun-task-intake (wakeup re-fire, not a user message)`, this prompt and not the `/loop` input verbatim, 1800-3600 s): the switch for a usage limit, which gives no warning mid-turn.
- After a compaction or a re-fire: `<WT>` and `<TASK>` from context, checked against `notes`; the phase from `${CLAUDE_PLUGIN_ROOT}/lib/resume_point.py`; the step from the plan file.
- Long waits (a step agent, the code-reviewer, a pipeline poll) end the turn; the task's notification resumes it. While either agent runs, change no file and commit nothing.

## Gates

Each answer: task-intake's gate event, with `skill=simo-dev:autorun-task-intake`, plus a note.

| Phase | Answer |
|---|---|
| 3 direction | the recommended approach; no grill-me; no ticket → never create a ticket, note it; existing ticket → phase 3 as written |
| 4 plan | small → skipped as written; else a plan file (`${CLAUDE_PLUGIN_ROOT}/skills/task-intake/lib/plan-file.md`), one critique round, fix the medium-or-worse findings the direction settles, the conservative side of the rest, noted, then approve |
| 5 worktree | `ASK:` / `STOP:` → park |
| 6 implement | a choice the plan leaves open → the most conservative, reversible option, noted `[fork]`; work outside direction and plan → skipped, noted `[deferred]`. Plan file → each `### Task N:` in a step agent: the Driver section of this skill's `step-agent.md`. No plan file → note each red test yourself, as `[gate] Task 1: red <command> → <failure>` |
| 7 review | as written |
| 8 MR | `ASK: scope_fetch_cmd` → answer `-` (skip), noted. The report's red tests: from the `[gate] Task N: red` notes, per task a failure over a `none` |
| 9 follow-up | a failure not ours, a comment that needs a decision, a third fix round → park |
| 10 merge | park |

Any other ask in task-intake or its `lib/*.md` (how to fetch a ticket, replacing a requirements block, a split question, a rejected finding to report) → the conservative, reversible answer, noted; none is (it creates or changes something other people see) → park. Any other `STOP:` → park.

Never merge, never force-push, never `start_session` (note `[spawn deferred] <title>`), never create a ticket, never invoke grill-me.

## A user message

While autorun drives (no park or stop since the last launch) a message that is not a re-fire: answer it and keep driving. Instructions about the task are the user's: follow them, note `[user] …`. That turn then ends as every turn does (`arm` and a wakeup), which also re-arms a host watchdog the message turned off.

After a park or a stop, a message is plain interactive task-intake: no `arm`, no wakeup, whatever it asks.

An explicit stop request ("stop", "autorun off", or the same in the user's language): `python3 "$R/lib/autorun_state.py" stop --repo "<WT>"` (before phase 5 there is nothing to write), `ScheduleWakeup` with `stop: true` (a wakeup an earlier turn queued would fire anyway), no `arm` in that turn, note `[stop] user took over`, then one line: `autorun off, you're driving. /loop simo-dev:autorun-task-intake to resume.` From there task-intake is interactive.

## Notes

One line per decision through `note` (block above): `[gate]`, `[fork]`, `[deferred]`, `[blocker]`, `[spawn deferred]`, `[user]`, `[stop]`. Read them with `python3 "$R/lib/autorun_state.py" notes --task "<TASK>"` (rc 3 = none yet). Never Read or Write the notes file itself.

## Park

1. `git -C "<WT>" status --porcelain --untracked-files=all` (before phase 5: the session's checkout, by its absolute path): each path → `[blocker] <path> not in the MR`; the command fails → `[blocker] dirty-tree check could not run`.
2. `python3 "$R/lib/autorun_state.py" stop --repo "<WT>"` (after phase 5), then `ScheduleWakeup` with `stop: true`: a wakeup an earlier turn queued would fire anyway.
3. Recap from `notes`, as chat text: "Done unattended, up to the merge gate." or "Parked unattended: <blocker>."; then numbered decisions, blockers, deferred spawns, deferred work, the red tests, the MR link and pipeline status, the `/loop` warning if any.
4. At phase 10 ask its "Merge <MR>?"; anywhere else ask the user to take over. The answer goes to interactive task-intake: phases 10-11 as written, or a decision number → revisit it, then park again from step 1.
