import { mock } from 'claude-code/testing'
import type { AgentInfo, On, SessionMeasureInput, TurnUsage } from 'claude-code'
import type { Engine } from 'claude-code/testing'
export const REPO = '/repo/acme-api'
export const HOME = '/home/u'
export const SIMO_LIB = `${HOME}/.claude/local-marketplace/simo-dev/lib`
export const NOW = Date.parse('2026-10-02T09:00:00Z')

// A branch three commits ahead of its upstream and one behind, with one changed and one untracked file.
const STATUS = [
  '# branch.oid 1234567890abcdef1234567890abcdef12345678',
  '# branch.head feat/ABC-12-status-strip',
  '# branch.upstream origin/feat/ABC-12-status-strip',
  '# branch.ab +3 -1',
  '1 .M N... 100644 100644 100644 1111111 2222222 src/app.ts',
  '? scratch.txt',
  '',
].join('\n')

export type RunAnswer = { stdout: string; exitCode?: number }
export type Run = { argv: readonly string[]; env?: Record<string, string>; cwd?: string; timeoutMs?: number }
// What session.usage answers, less its start time.
export type Figures = Omit<SessionMeasureInput, 'changed'>
export type Beneath = {
  // Answers a process the defaults do not cover; undefined falls through to them.
  extra?: (argv: readonly string[]) => RunAnswer | Promise<RunAnswer> | undefined
  // Every process the plugin ran.
  runs?: Run[]
  // Every toast the plugin showed.
  toasts?: string[]
  // Answers fs.exists; undefined: every path exists.
  exists?: (path: string) => boolean
  // The names fs.list answers for a folder; undefined: an empty folder.
  list?: (path: string) => string[]
  // A plugin beneath that drops every prompt with this reason.
  drop?: string
  // What session.cwd answers; a function is read at each call.
  cwd?: string | (() => string)
  // Answers prompt.submit in place of the default; undefined: the prompt enters (or `drop` drops it).
  submit?: (e: { text: string; origin: unknown }) => unknown
  // Rate limits every session.usage call returns.
  limits?: { kind: string; percentUsed: number; resetsAt?: string }[]
  // What session.usage answers, read at each call; undefined: a context 5% full, with `limits`.
  usage?: () => Figures
  // While true, session.usage fails.
  isUsageDown?: () => boolean
  // What agent.list returns, read on each call.
  agents?: () => AgentInfo[]
  // The environment the plugin reads; undefined: HOME alone.
  env?: Record<string, string>
  // What a mod beneath draws under the strip.
  below?: string
}

// What a process answers when a test says nothing of it: every git call succeeds, any `rev-parse` naming the
// repo and any other git call printing the status; simo-dev's scripts say no autorun, no known forge, the branch's
// ticket and no page for it.
function defaultRun(argv: readonly string[]): RunAnswer {
  const line = argv.join(' ')
  // The version check of a python3: every candidate is recent enough.
  if (argv[1] === '-c') return { stdout: '' }
  if (line.includes('autorun_state.py')) return { stdout: 'absent\n' }
  if (line.includes('detect_remote.py')) return { stdout: '', exitCode: 1 }
  if (line.includes('derive_ticket_key.py')) return { stdout: 'ABC-12\n' }
  if (line.includes('tracker_config.py')) return { stdout: '\n' }

  return { stdout: argv.includes('rev-parse') ? `${REPO}\n` : STATUS }
}

// Stands for the engine beneath the plugin: a call on `$` is answered `{ value }`, an event by its own result.
export function engineBeneath(on: On, beneath: Beneath = {}) {
  const { extra, runs, toasts, exists = () => true, list = () => [], drop, cwd = REPO, submit, limits = [], usage, isUsageDown, agents = () => [], env = { HOME }, below } = beneath
  const clock = mock.clock(on, { now: NOW })
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('session.end', ($, e) => ({ sessionId: e.sessionId }))
  on('session.cwd', () => ({ value: typeof cwd === 'function' ? cwd() : cwd }))
  on('session.id', () => ({ value: 'test-session' }))
  on('session.usage', () => {
    if (isUsageDown?.()) throw new Error('usage down')

    return { value: { startedAt: 0, ...(usage?.() ?? { context: { window: 1_000_000, tokens: 50_000, percent: 5 }, rateLimits: limits }) } }
  })
  on('session.measure', ($, e) => ({ changed: e.changed }))
  on('agent.list', () => ({ value: agents() }))
  on('env.get', ($, e) => ({ value: env[e.name] }))
  on('fs.exists', ($, e) => ({ value: exists(e.path) }))
  on('fs.list', ($, e) => ({ value: list(e.path).map(name => ({ name, kind: 'dir' as const, size: 0 })) as never }))
  // `/home/.claude` stands for a config folder that is a link into the repo.
  on('fs.stat', ($, e) => ({ value: { kind: 'file' as const, size: 0, mtimeMs: 0, isLink: false, realPath: e.path.replace(/^\/home\/\.claude\//, `${REPO}/.claude/`) } }))
  on('ui.toast', ($, e) => {
    toasts?.push(e.text)

    return { value: undefined }
  })
  on('turn.start', ($, e) => ({ turnId: e.turnId }))
  on('turn.complete', ($, e) => ({ text: e.answer }))
  on('prompt.submit', ($, e) => (submit !== undefined ? submit(e) : drop === undefined ? { text: e.text, origin: e.origin } : { drop }) as never)
  on('classic.Stop', () => ({}))
  on('classic.CwdChanged', () => ({}))
  on('ui.render', ($, e) => {
    const { Box, Text } = $.ui.resolve(e)

    return (below === undefined ? h(Box, null) : h(Box, null, h(Text, null, below))) as never
  })
  on('process.run', async ($, e) => {
    runs?.push({ argv: e.argv, env: e.init?.env, cwd: e.init?.cwd, timeoutMs: e.init?.timeoutMs })
    const answer = (await extra?.(e.argv)) ?? defaultRun(e.argv)

    return { value: { exitCode: answer.exitCode ?? 0, stdout: answer.stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })

  return clock
}

export const startSession = ($: Engine) => $.session.start({ cwd: REPO, surface: 'desktop', isInteractive: true })

// A prompt typed by the user: its prompt.submit, then the turn it opens.
export const typed = async ($: Engine, text: string, turnId: string) => {
  await $.prompt.submit({ text, origin: { kind: 'composer' }, wait: false } as never)
  await $.turn.start({ text, turnId })
}

export const endTurn = ($: Engine, turnId: string, reason: 'answer' | 'aborted' | 'error' = 'answer', extra: { usage?: TurnUsage; agentId?: string } = {}) =>
  $.turn.complete({ answer: '', durationMs: 1, isAborted: reason === 'aborted', turnId, reason, ...extra })

export const mountStrip = ($: Engine, surface: 'desktop' | 'terminal' = 'desktop', hasSurvey = false) =>
  $.ui.mount({
    plugin: 'simo-dev-status',
    surface,
    component: 'AbovePrompt',
    props: { hasSurvey, isCollapsed: false, isWorking: false, maxRows: 12, bodyColumns: 160, scroll: { offset: 0, bodyRows: 12 }, view: {} },
  })

/** Lets work the plugin started without awaiting it (the merge request lookup) reach the engine, or its answer land. */
export const settled = async () => {
  for (let k = 0; k < 100; k += 1) await Promise.resolve()
}

/** Every Text the mounted strip draws, in order. */
export const textsOf = async (ui: Awaited<ReturnType<typeof mountStrip>>) => (await ui.findAll({ type: 'Text' })).map(text => text.text)

/** A background task's notification, as the engine submits it. */
export const notify = ($: Engine, id: string, status: string) =>
  $.prompt.submit({
    text: `<task-notification>\n<task-id>${id}</task-id>\n<status>${status}</status>\n</task-notification>`,
    origin: { kind: 'task-notification' },
    wait: false,
  } as never)

/** Answers every tool call 'ok', and an Agent call as launched in the background under `agentId`. */
export const launchesAgent = (on: On, agentId: string) =>
  on('tool.call', ($, e) => ({ result: e.tool === 'Agent' ? { status: 'async_launched', agentId, description: 'd', prompt: 'p' } : 'ok' }) as never)

/** One Skill call in a transcript row's `toolUses`. */
export const skillUse = (skill: string, extra: object = { text: 'ok' }) => ({ tool_use_id: skill, tool: 'Skill', input: { skill }, ...extra })

/** One answered Bash call in a transcript row's `toolUses`. */
export const bashUse = (command: string) => ({ tool_use_id: command, tool: 'Bash', input: { command }, text: 'ok' })

/** The command simo-dev:task-intake runs as it enters a phase. */
export const PHASE = (name: string) => `python3 "$R/lib/flow_telemetry.py" event --type step_start --task "20261002T0900-ab12" --field skill=simo-dev:task-intake/${name}`

/** A transcript: task-intake typed, grill-me called, then a call of another plugin and a failed debug call. */
export const PAST = [
  { role: 'user', text: '<command-name>/simo-dev:task-intake</command-name>', toolUses: [] },
  { role: 'assistant', text: '', toolUses: [skillUse('simo-dev:grill-me')] },
  { role: 'assistant', text: '', toolUses: [skillUse('other:thing'), skillUse('simo-dev:debug', { text: 'no', isError: true })] },
] as never[]
