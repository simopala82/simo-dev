# simo-dev

Personal end-to-end dev flow plugin for Claude Code: intake, plan, review, MR, follow-up, merge, tracking.

This README is the entry point — what the plugin does and how its skills chain together. For full operational detail (issue-tracker transitions, subagents, code-review severity table, dev-flow journal, install/maintenance ritual) see [`docs/canonical-flow.md`](docs/canonical-flow.md).

## Installation

### Install from GitHub

The plugin is published at [`github.com/simopala82/simo-dev`](https://github.com/simopala82/simo-dev).
The repo is its own marketplace, so two commands in a Claude Code session are enough:

```
/plugin marketplace add simopala82/simo-dev
/plugin install simo-dev@simo-dev-marketplace
```

Then restart Claude Code (or run `/reload-plugins`) so the skills load, and check that
`/plugin` lists `simo-dev`. Optional next step: connect an issue tracker, per
"Configuring the tracker" in [`docs/canonical-flow.md`](docs/canonical-flow.md) (no tracker
works out of the box).

To get a new version later, refresh the marketplace, update the plugin, then restart Claude Code:

```
claude plugin marketplace update simo-dev-marketplace
claude plugin update simo-dev@simo-dev-marketplace
```

Releases and their notes: [GitHub Releases](https://github.com/simopala82/simo-dev/releases).

### Optional: the status strip

[`simo-dev-status`](https://github.com/simopala82/simo-dev/tree/master/simo-dev-status) is a second plugin
in the same marketplace: a strip above the prompt with the task's worktree, ticket, merge requests and flow
step. simo-dev works the same without it.

```
/plugin install simo-dev-status@simo-dev-marketplace
```

### Or ask Claude Code to do it

Open a session (in any repo) and ask Claude Code to install this plugin from
`github.com/simopala82/simo-dev`. It runs the commands above for you and can confirm the
marketplace registered and the plugin loaded.

For example:

> Install the plugin https://github.com/simopala82/simo-dev.

### Prerequisites

- **Claude Code CLI**, not just the Claude Desktop app. `/plugin marketplace add` and
  `/plugin install` (used below) are Claude Code CLI-only — the Desktop app has a separate,
  different plugin-browser UI that does not support these commands. Install the CLI with the
  native installer (no Node.js required):
  - Windows (PowerShell): `irm https://claude.ai/install.ps1 | iex`
  - macOS / Linux: `curl -fsSL https://claude.ai/install.sh | bash`
- **git**, reachable from the same shell — needed to clone the marketplace source. The repo is
  public and cloned over HTTPS, so no GitHub account or SSH key is needed.

Once installed, the skills themselves need:

- **Python 3** — required, near-universal across skill bodies: almost every skill's `lib/*.py`
  helpers run through it.
- **`glab` or `gh`** — one of the two, whichever matches the forge (GitLab or GitHub) your own
  projects are on, not both. Azure Repos needs neither, only a token or `az login`:
  [`docs/canonical-flow.md`](docs/canonical-flow.md), "Azure Repos". A self-hosted GitLab or GitHub Enterprise whose hostname is not
  `gitlab.*` needs one setting: [`docs/canonical-flow.md`](docs/canonical-flow.md), "Configuring the forge host".
- **A tracker** — optional. Jira, GitHub Issues and Azure Boards are built in, one `type` setting per ticket
  prefix (plus the address of the site or project, for Jira and Azure Boards); any other tracker works through commands of your own. Setup:
  [`docs/canonical-flow.md`](docs/canonical-flow.md), "Configuring the tracker".

### After installing: rules that belong in your own CLAUDE.md

The flow is the `task-intake` skill: Claude invokes it on a dev task (or you run `/simo-dev:task-intake`); no hook starts it.
A few rules it relies on hold outside any skill too, so they belong in **your own** global
`CLAUDE.md`, not in the plugin package: Claude Code loads `CLAUDE.md` on every turn, a skill body
only when the skill runs.

1. **Headings the skills refer to.** task-intake follows your `Worktrees` and `Worktree cwd gotcha`
   sections when present, and the `guide` skill points to them. Write them in your own words:
   - `Worktrees`: one worktree per task, at `<repo>/.worktrees/<name>`.
   - `Worktree cwd gotcha`: substitute the worktree's absolute path literally (`git -C "<path>"`)
     in every command, never `cd` to set context.
2. **Rules with no heading**: the merge / force-push permission gates, your ticket
   rules if you use a tracker (task-intake reads them before it touches a ticket), and where a
   spawned session starts (its `cwd`). Copy them from wherever your own conventions already state
   them, or write them fresh.
3. **The In-scope improvement rule** — always-on, since it also governs edits made outside any
   skill:

   > **In-scope improvements**: a change touching only files already in the task's diff or plan is
   > done in the same task and declared in the commit message body — never spawned as a follow-up.
   > Ask first when it needs a decision or would swell the diff noticeably. Dead code in a file in
   > the diff is deleted when `rg -uu` finds no other use, asked about when search can't verify it,
   > and only mentioned outside the diff. Detail: `docs/canonical-flow.md` "In-scope improvements".
4. **Personal identity stays yours.** Tracker user and git author name belong in your own
   `CLAUDE.md` too — set them to your own values, there's nothing to copy from the plugin.
5. For everything else, see [`docs/canonical-flow.md`](docs/canonical-flow.md).

## Plugin layout

- `.claude-plugin/plugin.json` — manifest (name, version, skills dir)
- `.claude-plugin/marketplace.json` — self-hosting marketplace manifest, lets this repo be added
  directly as a Claude Code marketplace (see Installation → Install from GitHub above)
- `docs/canonical-flow.md` — full operational detail (see above)
- `hooks/` — hooks wired from your own `settings.json`: skill-invocation logger that also writes the task's flow events, idle-reuse warning
- `lib/` — shared Python helpers used across skills (tracker config, repo identity, MR presentation, etc.), the built-in trackers' scripts (`lib/trackers/`), one module per git forge (`lib/forges/`), plus `lib/flow_dashboard.py` (see [Monitoring](#monitoring))
- `skills/*/SKILL.md` — one directory per skill (see reference table below)

To modify this plugin's source and have Claude Code pick up the change, bump the version in
`.claude-plugin/plugin.json` and follow the release ritual — documented in `docs/plugin-release.md`
in the `simo-scripts` monorepo where this plugin's source lives — editing the source alone does not
apply changes, Claude Code runs a materialized cache copy.

## The simo-dev flow

One skill, `task-intake`, runs a task from a ticket key or a free-text prompt to a merged,
tracked change:

```mermaid
flowchart TD
    Start(["Ticket or free-text prompt"]) --> CTX["Context"]
    CTX --> DG{"Direction gate"}
    DG -. "open decisions" .-> GM["grill-me"]
    GM -.-> DG
    DG --> PG{"Plan gate<br/>(skipped when small)"}
    PG --> WT["Worktree and branch"]
    WT --> IMP["Implement and test<br/>then simplify (skipped when small)"]
    IMP --> REV["Review<br/>code-reviewer, at most 3 rounds"]
    REV --> MR["Push and MR"]
    MR --> FU["Follow-up<br/>pipeline + comments"]
    FU --> MERGE{{"Merge gate"}}
    MERGE --> TRACK["Tracking and close<br/>ticket, worktree, journal"]

    classDef hardGate fill:#7f1d1d,stroke:#f87171,stroke-width:3px,color:#fff
    classDef softGate fill:#78350f,stroke:#f59e0b,stroke-width:2px,color:#fff,stroke-dasharray: 4 2
    classDef side fill:#1e3a5f,stroke:#3b82f6,stroke-width:1px,color:#fff,stroke-dasharray: 3 3
    class MERGE hardGate
    class DG,PG softGate
    class GM side
```

Gates: direction, plan (unless the change is small; the skill says why it skips it) and merge.
The merge needs your explicit yes for that MR in that session, and is never an auto-merge.
Force-push of a protected branch is never done. Rare branches (resume of a task already started,
split into sub-tasks, plan on a file, carrying `grill-me` files into the worktree) live in
`skills/task-intake/lib/*.md`, read only when they apply. The ticket moves to In Progress on
the direction go, to CodeReview when the MR is created, and to Ready for Testing (or the prefix's
`post_merge_state`) after the merge.

The longer skill chain of earlier versions (a different `task-intake`, `plan-write`, `plan-execute`,
`review-loop`, `commit`, `mr-followup`, `afk`) was removed in 0.1.318; its tasks still show in the
journal and the dashboard. Its unattended mode came back as `autorun-task-intake`, over today's `task-intake`.

### Side skills

- **`autorun-task-intake`** — drives `task-intake` while you are away, answering its gates itself up to the merge gate, which stays yours. Launch as `/loop simo-dev:autorun-task-intake [ticket or task]`; with a plan file each plan task runs in its own subagent; a wakeup resumes it after a usage limit; ask it to stop to take over.
- **`grill-me`** — one-question-per-turn interview to resolve open decisions or produce an approved design spec; reached explicitly or from the direction gate.
- **`spawn-task`** — writes a session brief (task, files/area, done) and starts the session.
- **`debug`** — root cause first, fix second, for a bug or failing test whose cause is not known yet.
- **`github-issues`** — creates GitHub issues (and sub-issues) as tickets, for a prefix whose tracker is GitHub Issues.
- **`azure-boards`** — creates Azure Boards work items (and child items) as tickets, for a prefix whose tracker is Azure Boards.

## Monitoring

`lib/flow_dashboard.py` builds a local HTML page of your tasks: the status of each (running, stale, archived, done, or untracked for skills run outside a task), its timeline (steps, subagents, gates, time spent waiting for you) and the tokens, model and estimated cost of every step and subagent. Use it to see where a task stands, or what an unattended run did while you were away. Its Scheduled tab shows what the desktop app's scheduled tasks cost: per task, a run that found nothing to report and the total per day; click a task for its runs.

![simo-dev flow dashboard, Tasks view (demo data)](docs/images/dashboard.png)

Build it and open it:

```bash
python3 "$(printf '%s\n' ~/.claude/plugins/cache/simo-dev-marketplace/simo-dev/*/ | sort -V | tail -1)lib/flow_dashboard.py" && open ~/.claude/state/dev-flow-dashboard.html
```

It shows only this machine's tasks. The open page reloads every 5 minutes, so run the command again to refresh the data and the page picks it up (on Linux, `xdg-open` instead of `open`). Detail: [`docs/canonical-flow.md`](docs/canonical-flow.md), "Dev-flow journal and dashboard".

## Skill reference

| Skill | Purpose | Trigger |
|---|---|---|
| `task-intake` | The whole task: direction, plan, worktree, implementation, review, MR, follow-up, merge, tracking | Any dev task on a repo, or `/simo-dev:task-intake` |
| `autorun-task-intake` | Drives `task-intake` unattended up to the merge gate; never merges | `/loop simo-dev:autorun-task-intake [ticket or task]` |
| `grill-me` | Interview to resolve open decisions (decisions mode) or produce an approved design spec (design mode) | Explicit request, or the direction gate |
| `spawn-task` | Writes a session brief (task, files/area, done) and the minimal `start_session` fields, then starts it | "spawn this" |
| `guide` | Short pointer to the flow and its reference docs | On demand |
| `debug` | Root-cause investigation before any fix | A bug or failing test with no known cause |
| `github-issues` | Creates GitHub issues as tickets, sub-issues included | The flow, for a prefix of type `github-issues`, or on request |
| `azure-boards` | Creates Azure Boards work items as tickets, child items included | The flow, for a prefix of type `azure-boards`, or on request |

Bundled agent: `code-reviewer`, used by task-intake phase 7 and, on request, to critique a plan file. It runs on the session's model.

## License

MIT — see [`LICENSE`](LICENSE).

## Further reading

- [`docs/canonical-flow.md`](docs/canonical-flow.md) — full detail: issue-tracker transitions and how to configure one, subagents, code-review severity table, dev-flow journal
- In the `simo-scripts` monorepo (where this plugin's source lives) — `docs/plugin-release.md`: how to release a change to this or any local plugin (version bump, cache resync, restart)
- In the `simo-scripts` monorepo — `docs/agents/domain.md`, `docs/agents/issue-tracker.md`, `docs/agents/triage-labels.md`: repo-level conventions the skills expect to be followed
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — how to propose a change, run tests locally, and why there's no CI yet
