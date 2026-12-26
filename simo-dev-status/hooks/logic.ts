import type { PluginOptions, SessionMessage } from 'claude-code'

import type { BgTask, Forge, GitState, MergeRequest, MrCache, Options, Place, SeenBranch, UsedLimit } from '../types'

/** The manifest's options: a value that is not a boolean reads as the option's default. */
export const optionsFrom = (options: PluginOptions): Options => ({
  editLock: options.editLock !== false,
  worktreeGuard: options.worktreeGuard === true,
  usage: options.usage !== false,
})

/**
 * Reads `git status --porcelain=v2 --branch`: every line that is not a `# ` header is one changed or
 * untracked entry.
 */
export function readGitState(stdout: string): GitState {
  const state: GitState = { branch: null, detachedAt: null, changed: 0, ahead: 0, behind: 0 }
  let commit = ''
  for (const line of stdout.split('\n')) {
    if (line === '') continue
    if (!line.startsWith('# ')) {
      state.changed += 1
      continue
    }
    const [, name = '', ...rest] = line.split(' ')
    const value = rest.join(' ')
    if (name === 'branch.oid') commit = value
    if (name === 'branch.head' && value !== '(detached)') state.branch = value
    if (name === 'branch.ab') {
      const [plus = '', minus = ''] = rest
      state.ahead = Number.parseInt(plus.replace('+', ''), 10) || 0
      state.behind = Number.parseInt(minus.replace('-', ''), 10) || 0
    }
  }
  // `(initial)` before the first commit is not one.
  if (state.branch === null && /^[0-9a-f]{7,}$/.test(commit)) state.detachedAt = commit.slice(0, 7)

  return state
}

/** The tracker prefix of a ticket key (`ABC` of `ABC-12`); null for text that is not `<prefix>-<digits>`. */
export const ticketPrefixOf = (key: string): string | null => /^([A-Za-z][A-Za-z0-9]*)-\d+$/.exec(key)?.[1] ?? null

/**
 * The page of ticket `key` from a `browse_url` template (`{key}`, `{number}`, `{repo_url}`); null for an empty
 * template, or one that needs a repo URL there is not.
 */
export function ticketUrlFrom(template: string, key: string, repoUrl: string | null): string | null {
  const text = template.trim()
  if (text === '' || (text.includes('{repo_url}') && repoUrl === null)) return null
  const number = key.slice(key.lastIndexOf('-') + 1)

  return text.replaceAll('{key}', key).replaceAll('{number}', number).replaceAll('{repo_url}', repoUrl ?? '')
}

/**
 * The line simo-dev's `detect_remote.py` prints (`FORGE=…  SLUG=…  API_HOST=…`): the forge when it is one this
 * plugin lists merge requests of, and the repo's web URL on GitLab and GitHub.
 */
export function remoteFrom(stdout: string): { forge: Forge | null; repoUrl: string | null } {
  const found = /FORGE=(\S+)\s+SLUG=(\S+)\s+API_HOST=(\S+)/.exec(stdout)
  const forge = found?.[1] === 'gitlab' || found?.[1] === 'github' ? found[1] : null

  return { forge, repoUrl: forge === null || found === null ? null : `https://${found[3]}/${found[2]}` }
}

const versionParts = (name: string) => name.split('.').map(Number)

const versionOrder = (a: string, b: string): number => {
  const [left, right] = [versionParts(a), versionParts(b)]
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    const diff = (left[i] ?? 0) - (right[i] ?? 0)
    if (diff !== 0) return diff
  }

  return 0
}

/**
 * A plugin's cached version folders, the one to try first leading: dotted numbers by value (`0.1.10` before
 * `0.1.9`), then any other name (a commit id), which says nothing of its age.
 */
export function newestFirst(names: readonly string[]): string[] {
  const isVersion = (name: string) => /^\d+(\.\d+)*$/.test(name)

  return [...names.filter(isVersion).sort(versionOrder).reverse(), ...names.filter(name => !isVersion(name)).sort()]
}

/** Where simo-dev's `lib/` may be, best first: its source folder, then its cached versions under each marketplace. */
export const simoSourceLib = (configDir: string) => `${configDir}/local-marketplace/simo-dev/lib`

export const pluginCache = (configDir: string) => `${configDir}/plugins/cache`

/** How long something has been going on, for a row of the strip: `<1m`, `4m`, `1h 5m`. */
export function elapsed(ms: number): string {
  const minutes = Math.floor(ms / 60_000)
  if (minutes < 1) return '<1m'

  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`
}

export const MR_TTL = 2 * 60_000
const MR_MAX = 3
// Entries asked of the forge: enough to find the open ones among merged or closed ones.
export const MR_ASK = 10
// Branches of the repo asked of the forge per refresh: the current one and the latest others seen.
const MR_BRANCHES = 4
// MRs drawn in all, the current branch's first.
const MR_TOTAL = 4
// Branches remembered per session, across repos.
const SEEN_MAX = 12

function mrOf(forge: Forge, entry: unknown): MergeRequest | null {
  if (entry === null || typeof entry !== 'object') return null
  const fields = entry as Record<string, unknown>
  const id = forge === 'gitlab' ? fields.iid : fields.number
  const url = forge === 'gitlab' ? fields.web_url : fields.url
  const raw = typeof fields.state === 'string' ? fields.state.toLowerCase() : ''
  const isDraft = (forge === 'gitlab' ? fields.draft : fields.isDraft) === true
  if (typeof id !== 'number' || typeof url !== 'string') return null
  const state: MergeRequest['state'] | null =
    raw === 'opened' || raw === 'open' ? (isDraft ? 'draft' : 'open') : raw === 'merged' ? 'merged' : raw === 'closed' ? 'closed' : null
  if (state === null) return null

  return { ref: `${forge === 'gitlab' ? '!' : '#'}${id}`, url, state }
}

/**
 * What to show of `glab mr list -F json` / `gh pr list --json number,url,state,isDraft` (newest first):
 * every open or draft MR, up to MR_MAX, else the newest one alone; none when the output is not that list.
 */
export function mrsOf(forge: Forge, stdout: string): MergeRequest[] {
  const all = allMrsOf(forge, stdout)
  const open = all.filter(mr => mr.state === 'open' || mr.state === 'draft')

  return open.length > 0 ? open.slice(0, MR_MAX) : all.slice(0, 1)
}

// The newest MR of the same output, whatever its state; null when there is none.
export const latestMrOf = (forge: Forge, stdout: string): MergeRequest | null => allMrsOf(forge, stdout)[0] ?? null

function allMrsOf(forge: Forge, stdout: string): MergeRequest[] {
  let list: unknown
  try {
    list = JSON.parse(stdout)
  } catch {
    return []
  }
  if (!Array.isArray(list)) return []

  return list.map(entry => mrOf(forge, entry)).filter((mr): mr is MergeRequest => mr !== null)
}

// `branch` moved to the front of the branches seen; no branch (a detached HEAD) leaves them as they are.
export function rememberBranch(seen: readonly SeenBranch[], root: string, branch: string | null): SeenBranch[] {
  if (branch === null) return [...seen]

  return [{ root, branch }, ...seen.filter(one => !(one.root === root && one.branch === branch))].slice(0, SEEN_MAX)
}

// The branches of `root` to ask the forge about, most recent first.
export const branchesToAsk = (seen: readonly SeenBranch[], root: string): string[] =>
  seen.filter(one => one.root === root).slice(0, MR_BRANCHES).map(one => one.branch)

/**
 * The MRs to draw for `place`: the current branch's (`found`), then the newest MR of each other branch seen in the
 * same repo, most recent first, MR_TOTAL in all. Only entries keyed by the place's root count, so an answer that
 * lands for another repo shows nothing here.
 */
export function shownMrsOf(place: Place | null, seen: readonly SeenBranch[], cache: Record<string, MrCache>): MergeRequest[] {
  if (place === null) return []
  const shown: MergeRequest[] = []
  const add = (mr: MergeRequest | null | undefined) => {
    if (mr && shown.length < MR_TOTAL && !shown.some(one => one.url === mr.url)) shown.push(mr)
  }
  const current = place.branch
  if (current !== null) cache[`${place.root}@${current}`]?.found.forEach(add)
  for (const branch of branchesToAsk(seen, place.root)) {
    if (branch !== current) add(cache[`${place.root}@${branch}`]?.latest)
  }

  return shown
}

export const MR_STATE_LABEL: Record<MergeRequest['state'], { text: string; color: string }> = {
  open: { text: 'open', color: 'green' },
  draft: { text: 'draft', color: 'yellow' },
  merged: { text: 'merged', color: 'magenta' },
  closed: { text: 'closed', color: 'red' },
}

// A task tree is `<main>/.worktrees/<name>`, or a desktop-app one at `<main>/.claude/worktrees/<name>`
// (followed only with DESKTOP_MARKER, checked by the caller). The name stops at shell punctuation
// too: `(cd /r/.worktrees/foo; make)` names `foo`.
const WORKTREE_RE = /(\/[^\s"'`]*\/(?:\.worktrees|\.claude\/worktrees)\/[^/\s"'`;&|()<>,]+)/

export const worktreeIn = (text: string) => WORKTREE_RE.exec(text)?.[1] ?? null

/** Whether `path` is a task tree: `<main>/.worktrees/<name>` or `<main>/.claude/worktrees/<name>`. */
export const isTaskTree = (path: string) => /\/(?:\.worktrees|\.claude\/worktrees)\/[^/]+$/.test(path)

/** The empty file the desktop app leaves in the per-worktree git dir of a tree it created. */
export const DESKTOP_MARKER = 'claude-desktop-worktree'

export const isDesktopTree = (path: string) => /\/\.claude\/worktrees\/[^/]+$/.test(path)

// The skills the simo-dev plugin ships as of 2026-12-26, for a skill name reported without its
// plugin prefix. A skill added later is read only in its `simo-dev:` form until listed here.
const SIMO_SKILLS = ['autorun-task-intake', 'azure-boards', 'debug', 'github-issues', 'grill-me', 'guide', 'spawn-task', 'task-intake']

/** The slash command a `turn.start` text was expanded from (`simo-dev:guide`), or null for a plain prompt. */
export const commandIn = (text: string) => /<command-name>\/([^<\s]+)<\/command-name>/.exec(text)?.[1] ?? null

/** The flow step a skill name stands for, or null when it is not a simo-dev skill. */
export function simoStep(skill: string): string | null {
  if (skill.startsWith('simo-dev:')) return skill.slice('simo-dev:'.length)

  return !skill.includes(':') && SIMO_SKILLS.includes(skill) ? skill : null
}

/** The step once a simo-dev skill started: its name, but autorun-task-intake drives task-intake and leaves it in its phase. */
export const stepOf = (skill: string, step: string | null) => (skill === 'autorun-task-intake' && step?.startsWith('task-intake/') === true ? step : skill)

const escapeRe = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/**
 * The arguments of each run of one of simo-dev's scripts in a Bash command, up to the next separator: the script run by
 * python at the start of a command, i.e. of the text or after a newline or ; & |, blanks allowed before it. The path may be
 * quoted, with spaces inside the quotes. A separator inside a quoted mention still matches: no shell parsing here.
 */
function scriptRuns(command: string, script: string): string[] {
  if (!command.includes(script)) return []
  const run = new RegExp(`(?:^|[\\n;&|])\\s*(?:\\S*\\/)?python3?(?:\\s+-\\S+)*\\s+(?:"[^"\\n]*|'[^'\\n]*|\\S*)${escapeRe(script)}["']?\\s+([^\\n;&|]*)`, 'g')

  return [...command.replaceAll('\\\n', ' ').matchAll(run)].map(([, args = '']) => args)
}

/**
 * The step once a Bash command ran: simo-dev:task-intake records each phase it enters as a `step_start` of
 * `simo-dev:task-intake/<phase>`, and closing the task ends the phase. Any other command leaves it as it was.
 */
export function stepAfter(command: string, step: string | null): string | null {
  let now = step
  for (const args of scriptRuns(command, 'flow_telemetry.py')) {
    if (/^close\b/.test(args)) now = now?.split('/')[0] ?? null
    else if (/^event\b.*--type[ =]step_start\b/.test(args)) now = /\bskill=["']?simo-dev:([\w-]+\/[\w-]+)/.exec(args)?.[1] ?? now
  }

  return now
}

/**
 * The step a transcript ends in: its newest simo-dev skill (a typed `/simo-dev:<name>`, or an answered Skill call with
 * no error) and the phase entered since, read as `turn.start` and `tool.call` read them, except that a refused Bash call
 * counts here: the transcript does not tell it from a failed one. `stored`: the step before the transcript starts, as a
 * compaction drops the calls that set it.
 */
export function lastStepIn(messages: readonly SessionMessage[], stored: string | null = null): string | null {
  let step = stored
  for (const message of messages) {
    if (message.role === 'user') {
      const command = commandIn(message.text)
      const skill = command === null ? null : simoStep(command)
      if (skill !== null) step = stepOf(skill, step)
      continue
    }
    for (const { tool, input, text, isError } of message.toolUses) {
      if (text === undefined) continue
      const skill = tool === 'Skill' && typeof input.skill === 'string' && isError !== true ? simoStep(input.skill) : null
      if (skill !== null) step = stepOf(skill, step)
      if (tool === 'Bash' && typeof input.command === 'string') step = stepAfter(input.command, step)
    }
  }

  return step
}

/** Typed in a prompt, turns the worktree guard off until that turn completes. */
export const MAIN_OK = '#main-ok'

// After a space, the start, or a tag's `>` (a slash command's first argument).
const MAIN_OK_RE = new RegExp(`(^|[\\s>])${escapeRe(MAIN_OK)}(?![\\w-])`)

export const hasMainOk = (text: string) => MAIN_OK_RE.test(text)

export const isInside = (path: string, dir: string) => path === dir || path.startsWith(`${dir}/`)

/**
 * The worktree path standing for `real` when `real` is in the main checkout but not under its
 * `.worktrees/` or `.claude/worktrees/` (a task tree, this one included, is not the main checkout) or its
 * shared `.git/`; null otherwise.
 */
export function worktreeTwin(real: string, main: string, worktree: string): string | null {
  const trees = [`${main}/.worktrees`, `${main}/.claude/worktrees`, `${main}/.git`]
  if (!isInside(real, main) || trees.some(dir => isInside(real, dir))) return null

  return `${worktree}${real.slice(main.length)}`
}

// `git worktree …` names its paths itself; the cwd only picks the repo.
const WORKTREE_VERBS = ['add', 'list', 'move', 'prune', 'remove']
// Words that may open a segment before the command itself.
const LEADERS = ['!', '{', 'command', 'do', 'elif', 'else', 'env', 'exec', 'if', 'nohup', 'sudo', 'then', 'time', 'timeout', 'until', 'while']

// A heredoc: its body is text, the rest of its opening line is still code.
const HEREDOC = /<<-?\s*['"]?(\w+)['"]?([^\n]*)\n[\s\S]*?\n\s*\1(?=\n|$)/g

/** Splits `git …` words into its global options (before the subcommand) and the rest. */
function gitArgs(words: string[]): { options: string[]; rest: string[] } {
  let i = 1
  while (i < words.length && (words[i] ?? '').startsWith('-')) {
    i += words[i] === '-C' || words[i] === '-c' ? 2 : 1
  }

  return { options: words.slice(1, Math.min(i, words.length)), rest: words.slice(i) }
}

/**
 * Whether a shell command runs `git` without a global `-C`, the form that answers about whatever
 * the cwd is. Left alone: a command whose first step cds into the worktree; any command carrying
 * `git rev-parse … --show-toplevel` (a command that names the tree it read that way is checking
 * the cwd on purpose); `git worktree` management; and `git` inside
 * single-quoted text, double-quoted text with no command substitution, or a heredoc body.
 */
export function bareGit(command: string, worktree: string): boolean {
  if (new RegExp(`^\\s*cd\\s+["']?${escapeRe(worktree)}(["'/\\s;&|)]|$)`).test(command) && !cdsElsewhere(command, worktree)) return false
  if (/\bgit\s+rev-parse\b[^;&|\n]*--show-toplevel/.test(command)) return false
  const code = command
    .replace(HEREDOC, (_all: string, _tag: string, rest: string) => rest)
    // Quoted text collapses to a placeholder; an empty one stays `""`, so `-C ""` is still seen as empty.
    .replace(/'[^']*'|"(?:[^"\\$`]|\\.|\$(?!\())*"/g, quoted => (quoted.length === 2 ? '""' : '"q"'))
    .replace(/\$\(|`/g, ';')

  return code
    .split(/&&|\|\||[;|\n()]/)
    .map(segment => {
      const words = segment.trim().split(/\s+/)
      while (words.length > 0 && (LEADERS.includes(words[0] ?? '') || /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[0] ?? ''))) {
        // `timeout` takes its options and a duration before the command.
        if (words.shift() === 'timeout') while (/^(-|\d)/.test(words[0] ?? '')) words.shift()
      }

      return words
    })
    .some(words => {
      if (words[0] !== 'git') return false
      const { options, rest } = gitArgs(words)

      // `-C ""` (an unset variable substituted) answers about the cwd too.
      const isScoped = options.some((word, i) => word === '-C' && options[i + 1] !== undefined && options[i + 1] !== '""')

      return !isScoped && !(rest[0] === 'worktree' && WORKTREE_VERBS.includes(rest[1] ?? ''))
    })
}

/**
 * Whether a shell command moves anywhere other than into the worktree (`cd`, `cd ..`, `cd /other`,
 * `chdir`, `pushd`, `popd`). Fail-closed by design: quoting, escapes, comments and heredocs are not parsed
 * (every regex attempt let one form hide a later cd), so a cd mentioned in text counts too, and so
 * does a target holding an expansion.
 */
export function cdsElsewhere(command: string, worktree: string): boolean {
  // A line continuation goes first: the shell drops the backslash and the newline together.
  const text = command.replace(/\\\n/g, '').replace(/['"\\]/g, '')
  const tokens = /(?:^|(?<=[;&|(){}!`\s]))(?:cd|chdir|pushd|popd)(?=$|[\s;&|)`<>])([^;&|)`\n]*)/g

  return [...text.matchAll(tokens)].some(found => {
    const words = (found[1] ?? '').trim().split(/\s+/).filter(Boolean)
    const target = words[0] ?? ''

    // More than one word (zsh's `cd OLD NEW`, a spaced path, a redirect) is not read: it counts as
    // leaving. So does a `..` segment, and any character outside a plain path (an expansion, a glued
    // redirect, a glob or zsh qualifier, a brace group): what it resolves to is only known when run.
    return words.length > 1 || !isInside(target, worktree) || /(^|\/)\.\.(\/|$)/.test(target) || !/^[\w./@+,=-]+$/.test(target)
  })
}

/**
 * Where an absolute path lands: its own real path when it exists, else its nearest existing
 * ancestor's plus the rest (a Write may create the file and its folders). `realPath` answers
 * undefined for a missing path and null for one that exists but does not resolve.
 */
export async function landingOf(path: string, realPath: (p: string) => Promise<string | null | undefined>): Promise<string | null> {
  if (!path.startsWith('/')) return null
  let head = path.replace(/\/+$/, '') || '/'
  let tail = ''
  for (;;) {
    const found = await realPath(head)
    if (found !== undefined) return found === null ? null : `${found.replace(/\/$/, '')}${tail}`
    if (head === '/') return null
    const cut = head.lastIndexOf('/')
    tail = `${head.slice(cut)}${tail}`
    head = head.slice(0, cut) || '/'
  }
}

/** A finished task stays listed this long. */
export const BG_KEEP = 10 * 60_000

export const startTask = (tasks: BgTask[], task: BgTask): BgTask[] => [...tasks.filter(t => t.id !== task.id), task]

/** How a task ended. A stopped one (by the user, by Claude, or with its session) did not fail: it leaves the list. */
export type TaskEnd = 'done' | 'failed' | 'stopped'

export const endTask = (tasks: BgTask[], id: string, end: TaskEnd, at: number): BgTask[] =>
  end === 'stopped' ? tasks.filter(t => t.id !== id) : tasks.map(t => (t.id === id && t.status === 'running' ? { ...t, status: end, endedAt: at } : t))

/** At a Stop: a running task missing from the in-flight list is done; long-finished ones are dropped. */
export const settle = (tasks: BgTask[], inflight: readonly string[], at: number): BgTask[] =>
  shownTasks(tasks, at).map(t => (t.status === 'running' && !inflight.includes(t.id) ? { ...t, status: 'done' as const, endedAt: at } : t))

export const shownTasks = (tasks: BgTask[], at: number): BgTask[] => tasks.filter(t => t.endedAt === null || at - t.endedAt < BG_KEEP)

/** The id a backgrounded call reports: Bash's `backgroundTaskId`, an async Agent's `agentId`. */
export function bgIdOf(result: unknown): string | null {
  if (typeof result !== 'object' || result === null) return null
  const fields = result as { backgroundTaskId?: unknown; status?: unknown; agentId?: unknown }
  if (typeof fields.backgroundTaskId === 'string') return fields.backgroundTaskId

  return fields.status === 'async_launched' && typeof fields.agentId === 'string' ? fields.agentId : null
}

const NOTIFIED_END: Record<string, TaskEnd> = { completed: 'done', killed: 'stopped', stopped: 'stopped' }

/**
 * The tasks the background-task notifications in a prompt report on (`<task-id>`, `<status>`; several
 * can arrive together), none for any other text. `completed` reads as done, `killed` and `stopped` (cut when
 * its session ended) as stopped, any other ending as failed.
 */
export function notifiedTasks(text: string): { id: string; status: TaskEnd }[] {
  if (!text.trimStart().startsWith('<task-notification>')) return []

  return [...text.matchAll(/<task-notification>([\s\S]*?)<\/task-notification>/g)].flatMap(block => {
    const body = block[1] ?? ''
    const id = /<task-id>([^<]+)<\/task-id>/.exec(body)?.[1]
    const status = /<status>([^<]+)<\/status>/.exec(body)?.[1]

    return id === undefined || status === undefined ? [] : [{ id, status: NOTIFIED_END[status] ?? 'failed' }]
  })
}

/** A background reviewer's lock lapses after this long: a lost notification must not hold edits forever. */
const REVIEW_MAX = 30 * 60_000

/** The reviewer run holding the edit lock at `at`: still running, and started less than REVIEW_MAX ago. */
export const activeReview = (tasks: readonly BgTask[], at: number) =>
  tasks.find(task => task.isReview === true && task.status === 'running' && at - task.startedAt < REVIEW_MAX)

export const taskLabel = (text: string) => {
  const one = text.trim().split('\n')[0] ?? ''

  return one.length > 40 ? `${one.slice(0, 39)}…` : one
}

export const TASK_ICON: Record<BgTask['status'], string> = { running: '⟳', done: '✓', failed: '✗' }

/**
 * Whether a Bash command runs simo-dev's `autorun_state.py arm`: the skill taking over without a Skill call. A quoted
 * mention can pass for one: the `status` check before any resume gates that case.
 */
export const armsAutorun = (command: string) => scriptRuns(command, 'autorun_state.py').some(args => /^arm\b/.test(args))

// Above the 1800-3600 s ScheduleWakeup simo-dev:autorun-task-intake arms: the watchdog fires only when no wakeup came.
export const AUTORUN_IDLE_MS = 65 * 60_000
const AUTORUN_RESET_GRACE_MS = 60_000

/** When a usage limit resets, in milliseconds; NaN when the engine does not say. */
export const resetAt = (limit: UsedLimit) => (limit.resetsAt === undefined ? Number.NaN : Date.parse(limit.resetsAt))

// When an idle autorun session is due a resume: 65 min after its last main turn, or a minute after a used-up
// usage limit resets, whichever is later. No `now` here: a tick can land on the reset itself, and a limit
// can still read 100% just after it; a reset long past loses to the idle rule anyway.
export function autorunResumeAt(idleSince: number, limits: readonly UsedLimit[]): { at: number; isLimit: boolean } {
  let at = idleSince + AUTORUN_IDLE_MS
  let isLimit = false
  for (const limit of limits) {
    const resets = resetAt(limit)
    if (limit.percentUsed >= 100 && Number.isFinite(resets) && resets + AUTORUN_RESET_GRACE_MS > at) {
      at = resets + AUTORUN_RESET_GRACE_MS
      isLimit = true
    }
  }

  return { at, isLimit }
}
