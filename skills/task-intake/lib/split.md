# Split into tracker sub-tasks

Read on a split signal: at phase 3, or when one shows up later, before phase 8 creates the MR. Once the MR exists, no split: report the parts as later tasks. Every Bash call starts with the `R=` line of phase 1.

## Propose

- Signals: the work spans more than one repo or team; part of it is blocked (an external dependency, another deploy) while the rest is not; the ticket lists rollout steps for different systems.
- The ticket already has sub-tasks → no split: ask which one to work on, then continue on its key (below).
- No ticket key → ask to create the umbrella ticket first (phase 3's "No ticket"). Under phase 3's no-tracker skip → no split: give the parts as a list only.
- One line per part, `[<repo>] <what>`, each blocked part with what blocks it, then ask. Branch already created → one part covers the work done so far, and it is the one continued here. More than about 5 parts → ask whether to make the umbrella an Epic (the user changes its type by hand) with one story per part; Create then makes stories under it.

## Create

- `python3 "$R/lib/tracker_config.py" get <PREFIX> supports_subtasks` and `python3 "$R/lib/tracker_config.py" get <PREFIX> create_skill`. `true` and set → create each part with that skill, the umbrella key as parent, description Why, What, Acceptance, Out of scope, Links. Otherwise → create nothing: the user creates and links them by hand (or configures both fields); the task goes on as one ticket only if the user says so.
- Leave each new ticket in the state the skill gives it.
- Each blocked part: `python3 "$R/lib/tracker_config.py" get <PREFIX> link_cmd`; set → `python3 "$R/lib/tracker_config.py" run <PREFIX> link_cmd <blocked-key> <blocker-key> || echo "WARNING: link failed rc=$?"`. Not set → the dependency stays in the proposal text.

## Continue

- Branch already created → continue on the part that covers the work done, skipping this choice. Otherwise: one part ready now (not blocked) → continue this task on it. More than one → ask which one here; each other one is a later `/simo-dev:task-intake <key>` in a new session. None ready → report the keys and close the task (phase 11's three calls, `result=abandoned`, notes `split only`).
- A sub-task that existed before this run → fetch it as in phase 2 before going on.
- From then on `<KEY>` is the sub-task's key: every ticket call, comment and the phase 11 transition use it, and the session rename runs again with it. Phase 3's go not run yet → run it on the sub-task; one created in this run skips `post_requirements_review.py` and gets the gate's criteria in its `Direction` comment. Already run on the umbrella → only the assign and transition calls, on the sub-task.
- No branch yet → name it after the sub-task; `task_bound` gets its key.
- Branch already created → keep it, never rename it, so the MR's branch keeps the umbrella key; `task_bound` stays as recorded. `git -C "<WT>" check-ignore -q .claude/ticket-key-override` non-zero → add `.claude/ticket-key-override` on its own line (file created if missing) to the file `git -C "<WT>" rev-parse --path-format=absolute --git-path info/exclude` prints. Write the sub-task key as one line to `<WT>/.claude/ticket-key-override` (create `<WT>/.claude/` if missing): `mr_create.py`, `mr_followup.py` and `post_tracker_comment.py --branch-of` read it before the branch. Never commit it.
- The umbrella follows its sub-tasks through `--sync-parent`; it closes by hand, after the user checks the whole feature.
