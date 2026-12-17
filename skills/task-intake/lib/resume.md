# Resume

Read at phase 1 when `$R/lib/resume_point.py` gives an entry other than `intake`: the checkout holds work already started (uncommitted changes, local commits, a plan, an MR). This file replaces phase 1's `start` call. Bash calls that use `$R` start with the `R=` line of phase 1. `<TOP>` = `git rev-parse --show-toplevel` of the session's checkout.

## Facts

```bash
R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
T="<TOP>"; B=$(git -C "$T" symbolic-ref --short --quiet HEAD); MR_RC=-1
G="$R/lib/check_mr_state.py"
case "$B" in
  ""|master|main|develop) ;;
  *) if [ ! -f "$G" ]; then MR_RC=2
     else MR_STATE=$(python3 "$G" "$B" --cwd "$T" 2>/dev/null); MR_STATE_RC=$?
       if [ -z "$MR_STATE" ]; then MR_RC=2; else MR_RC=$MR_STATE_RC; fi
     fi ;;
esac
python3 "$R/lib/resume_point.py" --repo "$T" --mr-rc "$MR_RC" --no-fetch
echo "KEY=$([ -n "$B" ] && python3 "$R/lib/derive_ticket_key.py" "$B" --cwd "$T")"
[ -n "$B" ] && python3 "$R/lib/flow_telemetry.py" find --branch "$B" --repo "$(basename "$(dirname "$(git -C "$T" rev-parse --path-format=absolute --git-common-dir)")")"
```

- `resume_point.py` rc 2 or no JSON → `Resume check: skipped — <its stderr>`, then phase 1's `start` as for new work. `entry` now `intake` (the MR check found it merged or closed with nothing left on it) → phase 1's `start` as for new work, no gate.
- `task:` lines (`find`): open task-intake tasks bound to this branch. The task to join is the last plan's `**Task:**` when listed (on a detached HEAD `find` does not run: a new task, since nothing shows the plan's task still open), else the only line; several → ask which. None → a new task (work done outside task-intake).

## Gate (GATE)

Print:

- `Resume point: phase <N> — <reason>`, `<N>` from `entry`: `implement` → 6 (at `next_step`; null → the plan's first step not yet done), `review` → 7, `follow-up` → 9. `stop` → its reason, no phase.
- One facts line: branch (`detached` when empty), base, `<dirty>` uncommitted paths, `<ahead>` commits ahead of `origin/<base>`, the plans (the last one is the plan, with its `unticked` count), the MR state, then each warning as `⚠ <warning>`.
- `ahead` > 0: `git -C "<TOP>" log --oneline -10 "origin/<base>..HEAD"`. Choosing to resume confirms these commits as the task's work.
- `Task: <id> (joined)` or `Task: new`, and the ticket key or `no ticket`.

Then a lettered list of the options that apply: `resume at phase <N>`; `continue implementing` (phase 6, only when `<N>` is 7); `new task` (phase 1's `start`, then phase 2 on with the arguments; the work here stays as it is). On `stop`: `new task` and `stop here` only, recommending `new task` when the arguments name one, else `stop here`. Otherwise recommend resuming when the arguments are empty or name the branch's ticket key, else `new task`. End the turn.

## Resume steps

1. **Task.** `python3 "$R/lib/flow_telemetry.py" start --session "$CLAUDE_CODE_SESSION_ID" --variant lite --task-id "<id>"`; no task to join, or the `new task` option → no `--task-id`. Keep `task:` as `<TASK>`. In a session that held no task, `start` also dates this session's earlier work into the task (`late_start`). Record `gate=resume answer=<6|7|9|new>` (phase 1's gate event). `new task` → phase 2 on, the rest of this file does not apply. `stop here` → nothing to record.
2. **Ticket.** The key: `KEY=`, else the plan's `**Ticket:**`. With one, phase 2's fetch for its title, then phase 3's assign and transition (same skip, same warnings). Never again `Requirements`, `Direction` or `Plan`. No key on a new task → ask whether to create one, as phase 3 does. Then phase 3's session title.
3. **Branch.** `<WT>` = `<TOP>`, `<branch>` = the current branch: no new worktree, no rename. A `claude/*` branch or a detached HEAD → phase 5, the branch named from the diff and the commit subjects; its `ASK: foreign-commits` is answered by the gate (`--foreign-ok`). A new task records phase 5's `task_bound` event; a joined one already has it.
4. **Re-enter.** Phases 3 and 4 are skipped: the plan, the commits and the ticket stand for the direction. Only the phase re-entered gets its phase entry (SKILL.md, "Scripts"), none for resume steps 2-3 (their phase 2, 3 and 5 calls included). Then:
   - phase 6: with a plan file, its Execute section (`lib/plan-file.md`) from `next_step`; with none, from the commits and the ticket, asking when the goal is unclear; the approved mockup (`lib/mockup.md`, "Gate and after", grill-me's included) → build what it shows;
   - phase 7 or 9: as written.
   - MR already open (`mr: open`): phase 8 is only `python3 "$R/lib/mr_followup.py" push --repo "<WT>" --forge <forge> --iteration 1` (`<forge>` from phase 9's `detect`), never `mr_create.py`.
