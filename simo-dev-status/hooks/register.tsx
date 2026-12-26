// simo-dev-status: a strip above the prompt for the simo-dev flow, and two optional guards.
// The ticket link, the merge requests and the autorun state are asked of simo-dev's own scripts: without simo-dev
// installed they stay empty and the rest still draws.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, ProcessRunInit, Register, SessionMeasureInput, Timer, ToolCallInput, TurnUsage } from 'claude-code'

import type { Forge, MainCheckout, MrCache, Place } from '../types'
import {
  activeReview,
  armsAutorun,
  autorunResumeAt,
  bareGit,
  bgIdOf,
  branchesToAsk,
  cdsElsewhere,
  commandIn,
  endTask,
  hasMainOk,
  isDesktopTree,
  isInside,
  isTaskTree,
  landingOf,
  lastStepIn,
  latestMrOf,
  mrsOf,
  newestFirst,
  notifiedTasks,
  optionsFrom,
  pluginCache,
  readGitState,
  rememberBranch,
  remoteFrom,
  settle,
  shownMrsOf,
  shownTasks,
  simoSourceLib,
  simoStep,
  startTask,
  stepAfter,
  stepOf,
  taskLabel,
  ticketPrefixOf,
  ticketUrlFrom,
  worktreeIn,
  worktreeTwin,
  AUTORUN_IDLE_MS,
  DESKTOP_MARKER,
  MAIN_OK,
  MR_ASK,
  MR_TTL,
} from './logic'
import { CACHE_LEAD_MS, forgetConversation, hitShare, nextFills, readingOf, usageFigures } from './usage'
import { NO_PLAN, planAfter, planIn, planText } from './plan'
import { strip } from './view'

const place = atom({ plugin: 'simo-dev-status', key: 'place' } as const, null)
const mrs = atom({ plugin: 'simo-dev-status', key: 'mrs' } as const, {})
const seenBranches = atom({ plugin: 'simo-dev-status', key: 'seenBranches' } as const, [])
const clock = atom({ plugin: 'simo-dev-status', key: 'clock' } as const, 0)
const isAutorun = atom({ plugin: 'simo-dev-status', key: 'isAutorun' } as const, false)
const worktree = atom({ plugin: 'simo-dev-status', key: 'worktree' } as const, null)
const step = atom({ plugin: 'simo-dev-status', key: 'step' } as const, null)
const plan = atom({ plugin: 'simo-dev-status', key: 'plan' } as const, NO_PLAN)
const mainCheckout = atom({ plugin: 'simo-dev-status', key: 'mainCheckout' } as const, null)
const isGuardOff = atom({ plugin: 'simo-dev-status', key: 'isGuardOff' } as const, false)
const bgTasks = atom({ plugin: 'simo-dev-status', key: 'bgTasks' } as const, [])
const isAutorunDriver = atom({ plugin: 'simo-dev-status', key: 'isAutorunDriver' } as const, false)
const openTurns = atom({ plugin: 'simo-dev-status', key: 'openTurns' } as const, [])
const idleSince = atom({ plugin: 'simo-dev-status', key: 'idleSince' } as const, null)
const resumePendingSince = atom({ plugin: 'simo-dev-status', key: 'resumePendingSince' } as const, null)
const resumeTurnId = atom({ plugin: 'simo-dev-status', key: 'resumeTurnId' } as const, null)
const resumeErrors = atom({ plugin: 'simo-dev-status', key: 'resumeErrors' } as const, 0)
const usage = atom({ plugin: 'simo-dev-status', key: 'usage' } as const, null)
const cacheWarnedFor = atom({ plugin: 'simo-dev-status', key: 'cacheWarnedFor' } as const, null)

// glab, gh and a recent python3 may live where the desktop app's PATH does not reach: these folders are tried
// before the bare name.
const CLI_DIRS = ['/opt/homebrew/bin/', '/usr/local/bin/']
// simo-dev's scripts answer in well under a second; this path delays the events that wait for the refresh, and
// detect_remote.py may ask ssh about a host alias.
const SIMO_TIMEOUT_MS = 3_000
// simo-dev:code-reviewer's "For the caller" rule: the reviewer's findings describe the tree it read, so an edit
// made while it runs in the background goes unreviewed.
const REVIEWER = 'simo-dev:code-reviewer'
// The strip polls git in the background while sessions and subagents work in the same checkout: git
// (and the git the simo-dev scripts run) must not take index.lock just to refresh the index.
const NO_LOCKS: ProcessRunInit = { env: { GIT_OPTIONAL_LOCKS: '0' } }

// Where glab or gh was found in CLI_DIRS, for the life of the module: an installed tool does not move. One not
// found there goes by its bare name and is looked for again next time, so one installed mid-session is seen.
const tools = new Map<string, string>()

async function toolPath($: EngineInterface, name: string): Promise<string> {
  const known = tools.get(name)
  if (known !== undefined) return known
  for (const dir of CLI_DIRS) {
    if (await $.fs.exists(`${dir}${name}`).catch(() => false)) {
      tools.set(name, `${dir}${name}`)
      return `${dir}${name}`
    }
  }

  return name
}

// simo-dev's scripts need python 3.10. The system's own can be older while a newer one sits in CLI_DIRS, or the
// other way round, so each candidate is asked its version: the first recent enough runs the scripts; null when
// none is, or none answered in time.
const PYTHON_IS_RECENT = 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'

async function findPython($: EngineInterface): Promise<string | null> {
  for (const candidate of [...CLI_DIRS.map(dir => `${dir}python3`), 'python3']) {
    const ran = await $.process.run([candidate, '-c', PYTHON_IS_RECENT], { ...NO_LOCKS, timeoutMs: SIMO_TIMEOUT_MS }).catch(() => null)
    if (ran?.exitCode === 0) return candidate
  }

  return null
}

// One lookup shared by whoever asks: the refresh runs several scripts at once. A python found stays for the life
// of the module. A lookup that found none is tried again after MR_TTL, and until then the PATH's runs the scripts.
let python: { path: Promise<string | null>; at: number } | undefined

async function pythonPath($: EngineInterface): Promise<string> {
  const at = await $.clock.now()
  const known = python
  if (known !== undefined) {
    const path = await known.path
    if (path !== null) return path
    if (at - known.at < MR_TTL) return 'python3'
    if (python === known) python = undefined
  }
  python ??= { path: findPython($), at }

  return (await python.path) ?? 'python3'
}

// stdout of a git call in `dir`; null when it could not run or failed.
async function git($: EngineInterface, dir: string, args: string[]): Promise<string | null> {
  const ran = await $.process.run(['git', '-C', dir, ...args], NO_LOCKS).catch(() => null)

  return ran !== null && ran.exitCode === 0 ? ran.stdout : null
}

// simo-dev's `lib/`: its source folder when the machine has one, else its highest cached version, whichever
// marketplace holds it. Looked up at each refresh: a cached version can be cleaned up mid-session. Null: not installed.
async function simoLib($: EngineInterface): Promise<string | null> {
  const home = await $.env.get('HOME')
  const config = (await $.env.get('CLAUDE_CONFIG_DIR')) ?? (home === undefined ? undefined : `${home}/.claude`)
  if (config === undefined) return null
  const source = simoSourceLib(config)
  if (await $.fs.exists(source).catch(() => false)) return source
  const cache = pluginCache(config)
  const byVersion = new Map<string, string>()
  for (const market of await $.fs.list(cache).catch(() => [])) {
    const versions = `${cache}/${market.name}/simo-dev`
    for (const version of await $.fs.list(versions).catch(() => [])) {
      if (!byVersion.has(version.name)) byVersion.set(version.name, `${versions}/${version.name}/lib`)
    }
  }
  // A version being cleaned up can be a folder with no `lib/` left: the next one down is used.
  for (const version of newestFirst([...byVersion.keys()])) {
    const lib = byVersion.get(version)
    if (lib !== undefined && (await $.fs.exists(lib).catch(() => false))) return lib
  }

  return null
}

// stdout of one of the scripts in `lib` (simoLib's answer); null when simo-dev is not there, or the script failed.
async function runSimo($: EngineInterface, lib: string | null, script: string, args: string[]): Promise<string | null> {
  if (lib === null) return null
  const ran = await $.process.run([await pythonPath($), `${lib}/${script}`, ...args], { ...NO_LOCKS, timeoutMs: SIMO_TIMEOUT_MS }).catch(() => null)

  return ran !== null && ran.exitCode === 0 ? ran.stdout : null
}

// The followed folder and its git toplevel (null outside a repo): the worktree last named in a tool input, while
// it is still a work tree; else the session folder.
async function workTree($: EngineInterface): Promise<{ cwd: string; top: string | null }> {
  const remembered = await read($, worktree)
  if (remembered !== null) {
    const top = await git($, remembered, ['rev-parse', '--show-toplevel'])
    if (top !== null) return { cwd: remembered, top: top.trim() }
    await update($, worktree, () => null)
  }
  const cwd = await $.session.cwd()

  return { cwd, top: (await git($, cwd, ['rev-parse', '--show-toplevel']))?.trim() ?? null }
}

type Remote = ReturnType<typeof remoteFrom>

// What simo-dev says of a repo's origin, kept per root for the life of the module: an origin does not move, and
// the script may ask ssh for the host behind an alias. A lookup that failed is asked again after MR_TTL.
const remotes = new Map<string, { found: Remote; retryAt: number | null }>()

async function remoteOf($: EngineInterface, lib: string | null, root: string, at: number): Promise<Remote> {
  const known = remotes.get(root)
  if (known !== undefined && (known.retryAt === null || at < known.retryAt)) return known.found
  const answer = await runSimo($, lib, 'detect_remote.py', [root])
  const found = remoteFrom(answer ?? '')
  remotes.set(root, { found, retryAt: answer === null ? at + MR_TTL : null })

  return found
}

type Ticket = { ticket: string | null; ticketUrl: string | null }

// The ticket of a branch and its page, as simo-dev derives them (its ticket-key override and no-tracker marker
// included), kept per tree and branch for MR_TTL: a browse_url set with simo-dev's tracker_config.py, or an
// override written mid-task, shows up within that time.
const tickets = new Map<string, Ticket & { at: number }>()

async function ticketOf($: EngineInterface, lib: string | null, tree: { cwd: string; branch: string }, repoUrl: string | null, at: number): Promise<Ticket> {
  const key = `${tree.cwd}@${tree.branch}`
  const known = tickets.get(key)
  if (known !== undefined && at - known.at < MR_TTL) return known
  const derived = (await runSimo($, lib, 'derive_ticket_key.py', [tree.branch, '--cwd', tree.cwd]))?.trim()
  // An override file can hold any text: only `<prefix>-<digits>` names a ticket of a tracker.
  const prefix = derived === undefined ? null : ticketPrefixOf(derived)
  const template = prefix === null ? '' : await runSimo($, lib, 'tracker_config.py', ['get', prefix, 'browse_url'])
  // A script that failed or ran out of time says nothing: what was known stays, and is kept for MR_TTL like an
  // answer, as for the remote, so a script that keeps failing is not run at every refresh.
  if (derived === undefined || template === null) {
    const kept = { ticket: known?.ticket ?? null, ticketUrl: known?.ticketUrl ?? null, at }
    tickets.set(key, kept)

    return kept
  }
  const ticket = prefix === null ? null : derived
  const found = { ticket, ticketUrl: ticket === null ? null : ticketUrlFrom(template, ticket, repoUrl), at }
  tickets.set(key, found)

  return found
}

// Where the session works, and what simo-dev says of that tree: its forge, its ticket, whether autorun drives it.
async function followPlace($: EngineInterface) {
  const { cwd, top: root } = await workTree($)
  const folderOf = (path: string) => path.split('/').filter(Boolean).pop() ?? path
  if (root === null) {
    const outside: Place = { root: cwd, folder: folderOf(cwd), repo: null, isRepo: false, ...readGitState(''), ticket: null, ticketUrl: null }
    await update($, place, () => outside)
    await update($, isAutorun, () => false)
    return
  }
  // A task worktree is named after the task; the repo owning it says which project it belongs to. Keyed by `cwd`
  // (the followed tree as the guard names it), so both share one cache entry even when git's canonical toplevel
  // differs from the typed path (`/tmp` → `/private/tmp`); a session folder below a task tree's root goes by its toplevel.
  const tree = isTaskTree(cwd) ? cwd : root
  const main = isTaskTree(tree) ? await mainCheckoutOf($, tree) : null
  const repo = typeof main === 'string' && main !== root ? folderOf(main) : null
  const lib = await simoLib($)
  const at = await $.clock.now()
  const [status, remote, autorun] = await Promise.all([
    git($, cwd, ['status', '--porcelain=v2', '--branch']),
    remoteOf($, lib, root, at),
    runSimo($, lib, 'autorun_state.py', ['status', '--repo', root]),
  ])
  const state = readGitState(status ?? '')
  const ticket: Ticket = state.branch === null ? { ticket: null, ticketUrl: null } : await ticketOf($, lib, { cwd, branch: state.branch }, remote.repoUrl, at)
  const found: Place = { root, folder: folderOf(root), repo, isRepo: true, ...state, ticket: ticket.ticket, ticketUrl: ticket.ticketUrl }
  await update($, place, () => found)
  // A script that failed or ran out of time says nothing: the mark stays as it was. Without simo-dev there is none.
  await update($, isAutorun, was => (autorun === null ? lib !== null && was : autorun.trim() === 'active'))
  await update($, seenBranches, seen => rememberBranch(seen, root, state.branch))
  // Detached: a forge CLI can take seconds (offline, a VPN down), and followPlace runs before session.start,
  // turn.complete and CwdChanged return. The atom write redraws the strip when the answer lands.
  if (remote.forge !== null) void refreshMr($, root, remote.forge).catch(() => undefined)
}

async function markNow($: EngineInterface) {
  const at = await $.clock.now()
  await update($, clock, () => at)
}

// What the session has used, as the engine measures it: pushed by session.measure, and read when the session starts,
// when a main turn ends and each minute, since the requests inside a long turn move the cache's expiry.
async function takeUsage($: EngineInterface, figures: Omit<SessionMeasureInput, 'changed'>) {
  await update($, usage, was => ({ fills: was?.fills ?? [], hit: was?.hit ?? null, ...readingOf(figures) }))
  await armCacheWarning($, figures.promptCache?.expiresAt)
}

// A failed read keeps the last one.
async function readUsage($: EngineInterface) {
  const figures = await $.session.usage().catch(() => null)
  if (figures !== null) await takeUsage($, figures)
}

// A main turn's end adds a sample to the context's growth, and its own cached share.
async function takeTurn($: EngineInterface, turn: TurnUsage | undefined) {
  await readUsage($)
  const hit = hitShare(turn)
  await update($, usage, was => (was === null ? null : { ...was, fills: nextFills(was.fills, was.tokens), hit: hit ?? was.hit }))
}

// One toast per expiry, CACHE_LEAD_MS before it. The timer only reads again: a request made since may have moved the expiry.
let cacheTimer: Timer | undefined

async function armCacheWarning($: EngineInterface, expiresAt: number | undefined) {
  const left = expiresAt === undefined ? 0 : expiresAt - (await $.clock.now())
  cacheTimer?.cancel()
  cacheTimer = undefined
  if (expiresAt === undefined || left <= 0) return
  if (left > CACHE_LEAD_MS) {
    cacheTimer = $.clock.after(left - CACHE_LEAD_MS, () => void readUsage($).catch(() => undefined))
    return
  }
  let isFirst = false
  await update($, cacheWarnedFor, was => {
    isFirst = was !== expiresAt
    return expiresAt
  })
  if (isFirst) $.ui.toast(left > 60_000 ? 'prompt cache expires in 2 minutes' : 'prompt cache expires in a minute')
}

const AUTORUN_MAX_ERROR_RESUMES = 3
// The watchdog's resume, submitted framed (no asUser): the model reads "The simo-dev-status plugin sent a message: …".
// The marker in the text says the same again: a plugin's submit takes no context, and one made from a timer passes
// none of this mod's hooks. simo-dev:autorun-task-intake reads it as a no-argument entry, not a user message.
const AUTORUN_RESUME_TEXT = 'simo-dev:autorun-task-intake (host watchdog re-fire, not a user message)'

// A forked or resumed session (a new process, or session.end 'resume') starts with no step and no task list: the first
// session.start or turn.start reads them back from the transcript. A module reload keeps the atoms, so the seed leaves
// alone what they hold.
let isStepSeedDue = true

async function seedStep($: EngineInterface) {
  if (!isStepSeedDue) return
  isStepSeedDue = false
  const messages = await $.session.messages().catch(() => [])
  await update($, plan, was => (was.steps.length > 0 ? was : planIn(messages)))
  if ((await read($, step)) !== null) return
  const found = lastStepIn(messages, await storedStep($))
  if (found !== null) await setStep($, found)
}

// The live step per session id, for a resume whose compaction dropped the skill call. Newest last, capped.
const STEPS = 'steps'
const STEPS_KEEP = 50

// Null when the store could not be read: a write then would wipe every other session's entry.
async function storedSteps($: EngineInterface): Promise<[string, string][] | null> {
  const failed = Symbol('failed')
  const stored: unknown = await $.store.get(STEPS).catch(() => failed)
  if (stored === failed) return null

  return Array.isArray(stored)
    ? stored.filter((pair): pair is [string, string] => Array.isArray(pair) && typeof pair[0] === 'string' && typeof pair[1] === 'string')
    : []
}

async function storedStep($: EngineInterface) {
  const id = await $.session.id().catch(() => null)

  return (await storedSteps($))?.find(([one]) => one === id)?.[1] ?? null
}

async function setStep($: EngineInterface, name: string) {
  await update($, step, () => name)
  const id = await $.session.id().catch(() => null)
  if (id === null) return
  const all = await storedSteps($)
  if (all === null) return
  const kept = all.filter(([one]) => one !== id)
  await $.store.set(STEPS, [...kept, [id, name]].slice(-STEPS_KEEP)).catch(() => undefined)
}

// Resumes an idle session simo-dev:autorun-task-intake is driving, in case the model armed no wakeup of its own. In-memory
// checks first, then session.usage (no process), git and autorun_state.py only once a resume is due. A failed
// read skips the tick; only autorun_state.py answering something other than `active` disarms.
async function autorunWatch($: EngineInterface) {
  if (!(await read($, isAutorunDriver)) || (await read($, openTurns)).length > 0) return
  const nowMs = await $.clock.now()
  const pending = await read($, resumePendingSince)
  if (pending !== null && nowMs - pending < AUTORUN_IDLE_MS) return
  const since = await read($, idleSince)
  if (since === null || nowMs < since + AUTORUN_IDLE_MS) return
  // A background subagent is work still going on: its end starts a turn of its own. A teammate is skipped, it can
  // stay running for the whole session. Background Bash has no such list.
  const agents = await $.agent.list().catch(() => null)
  if (agents === null || agents.some(agent => agent.status === 'running' && agent.type !== 'teammate')) return
  const fresh = await $.session.usage().catch(() => null)
  if (fresh === null) return
  const due = autorunResumeAt(since, fresh.rateLimits)
  if (nowMs < due.at) return
  const { top: dir } = await workTree($)
  if (dir === null) return
  const state = (await runSimo($, await simoLib($), 'autorun_state.py', ['status', '--repo', dir]))?.trim() ?? null
  if (state === null) return
  // A turn may have run while the reads above were in flight: then the answer is stale, for a disarm as for a submit.
  if ((await read($, openTurns)).length > 0 || (await read($, idleSince)) !== since) return
  if (state !== 'active') {
    await update($, isAutorunDriver, () => false)
    return
  }
  // Claim the resume in one compare-and-set: of two overlapping ticks, only the one whose write lands submits.
  // update retries fn on a version miss, so the flag holds what its last, winning run decided.
  let isClaimed = false
  await update($, resumePendingSince, current => {
    isClaimed = current === pending
    return isClaimed ? nowMs : current
  })
  if (!isClaimed) return
  const toast = due.isLimit ? 'autorun: resumed after limit reset' : `autorun: resumed after ${AUTORUN_IDLE_MS / 60_000}m idle`
  // A prompt that never entered leaves nothing pending, or the next turn would pass for the resume's; and it
  // restarts the idle count, or a hook that always drops it would get a retry every minute.
  const unclaim = async () => {
    await update($, resumePendingSince, current => (current === nowMs ? null : current))
    await update($, idleSince, current => (current === since ? nowMs : current))
  }
  // A hook can drop the prompt without rejecting: no toast then.
  void $.prompt
    .submit({ text: AUTORUN_RESUME_TEXT })
    .then(async result => {
      if (result.drop === undefined) $.ui.toast(toast)
      else await unclaim()
    })
    .catch(() => unclaim())
    .catch(() => undefined)
}

// simo-dev:autorun-task-intake running (its Skill call, a typed command, its `arm`) arms the watchdog and settles a resumed turn.
async function autorunTookOver($: EngineInterface) {
  await update($, isAutorunDriver, () => true)
  await update($, resumeTurnId, () => null)
}

// Branches (`<root>@<branch>`) the forge is being asked about: its answer can take seconds, and a second refresh
// landing meanwhile must not ask again. One ask per branch at a time also means that, within one load of the
// module, no older answer can land over a newer one.
const asking = new Set<string>()

// The MRs/PRs of the repo's branches seen in the session (most recent first), asked of the forge at most once
// per MR_TTL for each branch, all at once.
async function refreshMr($: EngineInterface, root: string, forge: Forge) {
  const branches = branchesToAsk(await read($, seenBranches), root)
  if (branches.length === 0) return
  const at = await $.clock.now()
  const cached = await read($, mrs)
  const due = branches.filter(branch => {
    const key = `${root}@${branch}`
    const one = cached[key]
    return !asking.has(key) && (one === undefined || at - one.at >= MR_TTL)
  })
  if (due.length === 0) return
  for (const branch of due) asking.add(`${root}@${branch}`)
  const bin = await toolPath($, forge === 'gitlab' ? 'glab' : 'gh')
  await Promise.all(due.map(branch => askMr($, { root, branch, forge, bin, at }).finally(() => asking.delete(`${root}@${branch}`))))
}

async function askMr($: EngineInterface, ask: { root: string; branch: string; forge: Forge; bin: string; at: number }) {
  const { root, branch, forge, bin, at } = ask
  const count = String(MR_ASK)
  const args =
    forge === 'gitlab'
      ? ['mr', 'list', '--all', '--source-branch', branch, '--order', 'created_at', '--sort', 'desc', '--per-page', count, '-F', 'json']
      : ['pr', 'list', '--head', branch, '--state', 'all', '--limit', count, '--json', 'number,url,state,isDraft']
  const answer = await $.process.run([bin, ...args], { ...NO_LOCKS, cwd: root, timeoutMs: 10_000 }).catch(() => null)
  const key = `${root}@${branch}`
  // A failed run (timeout, not logged in, offline) keeps what the branch had, until the next TTL.
  const isOk = answer !== null && answer.exitCode === 0
  await update($, mrs, all => {
    const old = all[key]
    const next: MrCache = isOk
      ? { at, found: mrsOf(forge, answer.stdout), latest: latestMrOf(forge, answer.stdout) }
      : { at, found: old?.found ?? [], latest: old?.latest ?? null }
    return { ...all, [key]: next }
  })
}

// Where a path lands, through its nearest existing ancestor when it does not exist yet.
const realOf = ($: EngineInterface, path: string) =>
  landingOf(path, one => $.fs.stat(one, { resolve: true }).then(stat => stat.realPath ?? null, () => undefined))

// The main checkout owning a worktree: the folder holding its common `.git`; null when there is
// none (a bare repo, a submodule), undefined when git could not tell (asked again next time).
async function mainOf($: EngineInterface, worktreePath: string): Promise<string | null | undefined> {
  const common = await git($, worktreePath, ['rev-parse', '--path-format=absolute', '--git-common-dir'])
  if (common === null) return undefined
  const dir = common.trim()

  return dir.endsWith('/.git') ? await realOf($, dir.slice(0, -'/.git'.length)) : null
}

// mainOf, resolved once per tree and kept with the tree it belongs to: a subagent resolving an old
// tree cannot pair it with a newer one, and a tree with no main checkout is not asked again.
async function mainCheckoutOf($: EngineInterface, tree: string): Promise<string | null | undefined> {
  const known = await read($, mainCheckout)
  if (known !== null && known.tree === tree) return known.main
  const found = await mainOf($, tree)
  if (found === undefined) return undefined
  const resolved: MainCheckout = { tree, main: found }
  await update($, mainCheckout, () => resolved)

  return found
}

// A `.claude/worktrees/<name>` tree is a task tree only when the desktop app marked its git dir.
async function hasDesktopMarker($: EngineInterface, tree: string): Promise<boolean> {
  const gitdir = await git($, tree, ['rev-parse', '--absolute-git-dir'])
  if (gitdir === null) return false

  return $.fs.exists(`${gitdir.trim()}/${DESKTOP_MARKER}`).catch(() => false)
}

type Guard = { deny: string } | { note: string } | null

// Whether the repo at `dir` ignores `path`: `check-ignore -q` exits 0 for an ignored path.
const isIgnored = async ($: EngineInterface, dir: string, path: string) => (await git($, dir, ['check-ignore', '-q', '--', path])) !== null

// The nearest folder of `dir` that exists: a Write may create folders, and git -C needs a real one.
async function nearestDir($: EngineInterface, dir: string): Promise<string> {
  let at = dir
  while (at !== '/' && !(await $.fs.exists(at))) at = at.slice(0, at.lastIndexOf('/')) || '/'

  return at
}

// simo-dev:code-reviewer's "For the caller" rule: while it runs, an edit would go unreviewed. This lock is what
// holds it: the sessions measured (2.1.288 terminal, desktop app 2026-12-02) run every subagent in the
// background and ignore the agent.spawn rewrite.
async function reviewLock($: EngineInterface, e: ToolCallInput): Promise<string | null> {
  if (e.tool !== 'Edit' && e.tool !== 'Write' && e.tool !== 'NotebookEdit') return null
  if (await read($, isGuardOff)) return null
  const at = await $.clock.now()
  const review = activeReview(await read($, bgTasks), at)
  if (review === undefined) return null
  // Only a tracked file of some repo is what a review reads: scratch files and gitignored paths go
  // through.
  const path = e.tool === 'NotebookEdit' ? e.notebook_path : e.file_path
  const real = await realOf($, path)
  if (real === null) return null
  const dir = real.slice(0, real.lastIndexOf('/')) || '/'
  const top = await git($, await nearestDir($, dir), ['rev-parse', '--show-toplevel'])
  if (top === null || (await isIgnored($, top.trim(), real))) return null

  return `simo-dev-status: ${REVIEWER} (${review.id}) is still running in the background, so an edit now would go unreviewed (simo-dev:code-reviewer, "For the caller"). Wait for its notification, or ask the user to add \`${MAIN_OK}\` to the prompt.`
}

// The worktree guard: while the session works in a task worktree, a tracked
// file of the main checkout is the wrong tree. Edit/Write/NotebookEdit are refused, Read is flagged,
// and a git call without -C is refused unless the shell already sits in the worktree.
async function guardOf($: EngineInterface, e: ToolCallInput): Promise<Guard> {
  if (e.tool !== 'Bash' && e.tool !== 'Edit' && e.tool !== 'Write' && e.tool !== 'Read' && e.tool !== 'NotebookEdit') return null
  const tree = await read($, worktree)
  // A tree not there (yet: the `git worktree add` naming it; or any more: post-merge cleanup,
  // forgotten only at the next turn.complete) guards nothing.
  if (tree === null || (await read($, isGuardOff)) || !(await $.fs.exists(tree))) return null
  const main = await mainCheckoutOf($, tree)
  if (main === undefined) return null
  const twinRoot = (await realOf($, tree)) ?? tree
  // A standalone clone under .worktrees/ is its own main checkout: nothing to guard.
  if (main === null || main === twinRoot) return null
  const off = `or ask the user to add \`${MAIN_OK}\` to the prompt to touch the main checkout this turn`
  if (e.tool === 'Bash') {
    if (!bareGit(e.command, tree)) return null
    const cwd = await realOf($, await $.session.cwd())
    // Sitting in the worktree covers git only while the command does not cd elsewhere first.
    if (cwd !== null && isInside(cwd, twinRoot) && !cdsElsewhere(e.command, tree)) return null

    return { deny: `simo-dev-status: a git call without -C answers about the shell's cwd, not the worktree ${tree}. Use git -C "${tree}" …, ${off}.` }
  }
  const path = e.tool === 'NotebookEdit' ? e.notebook_path : e.file_path
  const real = await realOf($, path)
  const twin = real === null ? null : worktreeTwin(real, main, twinRoot)
  if (real === null || twin === null) return null
  if (await isIgnored($, main, real)) return null
  if (e.tool === 'Read') return { note: `simo-dev-status: ${path} is the main checkout; the session works in ${tree}, where this file is ${twin}.` }

  return { deny: `simo-dev-status: ${path} is the main checkout while the session works in ${tree}. Use ${twin}, ${off}.` }
}

export const register: Register = (on, options) => {
  const opts = optionsFrom(options)
  const hasGuards = opts.editLock || opts.worktreeGuard

  on('session.start', async ($, e, next) => {
    await seedStep($)
    await followPlace($)
    await markNow($)
    if (opts.usage) await readUsage($)
    $.clock.every(60_000, () => {
      void markNow($)
      if (opts.usage) void readUsage($).catch(() => undefined)
      void autorunWatch($).catch(() => undefined)
    })

    return next(e)
  })

  on('session.measure', async ($, e, next) => {
    if (opts.usage) await takeUsage($, e)

    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    // Before next(e): a hook beneath that rejects must not leave the turn open for good.
    if (e.agentId === undefined) {
      const idleAt = await $.clock.now()
      await update($, idleSince, () => idleAt)
      await update($, openTurns, list => list.filter(id => id !== e.turnId))
      // An escape is the user stepping in even with no message typed: no resume over them until simo-dev:autorun-task-intake runs again.
      if (e.reason === 'aborted') await update($, isAutorunDriver, () => false)
      // A resumed turn that answered without simo-dev:autorun-task-intake taking over: the model ignored it, so no resume every idle
      // period for days. One that died on an API error (a limit still on just after its reset) keeps it for a retry.
      if ((await read($, resumeTurnId)) === e.turnId) {
        await update($, resumeTurnId, () => null)
        if (e.reason === 'answer' || e.reason === 'refusal') await update($, isAutorunDriver, () => false)
      }
      // AUTORUN_MAX_ERROR_RESUMES main turns in a row ending on an API error, while autorun drives, turn it off: an error that
      // does not clear (a full context) must not loop for days. Any other main turn end starts the count again, autorun
      // or not, and so does a typed message (prompt.submit).
      if (e.reason !== 'error') {
        await update($, resumeErrors, () => 0)
      } else if (await read($, isAutorunDriver)) {
        const errors = (await read($, resumeErrors)) + 1
        await update($, resumeErrors, () => (errors >= AUTORUN_MAX_ERROR_RESUMES ? 0 : errors))
        if (errors >= AUTORUN_MAX_ERROR_RESUMES) await update($, isAutorunDriver, () => false)
      }
    }
    const result = await next(e)
    // A background agent's answer is its own turn.complete, carrying its id.
    const agent = e.agentId
    if (agent !== undefined) {
      const endedAt = await $.clock.now()
      const end = e.reason === 'answer' ? 'done' : e.reason === 'aborted' ? 'stopped' : 'failed'
      await update($, bgTasks, list => endTask(list, agent, end, endedAt))
    }
    if (e.agentId === undefined) {
      await update($, isGuardOff, () => false)
      if (opts.usage) await takeTurn($, e.usage)
      await followPlace($)
      await markNow($)
    }

    return result
  })

  // A /clear starts a new conversation under a new session id with no session.start: the step, the tasks
  // and the autorun bookkeeping of the old one no longer apply.
  on('session.end', async ($, e, next) => {
    // The other conversation's step and task list, if any, come back from its transcript on the next turn.
    if (e.reason === 'clear' || e.reason === 'resume') {
      await update($, step, () => null)
      await update($, plan, () => NO_PLAN)
      isStepSeedDue = e.reason === 'resume'
    }
    if (e.reason === 'clear') {
      await update($, bgTasks, () => [])
      await update($, isGuardOff, () => false)
    }
    if (e.reason === 'clear' || e.reason === 'resume') {
      await update($, usage, was => (was === null ? null : forgetConversation(was)))
      await update($, isAutorunDriver, () => false)
      await update($, openTurns, () => [])
      await update($, idleSince, () => null)
      await update($, resumePendingSince, () => null)
      await update($, resumeTurnId, () => null)
      await update($, resumeErrors, () => 0)
    }

    return next(e)
  })

  on('classic.CwdChanged', async ($, e, next) => {
    const result = await next(e)
    await followPlace($)

    return result
  })

  // A prompt on its way in (the user's Enter, a wakeup) restarts the idle count before its turn.start, so a tick
  // in between cannot queue a resume behind it. The watchdog's own submit passes none of this mod's hooks.
  // A message the user typed ends autorun for the watchdog, as an escape does, until the skill takes over again:
  // a typed /simo-dev:autorun-task-intake at turn.start, or its `autorun_state.py arm` (tool.call).
  // The prompts that enter also carry the user's #main-ok, and a background task's notification is the
  // end signal that reaches this plugin: classic.Stop never did (2.1.288 debug log, 2026-10-06).
  on('prompt.submit', async ($, e, next) => {
    const now = await $.clock.now()
    await update($, idleSince, () => now)
    // Not sdk: an SDK host's own automated prompts (a CI monitor, an auto-resume) arrive as sdk, while a message
    // typed in the desktop app arrives as composer (read from the 2.1.288 binary, not measured live).
    const kind = e.origin?.kind
    if (kind === 'composer' || kind === 'bridge') {
      await update($, isAutorunDriver, () => false)
      // The user stepped in: errors before this are no streak, however this turn ends.
      await update($, resumeErrors, () => 0)
    }
    const result = await next(e)
    // Only the user's own prompt that entered turns the guards off, for the turn it runs in: a
    // notification or another agent's message can quote #main-ok. Typed during a turn that it then
    // does not join, it is reset with that turn and must be typed again (fail-closed).
    if (hasGuards && result.drop === undefined && (kind === 'composer' || kind === 'bridge') && hasMainOk(e.text)) {
      await update($, isGuardOff, () => true)
    }
    const ended = kind === 'task-notification' ? notifiedTasks(e.text) : []
    if (ended.length > 0) {
      const at = await $.clock.now()
      await update($, bgTasks, list => shownTasks(ended.reduce((tasks, task) => endTask(tasks, task.id, task.status, at), list), at))
    }

    return result
  })

  // Stop lists the background work still in flight: a tracked task missing from it has ended.
  // cc-plugin-sec-default bypasses it for a user-tier plugin (debug log, 2.1.288), so the
  // notifications above carry the list there. SubagentStop is left out, its list's scope is not measured.
  on('classic.Stop', async ($, e, next) => {
    const result = await next(e)
    const inflight = e.background_tasks
    if (inflight !== undefined) {
      const at = await $.clock.now()
      await update($, bgTasks, list => settle(list, inflight.map(task => task.id), at))
    }

    return result
  })

  // The step comes from a typed /simo-dev:<name> (turn.start) or a Skill tool call, its phase from a Bash call: skill.prompt never
  // reaches a user-tier plugin, cc-plugin-sec-default bypasses it (debug log, Claude Code 2.1.286).
  on('turn.start', async ($, e, next) => {
    await update($, openTurns, list => [...list, e.turnId])
    // The turn a resume started: turn.complete judges it, unless simo-dev:autorun-task-intake takes over first.
    if ((await read($, resumePendingSince)) !== null) {
      await update($, resumeTurnId, () => e.turnId)
      await update($, resumePendingSince, () => null)
    }
    await seedStep($)
    const command = commandIn(e.text)
    const name = command === null ? null : simoStep(command)
    if (name !== null) {
      await setStep($, stepOf(name, await read($, step)))
      if (name === 'autorun-task-intake') await autorunTookOver($)
    }

    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    if (e.agentId === undefined) {
      const raw = 'file_path' in e ? e.file_path : 'command' in e ? e.command : undefined
      const found = typeof raw === 'string' ? worktreeIn(raw) : null
      if (found !== null && found !== (await read($, worktree)) && (!isDesktopTree(found) || (await hasDesktopMarker($, found)))) {
        await update($, worktree, () => found)
      }
    }
    const locked = opts.editLock ? await reviewLock($, e) : null
    if (locked !== null) return { deny: locked }
    const guard = opts.worktreeGuard ? await guardOf($, e) : null
    if (guard !== null && 'deny' in guard) return { deny: guard.deny }
    const result = await next(e)
    // Only a Skill call that went through moves the step: a denied or failed one loaded nothing.
    const skill = e.agentId === undefined && e.tool === 'Skill' && 'skill' in e && typeof e.skill === 'string' ? simoStep(e.skill) : null
    if (skill !== null && result.deny === undefined && result.isError !== true) {
      await setStep($, stepOf(skill, await read($, step)))
      if (skill === 'autorun-task-intake') await autorunTookOver($)
    }
    // The skill re-arms without calling the Skill tool again: `autorun_state.py arm` run by python at the start of a
    // command (a mention of the script inside another command is not one) takes over, also after a typed message,
    // which the skill answers and keeps driving. A fresh ScheduleWakeup only settles a resumed turn; one with
    // `stop: true` ends the loop (the skill found a tombstone, or parks), so it settles nothing. Not the
    // stop-check, which runs first on every entry, before the model decided anything.
    const command = 'command' in e && typeof e.command === 'string' ? e.command : ''
    // Whatever the exit code: a later part of the same command can fail after the phase was entered.
    if (e.agentId === undefined && e.tool === 'Bash' && result.deny === undefined) {
      const before = await read($, step)
      const after = stepAfter(command, before)
      if (after !== null && after !== before) await setStep($, after)
    }
    const isArm = e.tool === 'Bash' && armsAutorun(command)
    const isMainCallOk = e.agentId === undefined && result.deny === undefined && result.isError !== true
    if (isMainCallOk) await update($, plan, was => planAfter(e.tool, { ...e }, was))
    const isLoopStop = 'stop' in e && e.stop === true
    if (isMainCallOk && isArm) await autorunTookOver($)
    else if (isMainCallOk && e.tool === 'ScheduleWakeup' && !isLoopStop && (await read($, resumeTurnId)) !== null) {
      await update($, resumeTurnId, () => null)
    }
    if (result.deny !== undefined) return result
    // A backgrounded call of the main loop joins the list; Bash moved to the background by
    // Ctrl+B or its timeout reports a backgroundTaskId too.
    const id = e.agentId === undefined && result.isError !== true ? bgIdOf(result.result) : null
    if (id !== null) {
      const label = taskLabel(e.tool === 'Bash' ? (e.description ?? e.command) : e.tool === 'Agent' ? e.description : e.tool)
      const startedAt = await $.clock.now()
      const isReview = e.tool === 'Agent' && e.subagent_type === REVIEWER
      await update($, bgTasks, list => startTask(list, { id, label, startedAt, status: 'running', endedAt: null, ...(isReview ? { isReview } : {}) }))
    }
    if (guard === null || !('note' in guard)) return result

    return { ...result, context: [...(result.context ?? []), guard.note] }
  })

  // The spawn, not the tool input: `background` is what the Agent tool decided, whether the call
  // said run_in_background: true or the agent's definition did. Kept for a session whose Agent tool would
  // honor background: false; the sessions measured ignore it, and reviewLock covers them. Part of the edit lock.
  on('agent.spawn', async ($, e, next) => (opts.editLock && e.subagentType === REVIEWER && e.background ? next({ ...e, background: false }) : next(e)))

  // Desktop draws one or two rows (more when narrow); the terminal draws one plain line. Whatever the mods beneath draw goes under it.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey || (e.surface !== 'desktop' && e.surface !== 'terminal')) return next(e)
    const here = await read($, place)
    if (here === null) return next(e)
    // Read for the redraw each minute; the time on show is the engine's own.
    await read($, clock)
    const now = await $.clock.now()
    const tasks = shownTasks(await read($, bgTasks), now)
    const isOff = await read($, isGuardOff)
    const review = opts.editLock && !isOff ? activeReview(tasks, now) : undefined
    // The atom outlives a reload: one that switched the option off finds the last reading still there.
    const used = opts.usage ? await read($, usage) : null
    const below = await next(e)

    return strip(
      $.ui.resolve(e),
      e.surface === 'terminal',
      {
        place: here,
        mrs: shownMrsOf(here, await read($, seenBranches), await read($, mrs)),
        step: await read($, step),
        isAutorun: await read($, isAutorun),
        plan: planText(await read($, plan)),
        tasks,
        now,
        lockedBy: review?.id ?? null,
        isGuardOff: isOff,
        usage: used === null ? null : usageFigures(used, now),
      },
      below,
    )
  })
}
