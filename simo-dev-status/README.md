# simo-dev-status

A strip above the prompt for people who work with the [simo-dev](https://github.com/simopala82/simo-dev) flow. It shows where the
session works and how far the task is, and it can guard two mistakes the flow warns about. It is a plugin
of function hooks (a mod): it needs a Claude Code build that loads them, and it draws in the desktop app
and in the terminal.

Installing it is the opt-in. simo-dev works the same without it.

## Install

If you installed simo-dev from a marketplace, use the same one: refresh it with
`claude plugin marketplace update <that marketplace>`, then `/plugin install simo-dev-status@<that marketplace>`.
Otherwise install it from GitHub, in a Claude Code session (2.1.275 or later):

```
/plugin install simo-dev-status --marketplace simopala82/simo-dev
```

Then restart Claude Code.

To try it for one session without installing it, start Claude Code with `--plugin-dir <path to this folder>`.

## What it shows

Desktop, first row:

- the repo and, in a task worktree, the tree (`acme-api › status-strip`)
- the branch, the number of changed files, the commits ahead of and behind the upstream
- the ticket simo-dev derives for the branch, as a link, when it knows where that tracker's tickets live
- the merge or pull requests of the branches seen in the session, each with its state
- the simo-dev skill the session last ran, with the phase it is in when it has phases (`task-intake › review`),
  and `autorun` while `simo-dev:autorun-task-intake` drives it. Another simo-dev skill
  run inside a phase (`debug`) takes its place until the next phase.
  Before any simo-dev skill has run, no step is drawn

At its right edge: how full the context is, in thousands of tokens and as a share of the window (`46k (23%)`), and
the minutes before the prompt cache expires. On a narrow window they stay there and the rest of the row wraps, from
its end: the step first, then the merge requests, each with its state, then the ticket. When fewer than about 24
characters are left beside them, they drop to a line of their own.

A usage figure stays short until it gets tight. From 75% it turns to the warning color, from 90% to the error
one, and it brings its detail:

- `context 780k (78%) ~3 turns`: the turns left before the context is 90% full, estimated from how much the last few
  turns added. Nothing before two turns have ended
- `cache 2m hit 64%`: from two minutes before the cache expires, with the share of the last turn's cacheable
  input that came from the cache. A toast says it too, once per expiry.
  After it, `cache expired` until a request fills the cache again
- `week 96% ↻ Tue 09:00`: when the limit resets, in local time

A dash means not known yet: the context before the first answer of a conversation, a limit whose reset has
passed since the last answer.

Desktop, second row, only while there is something to say:

- the step Claude is on in the task list the desktop app shows, with its place in it (`Write the fix (2/5)`),
  hidden from the end of the turn, where the list is closed, until a later turn moves it on
- one entry for each background task that is running or failed, and a count of the finished ones
  (kept for 10 minutes). A task that was stopped, by you, by Claude or with its session, leaves the strip.
  The reviewer that holds the edit lock says so, with the time it has run: `⟳ Review the diff 4m · edits locked`
- at its right edge, the usage limits of the account (`5h`, `week`, `spend`), each when the engine reports it. On a
  narrow window they behave like the figures of the first row, and the work in flight wraps beside them

The terminal gets one line with the same facts in short form, without the task list; a usage figure there takes
its color and no detail:

```
acme-api/status-strip ⎇ feat/ABC-12-status-strip ● 3 ↑2 · ABC-12 · !482 · step task-intake/review · autorun · bg 2 · locked · ctx 410k (41%) · cache 47m · 5h 23% · wk 78%
```

It follows the task: once a file path or a Bash command of the main conversation names a path under
`<repo>/.worktrees/<name>` (or a worktree the desktop app made for the session), the strip describes that tree
and not the folder the session started in.

The place, the ticket, the merge requests and the autorun mark are read when the session starts, when a turn
of the main conversation ends and when the session folder changes. An idle session keeps what it had. An
answer about the ticket or the merge requests is kept for two minutes before it is asked again.

The usage figures are the engine's own, read when it measures the session, at each turn end and once a minute.
The turns left are the plugin's estimate. The phase is read from the command `simo-dev:task-intake` runs as it
enters one (`flow_telemetry.py event --type step_start`): a simo-dev that words it differently shows the skill
alone.

## Options

Set them when the plugin is enabled, or later in its configuration.

| Option | Default | What it does |
| --- | --- | --- |
| `editLock` | on | While `simo-dev:code-reviewer` runs in the background, refuses Edit, Write and NotebookEdit on repo files that are not gitignored. The reviewer describes the tree it read, so an edit made meanwhile goes unreviewed. The lock ends with the reviewer, or after 30 minutes. |
| `worktreeGuard` | off | While the session works in a task worktree, refuses Edit, Write and NotebookEdit on the same file in the main checkout and names the path in the worktree, flags a Read of it, and refuses a `git` call without `-C` unless the shell already sits in the worktree. |
| `usage` | on | Shows the usage figures and warns before the prompt cache expires. Off: neither. |

Both guards step aside for one turn when the prompt carries `#main-ok` as a word of its own; the strip then
says `guards off this turn`. With both guards off the plugin refuses nothing and changes no tool call.

With `editLock` on, the plugin also asks for the reviewer to run in the foreground when it was started in the
background; a session that ignores that is what the lock is for.

Neither guard covers an edit made through Bash.

## The autorun watchdog

When `simo-dev:autorun-task-intake` drives the session and the session then sits idle for 65 minutes (or
until a used-up usage limit resets, whichever is later), the plugin submits one prompt that re-enters the
skill. It stops as soon as you type a message or press escape, and starts again when the skill next runs.

## What it needs

- `git` on the PATH.
- simo-dev installed, for everything beyond git. The plugin runs four of its scripts with a `python3` that is
  3.10 or newer (it asks the one in `/opt/homebrew/bin`, the one in `/usr/local/bin` and the one on the PATH,
  in that order, and takes the first recent enough), each for at most 3 seconds, and reads nothing of
  simo-dev's state itself. With no recent `python3` the strip shows little more than what git says, and the
  three are asked again two minutes later:
  - `lib/detect_remote.py`: which forge the repo is on
  - `lib/derive_ticket_key.py`: the ticket of the branch, with simo-dev's own override and no-tracker rules
  - `lib/tracker_config.py get <PREFIX> browse_url`: where a ticket's page is
  - `lib/autorun_state.py status`: whether autorun is active
  
  They are looked up in `<config dir>/local-marketplace/simo-dev/lib`, then in the highest cached version
  under `<config dir>/plugins/cache/*/simo-dev/`. The config dir is `CLAUDE_CONFIG_DIR`, else `~/.claude`.
  Without simo-dev the strip still shows the tree, the branch, the step and the background tasks; the
  ticket link, the merge requests and the autorun mark are left out.
- `glab` (GitLab) or `gh` (GitHub), logged in, for the merge and pull requests. Other forges show none.

## Do not load it next to another strip built on the same logic

A second plugin that tracks the same things draws a second strip, each one with a guard switched on answers
the same tool call (two refusals for one edit), and each one runs its own autorun watchdog (two resume
prompts for one idle session). Load one of them.

## Developing

From this folder:

```bash
claude plugin validate .
```

```bash
claude plugin test .
```

Neither type-checks. Once the engine has loaded the plugin from this folder it writes its types to
`.claude-plugin/types/`, and `tsc -p .` checks the hooks and the tests.

Layout: `hooks/logic.ts` holds the pure rules, `hooks/usage.ts` those of the usage figures, `hooks/plan.ts` those of the task list, `hooks/view.tsx` turns the state into rows, and
`hooks/register.tsx` holds every hook and every call on the engine.
