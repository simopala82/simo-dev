# Canonical task flow

The end-to-end flow for a task is one skill, `simo-dev:task-intake` (`skills/task-intake/SKILL.md`, started with `/simo-dev:task-intake`). Its phases: start (resume check, task telemetry), context, direction (gate), plan (gate unless small; on a file past about 8 steps, `skills/task-intake/lib/plan-file.md`), worktree and branch, implement and test (then a `simplify` pass on the task's files, unless small), review (`simo-dev:code-reviewer`, at most 3 rounds), push and MR, follow-up (pipeline and comments), merge (gate), tracking and close. Rare branches live in its `skills/task-intake/lib/*.md` (resume, split, plan file, carry, mockup) and are read only when they apply.

The full flow of earlier versions (a longer `task-intake` with its `plan-write`, `plan-execute`, `review-loop`, `commit`, `mr-followup` and `afk` chain, the "flow active" flag and its hooks) was removed in 0.1.318; read it from git history when needed. Its tasks still show in the journal and the dashboard.

Unattended mode: `simo-dev:autorun-task-intake` (`skills/autorun-task-intake/SKILL.md`, launched as `/loop simo-dev:autorun-task-intake`) drives task-intake and answers its gates up to the merge gate, which stays the user's. `lib/autorun_state.py` keeps its per-repo+branch liveness state (a stop leaves a tombstone a queued wakeup honors) and its per-task decision notes, read for the recap at the park. Its gate events carry `skill=simo-dev:autorun-task-intake`. With a plan file, phase 6 hands each plan task to a subagent (brief: `skills/autorun-task-intake/step-agent.md`).

Hooks that run from the source tree (entries in the user's `~/.claude/settings.json`): `hooks/skill_logger.py` (every Skill call: the `step_start` flow events) and `hooks/reuse_warn.py` (warns once when a session whose task ended gets a prompt after more than an hour idle: new work is cheaper in a new session).

## Ticket transitions

Forward-only, idempotent, opt-out, best-effort. The flow moves the ticket to `In Progress` on the direction go (phase 3), to `CodeReview` when the MR is created (`lib/mr_create.py create`), and after the merge to the prefix's `post_merge_state` (default `Ready for Testing`; phase 11). Each transition looks up `transition_cmd` for the ticket's prefix (`lib/tracker_config.py`, `~/.claude/simo-dev/tracker.json`) and invokes it if configured; not configured (e.g. a read-only tracker) → the step is a no-op. Exit code 8 means the ticket was left untouched because it is Blocked on the tracker side; the `In Progress` call reports it, the later calls pass `--clear-blocked`.

## Configuring the tracker

`lib/tracker_config.py` maps a ticket-key prefix (`PROJ`, `ACME`, whatever a project uses) to the commands and settings the flow uses for its tickets, listed below. Config lives at `~/.claude/simo-dev/tracker.json` (global per user, not versioned in this repo; override for tests only via `SIMO_DEV_TRACKER_CONFIG` or `--config`). A `*_cmd` value may write `{plugin_root}` for the installed plugin's folder (e.g. `python3 {plugin_root}/lib/<script>.py`), resolved each time the command runs: the form for a marketplace install, whose versioned cache path `set` refuses to store.

```bash
python3 lib/tracker_config.py get <PREFIX> <FIELD>
python3 lib/tracker_config.py set <PREFIX> <FIELD> <VALUE>
python3 lib/tracker_config.py run [--cwd <DIR>] <PREFIX> <FIELD> [ARGS...]
python3 lib/tracker_config.py ticket-line <KEY>
```

`run --cwd <DIR>` runs the command in `<DIR>` (before `<PREFIX>`, like `--config`). A command that finds its repo from its working directory, such as one backed by the repo's own issues, writes to that repo, so the flow's comment, assign and transition calls always pass the checkout.

**Built-in trackers.** The plugin ships the commands for three trackers. `type` names one and supplies the defaults of the fields below:

```bash
python3 lib/tracker_config.py set ACME type github-issues

python3 lib/tracker_config.py set PROJ type jira
python3 lib/tracker_config.py set PROJ url https://example.atlassian.net

python3 lib/tracker_config.py set SHOP type azure-boards
python3 lib/tracker_config.py set SHOP url https://dev.azure.com/acme/My%20Shop
```

- `github-issues` (`lib/trackers/github/`) — needs `gh`, logged in. `ACME-12` is issue 12 of the repo the command runs in. Covers fetch, comments, transitions (In Progress = label and assignee, then closed on merge), creation with sub-issues (skill `simo-dev:github-issues`) and the `Closes #N` line of the PR body.
- `jira` (`lib/trackers/jira/`) — needs the `jira` CLI, logged in, plus an API token for the REST calls: `JIRA_API_TOKEN`, or the macOS keychain entry `jira-api-token`. The user is `JIRA_USER`, else what `jira me` prints. Covers fetch, assign, comments, transitions, acceptance criteria and links; no `create_skill` and no `supports_subtasks`, set your own. Its settings:
  - `url` — the site. Unset → the server in the `jira` CLI's config, and no default `browse_url`.
  - `states` — the workflow's states in forward order, for a project whose names the built-in list does not know (the script's error says so): a JSON array of arrays of synonyms, `In Progress` and `Done` included. The flow asks for `In Progress`, `CodeReview` and the `post_merge_state`: put each of those names in the group of the state it stands for, e.g. `[["To Do"], ["In Progress"], ["Peer check", "CodeReview"], ["Shipped", "Done", "Ready for Testing"]]`. `Done` marks where a sub-task counts as finished: once all of them are there, the parent is left for you to close.
  - `blocked_field`, `blocked_reason_fields` — for a workflow that forbids moving a ticket while a field is set: that field's id, and a JSON array with the ids of the fields that hold the reason.
- `azure-boards` (`lib/trackers/azure/`) — Azure Boards on Azure DevOps Services, over REST, no CLI. `SHOP-12` is work item 12 of the project in `url`, which is required; an item of another project is refused. Sign in as in "Azure Repos" below; a token needs the scope Work items (read & write), and Code and Build only when the repo is on Azure Repos too. Covers fetch, assign, comments, transitions, creation with child items (skill `simo-dev:azure-boards`) and a `#12` line at the end of the PR body. What to know:
  - Transitions follow the category of a state, read from the server, so every process works, a customized one included: `In Progress` is Active, Doing or Committed; after the merge the item goes to Resolved when its type has that state (or one of the Resolved category), else to Done or Closed; one already moved by hand to a state listed after that stays there. To always close it, set `post_merge_state` to `Completed`. `CodeReview` moves the item only when its type has a state with that name. A state never goes back.
  - Code on GitHub and items on Azure Boards: set `pr_body_ticket_line` to `AB#{number}`, since `#12` there is an issue of the repo.
  - The documentation does not say whether `#12` in a PR created over the API also adds the PR to the item's Development section: if it does not, link it on the PR page.
  - Not covered: Azure DevOps Server (self-hosted), "blocked by" links, acceptance criteria written to the item, moving a parent with its children.

A field set in the entry wins over the `type`'s default; an empty value switches the default off. Without `type` nothing is supplied: every field is yours to set, for any other tracker.

Fields, one per prefix:

- `type` — a built-in tracker (above).
- `fetch_skill` — resolves a ticket's title/description/AC/status/links given its key (phase 2, when `scope_fetch_cmd` prints nothing).
- `transition_cmd` — invoked with the ticket key and a target state to move it forward (see above). It may also receive trailing flags (`--leaf-only`, `--sync-parent`, `--clear-blocked`) and must accept any it has no concept for. Exit code 8 is reserved for "ticket left untouched because it is Blocked".
- `create_skill` — creates a new ticket (phase 3, and sub-tasks in `skills/task-intake/lib/split.md`).
- `supports_subtasks` — `true`/`false`; gates automated sub-task creation for cross-repo/team work.
- `post_merge_state` — the state a ticket lands on post-merge; defaults to `Ready for Testing` when unset.
- `scope_fetch_cmd` — prints ticket-view text: phase 2's fetch and `lib/jira_scope.py`; `-` means explicitly declined, treated the same as unconfigured.
- `requirements_review_cmd` — writes the acceptance criteria back to the ticket (`lib/post_requirements_review.py`, phase 3).
- `comment_cmd` — invoked as `<CMD> <key> <body-file>`; posts the file as one ticket comment. Every gate comment the flow posts goes through it (`lib/post_tracker_comment.py`).
- `link_cmd` — invoked as `<CMD> <blocked-key> <blocker-key>`; records a "blocked by" link, already-linked counts as success (`skills/task-intake/lib/split.md`).
- `assign_cmd` — invoked as `<CMD> <key>`; assigns the ticket to the current user, idempotent (phase 3).
- `pr_body_ticket_line` — a template, not a command: `{key}` and `{number}` (the digits after the key's last dash) are substituted and the line is appended to the MR/PR body `lib/mr_create.py body` generates. Typical value for a tracker backed by the same repo's issues: `Closes #{number}`, so the forge closes the issue on merge. A key not ending in `-<digits>` gets no line. Preview with `ticket-line <KEY>`.
- `browse_url` — a template, not a command: one ticket's web page, with `{key}`, `{number}` and `{repo_url}` (the repo's `origin` as an https web URL) substituted, e.g. `https://tracker.example/browse/{key}` or `{repo_url}/issues/{number}`. The flow reads it only through the dashboard (`lib/flow_dashboard.py`, read-only), which links each task's ticket but gives no link for a `{repo_url}` template, since it does not know the repo's `origin`; tools outside the flow (a status line) use it to link a branch's ticket. Unconfigured → no link.

An unconfigured field is a silent no-op, never an error — a read-only tracker, or no tracker at all, both work out of the box. To disable tracker integration entirely for a repo or session: `DEV_FLOW_NO_TRACKER=1` or a `.claude/no-tracker` marker file.

Example — a tracker with no built-in type, wired to your own command (illustrative; any command that accepts the same arguments works):

```bash
python3 lib/tracker_config.py set TEAM transition_cmd "my-tracker move"
python3 lib/tracker_config.py set TEAM post_merge_state "Ready for Testing"
```

## Configuring per-repo settings

Settings that belong to a repo rather than to a ticket prefix live in `~/.claude/simo-dev/repo.json` (global per user, not versioned; override for tests only via `SIMO_DEV_REPO_CONFIG` or `--config`), read and written by `lib/repo_config.py`. Entries are keyed by repo-id (`lib/repo_identity.py`): the normalized origin URL (`git.example.com/team/app`), or the main checkout's absolute path when there is no origin — the same value from every worktree of the repo. Not keyed by ticket prefix: one prefix often spans several repos that need different settings.

```bash
python3 lib/repo_config.py get --repo <any-checkout-or-worktree> <FIELD>
python3 lib/repo_config.py set <checkout-path-or-repo-id> <FIELD> <VALUE>
```

`set` accepts a checkout path or a literal repo-id / origin URL, so a repo can be configured without a local clone. Prefer the checkout path; a literal URL must be the one `git remote get-url origin` prints, since an ssh form with a port does not normalize to the same id as its https form. `get` prints the value, or nothing when unset, with rc 0 either way.

Fields, one per repo:

- `release_skill` — a skill name. Consumer: `simo-dev:task-intake` phase 11, once its task is closed, invokes it with the Skill tool and args exactly `post-merge`; the skill owns its own gates and output from there. Unset = no output at all. It needs no ticket, and runs only after a user-confirmed merge. Invocation environment: the task worktree may be removed by then and the Bash cwd may still point at that unlinked directory, and the main checkout may not have been refreshed. So the skill must not rely on its cwd: it resolves its repo by absolute path and fetches what it needs itself.

Example (illustrative):

```bash
python3 lib/repo_config.py set git.example.com/team/app release_skill my-plugin:my-release
```

## Configuring the forge host

The flow opens and follows an MR/PR with `glab`, `gh` or, on Azure Repos, its own REST client, picked from the host of `origin`. `github.com` and hosts named `gitlab.*` need no setup; Azure Repos needs a sign-in ("Azure Repos" below). Any other host, such as a self-hosted GitLab or a GitHub Enterprise Server, needs one entry in `~/.claude/simo-dev/forge.json` (global per user, not versioned; override for tests only via `SIMO_DEV_FORGE_CONFIG`), read and written by `lib/forge_config.py`:

```bash
python3 lib/forge_config.py set git.example.com type gitlab
python3 lib/forge_config.py set code.example.com type github
```

- The host is the bare hostname of the web address: no scheme, port or path. With an SSH alias in `origin`, configure that web address, not the alias: `ssh -G` resolves it.
- An entry wins over the built-in rules. Types: `gitlab`, `github`.
- Log the CLI in to that host too: `glab auth login --hostname <host>` or `gh auth login --hostname <host>`.
- An unknown host stops the flow with the command to run. A broken `forge.json` stops it too, for every repo.
- Not covered: an HTTPS address on a port other than 443, and a server whose web hostname is neither in the `origin` URL nor what `ssh -G` gives.
- GitHub Issues as the tracker (`type: github-issues`) needs only the `gh` login: it takes the server from `gh repo view`, not from `forge.json`. With remotes on two servers that may not be `origin`'s: pick the repo with `GH_HOST=<host> gh repo set-default <owner/repo>`.

### Azure Repos

For repos on `dev.azure.com` or `*.visualstudio.com`, over HTTPS or SSH. No entry in `forge.json` and no `az` extension: `lib/azure_devops.py` calls the REST API. Sign in with one of these, first match wins:

- a personal access token in `AZURE_DEVOPS_EXT_PAT`, with the scopes Code (read & write) and Build (read), limited to your organization;
- the same token in the macOS keychain: `security add-generic-password -s azure-devops-pat -a "$USER" -w` asks for it;
- `az login`, with an account that can open the organization.

What is different there:

- The PR gets no assignee: Azure Repos has none, the creator is its author.
- A PR description holds 4000 characters. A longer one loses its diagram, then its end; the command says so.
- `pipeline` covers the builds of the PR and of its branch in Azure Pipelines. A check that another service posts on the PR shows up only as a `note:` of `merge-info`, when a branch policy requires it. `unverified` means that builds exist and none ran on the approved commit; with some that did, a `note:` names the pipelines that did not.
- The merge squashes unless the PR asks for another strategy, deletes the source branch and never bypasses a branch policy. It checks the head again right before it asks. Whether the server itself refuses a commit that is no longer the head is not documented, so the command also checks afterwards which commit was merged.
- Not covered: Azure DevOps Server (self-hosted), PRs from a fork, auto-complete. Azure Boards as the tracker is a separate setting: "Built-in trackers" above.

### Adding a forge

Each forge is one module in `lib/forges/`. It describes the forge (names, the arguments of each CLI call, how to read the answers; without a usable CLI, those of a script in `lib/`, as `lib/azure_devops.py`) and runs nothing on its own: retries, stops and the check before a push are shared code. The list of what a module must have is the docstring of `lib/forges/__init__.py`; `lib/tests/test_forges.py` fails when something is missing, and when a shared script names a forge. A forge also needs a script that waits for its pipeline and one that prints the open review comments, with the exit codes of the existing ones (`lib/pipeline_poll_gitlab.py`, `lib/fetch_discussions.py`).

## Subagents

- `simo-dev:code-reviewer` is dispatched by task-intake phase 7 and, on the user's request, by its plan-file critique (`skills/task-intake/lib/plan-file.md`). It has no `model:` pin, so it runs on the session's model. It pins `effort: high` in its frontmatter and denies `Edit`/`Write`/`NotebookEdit` (Bash stays). Per the subagent docs the pin overrides the session's effort, so it would also lower the reviewer under an `xhigh`/`max` session (per docs, not measured). The caller's rules (no edits until its findings arrive, since it may run in the background; verify each finding before applying it) live in the agent's own definition.
- Every subagent this plugin dispatches works in-line within its own turn and returns its findings as its final message — never its own `Agent` children, never `run_in_background`: a subagent can't await its background children. It also inherits the caller's Scratchpad directory, so a throwaway script it writes there can overwrite the caller's: the reviewer agent carries a `mktemp -d` rule in its definition, and a new dispatch site needs the same line in its prompt.

## Dev-flow journal and dashboard

Each task is a stream of **flow events** (`lib/flow_telemetry.py`) in `~/.claude/state/dev-flow/<task-id>.jsonl`. task-intake phase 1 mints the task ID (`<YYYYMMDDTHHMM>-<session8>`, `start --variant lite`) and the session holds it in `<dir>/adopted/<session-id>`; tasks of the retired full flow were held by `lib/flow_state.py`'s session flag and worktree marker, still read by `current`. Events: `step_start` (the Skill hook, and task-intake's phase entries as `simo-dev:task-intake/<phase>`: each phase is a step of its own), `task_bound` (ticket, branch, repo — phase 5), `gate` (direction, plan, review, merge, MR creation, resume, `handoff=released` when `close` ends a session's share of the task), `outcome` and `attribution` (phase 11), and `task_link` (`parent`, from `start --parent-task`). An event holds names, short answers, counts and times — never prompts, code or diffs; `outcome` alone carries three short summaries (task, friction, notes).

Writing the `outcome` attributes the task's tokens from its sessions' transcripts (main thread plus subagents, deduped by `message.id`, inside the task's time window; `lib/transcript_usage.py`), each record priced at its own model's list price. `flow_telemetry.py render` regenerates `~/.claude/state/dev-flow-journal.md` whole from every task file: the journal is a view, edit the events, never the file. Session and unfinished task files untouched for 90 days are pruned; finished tasks stay.

**Dashboard.** `python3 lib/flow_dashboard.py [--out PATH] [--task TASK_ID] [--no-reconcile]` writes one self-contained HTML page to `~/.claude/state/dev-flow-dashboard.html`, or to `$SIMO_DEV_DASHBOARD` when set. Before a full build it runs `flow_telemetry.py reconcile`, which closes a task whose MR/PR was merged outside the flow (forge UI, an archived session) with an `outcome` dated at the merge. Its Scheduled tab shows the token cost of the desktop app's scheduled-task runs, read from the app's session store and the runs' transcripts: per task the mean cost of a quiet run (one that sent no push notification) and the cost per day, and on a click the runs of a task, each with its model, outcome and cost; `python3 lib/scheduled_usage.py [--days N]` prints the per-task and per-day tables as text.

## In-scope improvements

An **In-scope improvement** is a change beyond the literal request that touches only files already in the current task's diff or plan.

- **Never spawn a follow-up for one** (`start_session` or otherwise): do it in the current task.
- Needs the user's decision (a reasonable alternative exists) or would swell the diff noticeably → ask in-session. Never spawn silently, never skip silently.
- A change reaching any file or repo outside the task stays a follow-up.
- **Pre-existing dead code** in a file in the diff: delete it when `rg -uu` over the repo finds no other use of the symbol (hits only in plans/specs under `docs/` or in build output are not uses — name them in the evidence). Not verifiable by search (reflection, runtime-built names, external entry points) → ask. Outside the diff → mention only.
- **Review findings**: a `low` on a file in the diff may be applied in the review round that found it; one found in the last allowed round is listed only. A fix that completes the branch's own change (documents a flag the branch added, re-adds a line the branch removed) is part of the requested work, not an In-scope improvement.
- **Transparency**: each one is declared in one line (file, what, why) in the commit message body of the commit that carries it, and listed in the final report.

## Code review severity

Used by task-intake phase 7 and its plan-file critique (`skills/task-intake/lib/plan-file.md`).

- `low` — style/cosmetic. On a file in the diff, applied per "In-scope improvements"; otherwise informational.
- `medium` — code smell, missing test coverage, minor bug, perf concern. Fixed, or rejected with a reason told to the user.
- `high` — correctness bug, security issue, data-loss risk. Fixed, or rejected with a reason told to the user.
- `critical` — blocks merge.

Reviewer subagent must emit findings as `[severity] file:line — message` (one per line).

## Deferred-tool availability

A tool can be callable, listed only as deferred, or absent in a given session. Every availability gate on a tool that can be deferred decides the same way:

- Already callable (including loaded earlier this session) → use it.
- Otherwise (listed only as deferred, or not listed at all) → run `ToolSearch` `select:<full-tool-name>` once. Never skip that load because the name is not listed.
- Schema returned → available. No schema (a denied or failed `ToolSearch` included), or no `ToolSearch` tool → not available: the site's own fallback, unchanged.

Tools gated this way (observed, not a closed set): `SendMessage`, `MarkChapter`, `mcp__ccd_session__start_session`, `mcp__visualize__show_widget`, the `mcp__ccd_session_mgmt__*` tools. Each site states the load inline and keeps its own fallback; none depends on this section being read.

Observed 2026-09-30: the visualize server can register only under a hashed `mcp__<uuid>__` prefix. `select:` on the canonical name then returns no schema and the site falls back — expected, not a regression.

Observed 2026-12-25: the desktop app exposed the chapter tool as `MarkChapter`, and `select:mcp__ccd_session__mark_chapter` returned no schema. The task-intake site loads both names in one `select:`.

# Install & maintenance

## Install (teammate)

See [`README.md`](../README.md) → Installation for how to install.

## Local dev refresh

The `simo-local` marketplace is a directory source: the installed copy is cached at `~/.claude/plugins/cache/simo-local/simo-dev/<version>/` and `claude plugin update` is a **no-op unless `plugin.json` `version` is bumped**. After editing the plugin source in place, force a fresh cache with:

```bash
claude plugin uninstall simo-dev@simo-local && claude plugin install simo-dev@simo-local
```

(or bump `version` in `plugin.json`). Restart Claude Code / `/reload-plugins` to load the refreshed skills.
