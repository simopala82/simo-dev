import { describe, expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

import { bashUse, endTurn, engineBeneath, HOME, launchesAgent, mountStrip, notify, PAST, PHASE, REPO, settled, SIMO_LIB, startSession, textsOf } from './harness'
import type { Run, RunAnswer } from './harness'
import { MR_TTL } from '../hooks/logic'

type Strip = Awaited<ReturnType<typeof mountStrip>>
const textOf = async (ui: Strip) => (await textsOf(ui)).join(' ')
const stepText = async ($: Engine) => (await (await mountStrip($)).find({ key: 'flow' }))?.text ?? 'no flow box'

describe('flow step sources', () => {
  // skill.prompt does not reach a plugin a person installed: the step is read from the Skill tool call and the typed command.
  test('a Skill tool call moves the step', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    await endTurn($, 't0')
    expect(await stepText($)).toBe('debug')
  })

  test('a typed slash command moves the step', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    await startSession($)
    await $.turn.start({ text: '<command-message>simo-dev:grill-me</command-message>\n<command-name>/simo-dev:grill-me</command-name>', turnId: 't0' })
    expect(await stepText($)).toBe('grill-me')
  })

  test('a typed prompt that is not a slash command leaves the step alone', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    await startSession($)
    await $.turn.start({ text: 'run /simo-dev:task-intake later', turnId: 't0' })
    await endTurn($, 't0')
    expect(await stepText($)).toBe('')
  })

  test('a denied Skill call leaves the step alone', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ deny: 'no' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    await endTurn($, 't0')
    expect(await stepText($)).toBe('')
  })

  test('a Skill call that failed leaves the step alone', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'Unknown skill: simo-dev:debug', isError: true }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    await endTurn($, 't0')
    expect(await stepText($)).toBe('')
  })

  test("a subagent's Skill call leaves the step alone", async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug', agentId: 'sub-1' } as never)
    await endTurn($, 't0')
    expect(await stepText($)).toBe('')
  })
})

describe('the phase of the step', () => {
  const bash = (command: string, agentId?: string) => ({ tool: 'Bash', command, ...(agentId === undefined ? {} : { agentId }) }) as never

  test('follows the phases task-intake enters, and leaves with the task', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:task-intake' } as never)
    expect(await stepText($)).toBe('task-intake')
    await $.tool.call(bash(PHASE('plan')))
    expect(await stepText($)).toBe('task-intake › plan')
    await $.tool.call(bash(PHASE('review')))
    expect(await stepText($)).toBe('task-intake › review')
    expect(await textsOf(await mountStrip($, 'terminal'))).toContain('step task-intake/review')
    await $.tool.call(bash('python3 "$R/lib/flow_telemetry.py" close --session "$S"'))
    expect(await stepText($)).toBe('task-intake')
  })

  test('goes when another simo-dev skill runs', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call(bash(PHASE('implement')))
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' } as never)
    expect(await stepText($)).toBe('debug')
  })

  test('stays when autorun comes back to a phase, called or typed', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call(bash(PHASE('followup')))
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:autorun-task-intake' } as never)
    expect(await stepText($)).toContain('task-intake › followup')
    await $.turn.start({ text: '<command-name>/simo-dev:autorun-task-intake</command-name>', turnId: 't1' })
    expect(await stepText($)).toContain('task-intake › followup')
  })

  test('moves with a command whose later part failed, not with a denied one', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', ($, e) => ('command' in e && String(e.command).includes('/plan') ? { deny: 'no' } : { result: 'boom', isError: true }) as never)
    await startSession($)
    await $.tool.call(bash(PHASE('plan')))
    expect(await stepText($)).toBe('')
    await $.tool.call(bash(`${PHASE('mr')}; false`))
    expect(await stepText($)).toBe('task-intake › mr')
  })

  test("a subagent's command moves nothing", async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call(bash(PHASE('review'), 'agent-1'))
    expect(await stepText($)).toBe('')
  })
})

describe('flow step from the transcript', () => {
  const transcript = (on: On, rows: () => never[]) => on('session.messages', () => ({ value: rows() }))

  test('a resume whose transcript lost the skill call falls back to the stored step', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    let rows: never[] = []
    transcript(on, () => rows)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    rows = [{ role: 'user', text: 'compacted summary', toolUses: [] }] as never[]
    await $.session.end({ reason: 'resume', sessionId: 'test-session', resume: { id: 'test-session' } } as never)
    await $.turn.start({ text: 'hi', turnId: 't0' })
    expect(await stepText($)).toBe('debug')
  })

  test('a live step wins over the transcript', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: 'ok' }) as never)
    let rows: never[] = []
    transcript(on, () => rows)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    rows = PAST
    await $.session.end({ reason: 'resume', sessionId: 'test-session', resume: { id: 'other' } } as never)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:guide' })
    await $.turn.start({ text: 'hi', turnId: 't0' })
    expect(await stepText($)).toBe('guide')
  })

  test('a forked session shows the step its transcript already holds', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    transcript(on, () => PAST)
    await startSession($)
    expect(await stepText($)).toBe('grill-me')
  })

  test('the phase comes back too', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    transcript(on, () => [...PAST, { role: 'assistant', text: '', toolUses: [bashUse(PHASE('review'))] }] as never[])
    await startSession($)
    expect(await stepText($)).toBe('task-intake › review')
  })

  test('/clear drops the step; a resume reads the other transcript', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    let rows = PAST
    transcript(on, () => rows)
    await startSession($)
    await $.session.end({ reason: 'clear', sessionId: 'test-session', resume: { id: 'test-session' } } as never)
    await $.turn.start({ text: 'hi', turnId: 't0' })
    expect(await stepText($)).toBe('')
    rows = PAST.slice(0, 1)
    await $.session.end({ reason: 'resume', sessionId: 'test-session', resume: { id: 'other' } } as never)
    expect(await stepText($)).toBe('')
    await $.turn.start({ text: 'hi', turnId: 't1' })
    expect(await stepText($)).toBe('task-intake')
  })
})

describe('background tasks', () => {
  // Answers Bash with a background id and Agent with an async launch.
  const launches = (on: On) =>
    on('tool.call', ($, e) =>
      (e.tool === 'Bash'
        ? { result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'b1' } }
        : e.tool === 'Agent'
          ? { result: { status: 'async_launched', agentId: 'a1', description: 'review the diff', prompt: 'p' } }
          : { result: 'ok' }) as never)

  test('lists a background Bash until Stop no longer reports it, then drops it after 10 minutes', async ($, on) => {
    mock.store(on)
    const clock = engineBeneath(on)
    launches(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'npm test', description: 'run the suite', run_in_background: true } as never)
    const ui = await mountStrip($)
    expect(await textOf(ui)).toContain('⟳ run the suite')

    await $.classic.Stop({ stop_hook_active: false, background_tasks: [{ id: 'b1', type: 'shell', status: 'running', description: 'run the suite' }] } as never)
    expect(await textOf(ui)).toContain('⟳ run the suite')

    await $.classic.Stop({ stop_hook_active: false, background_tasks: [] } as never)
    expect(await textOf(ui)).toContain('✓ run the suite')

    await clock.advance(10 * 60_000 + 61_000)
    expect(await textOf(ui)).not.toContain('run the suite')
    expect(await ui.find({ key: 'work' })).toBeUndefined()
  })

  test('a Stop without background_tasks leaves the list alone', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    launches(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'npm test', run_in_background: true } as never)
    await $.classic.Stop({ stop_hook_active: false } as never)
    expect(await textOf(await mountStrip($))).toContain('⟳ npm test')
  })

  test('finished tasks fold into one count, after the running ones', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    let next = 0
    on('tool.call', () => ({ result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: `b${++next}` } }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'a', description: 'first', run_in_background: true } as never)
    await $.tool.call({ tool: 'Bash', command: 'b', description: 'second', run_in_background: true } as never)
    await $.classic.Stop({ stop_hook_active: false, background_tasks: [] } as never)
    await $.tool.call({ tool: 'Bash', command: 'c', description: 'third', run_in_background: true } as never)
    const ui = await mountStrip($)
    expect((await textsOf(ui)).slice(-2)).toEqual(['⟳ third', '✓ 2 done'])
    expect(await textOf(ui)).not.toContain('first')
  })

  test('an async Agent ends with its own turn.complete', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    launches(on)
    await startSession($)
    await $.tool.call({ tool: 'Agent', prompt: 'p', description: 'review the diff', run_in_background: true } as never)
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 'x', reason: 'error', agentId: 'a1' } as never)
    expect(await textOf(await mountStrip($))).toContain('✗ review the diff')
  })

  test('the terminal line counts running tasks, outside a git repo too', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { extra: argv => (argv.includes('rev-parse') ? { stdout: '', exitCode: 128 } : undefined) })
    launches(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'sleep 100', run_in_background: true } as never)
    expect(await textOf(await mountStrip($, 'terminal'))).toContain('bg 1')
  })
})

describe('task notifications', () => {
  test('a task notification ends the task it names', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'b1' } }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'npm test', description: 'run the suite', run_in_background: true } as never)
    const ui = await mountStrip($)
    await notify($, 'other', 'completed')
    expect(await textOf(ui)).toContain('⟳ run the suite')
    await notify($, 'b1', 'failed')
    expect(await textOf(ui)).toContain('✗ run the suite')
  })

  test('a task that was stopped leaves the strip: it did not fail', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    launchesAgent(on, 'a1')
    await startSession($)
    const launch = () => $.tool.call({ tool: 'Agent', prompt: 'p', description: 'review the diff', run_in_background: true } as never)
    const ui = await mountStrip($)
    await launch()
    await notify($, 'a1', 'killed')
    expect(await textOf(ui)).not.toContain('review the diff')
    // An agent also ends with a turn of its own.
    await launch()
    expect(await textOf(ui)).toContain('⟳ review the diff')
    await endTurn($, 'x', 'aborted', { agentId: 'a1' })
    expect(await textOf(ui)).not.toContain('review the diff')
  })

  test('a typed prompt that quotes a notification ends nothing', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    on('tool.call', () => ({ result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'b1' } }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: 'npm test', run_in_background: true } as never)
    await $.prompt.submit({ text: '<task-notification><task-id>b1</task-id><status>completed</status></task-notification>', origin: { kind: 'composer' }, wait: false } as never)
    expect(await textOf(await mountStrip($))).toContain('⟳ npm test')
  })
})

describe('the two guards are options', () => {
  const TREE = `${REPO}/.worktrees/feat-x`
  // A session that named a task worktree and has a reviewer running in the background.
  async function guardedSession($: Engine, on: On) {
    mock.store(on)
    engineBeneath(on, {
      extra: argv => {
        if (argv.includes('--git-common-dir')) return { stdout: `${REPO}/.git\n` }
        if (argv.includes(TREE) && argv.includes('--show-toplevel')) return { stdout: `${TREE}\n` }
        if (argv.includes('check-ignore')) return { stdout: '', exitCode: 1 }

        return undefined
      },
    })
    launchesAgent(on, 'rev-1')
    await startSession($)
    await $.tool.call({ tool: 'Read', file_path: `${TREE}/README.md` } as never)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', description: 'review', prompt: 'p', run_in_background: true } as never)
  }
  const editMain = ($: Engine) => $.tool.call({ tool: 'Edit', file_path: `${REPO}/src/app.ts`, old_string: 'a', new_string: 'b' } as never)
  const editTree = ($: Engine) => $.tool.call({ tool: 'Edit', file_path: `${TREE}/src/app.ts`, old_string: 'a', new_string: 'b' } as never)

  test('both off: no edit is refused, and nothing says locked', { options: { editLock: false, worktreeGuard: false } }, async ($, on) => {
    await guardedSession($, on)
    expect(await editMain($)).toEqual({ result: 'ok' })
    expect(await editTree($)).toEqual({ result: 'ok' })
    const ui = await mountStrip($)
    expect(await textOf(ui)).not.toContain('locked')
  })

  test('as installed: the reviewer locks edits, the main checkout is left alone once the lock is lifted', async ($, on) => {
    await guardedSession($, on)
    expect((await editTree($)) as { deny?: string }).toMatchObject({ deny: expect.stringContaining('simo-dev-status:') })
    expect(await textOf(await mountStrip($))).toContain('· edits locked')

    await $.prompt.submit({ text: 'go on #main-ok', origin: { kind: 'composer' }, wait: false } as never)
    expect(await editTree($)).toEqual({ result: 'ok' })
    expect(await editMain($)).toEqual({ result: 'ok' })
    const text = await textOf(await mountStrip($))
    expect(text).toContain('guards off this turn')
    expect(text).not.toContain('locked')
  })

  test('the worktree guard alone refuses the main checkout, not the task tree', { options: { editLock: false, worktreeGuard: true } }, async ($, on) => {
    await guardedSession($, on)
    expect((await editMain($)) as { deny?: string }).toMatchObject({ deny: expect.stringContaining(TREE) })
    expect(await editTree($)).toEqual({ result: 'ok' })
  })

  test('with both off, #main-ok has nothing to switch off', { options: { editLock: false, worktreeGuard: false } }, async ($, on) => {
    await guardedSession($, on)
    await $.prompt.submit({ text: 'go on #main-ok', origin: { kind: 'composer' }, wait: false } as never)
    expect(await textOf(await mountStrip($))).not.toContain('guards off')
  })
})

describe('finding simo-dev', () => {
  const CACHE = `${HOME}/.claude/plugins/cache`
  const scripts = (runs: Run[]) => runs.filter(run => run.argv[1]?.endsWith('.py') === true).map(run => run.argv[1])
  // What one refresh asks of simo-dev.
  const SCRIPTS = ['autorun_state.py', 'detect_remote.py', 'derive_ticket_key.py', 'tracker_config.py']

  test('its source folder is used when the machine has one', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs })
    await startSession($)
    expect(new Set(scripts(runs))).toEqual(new Set(SCRIPTS.map(script => `${SIMO_LIB}/${script}`)))
  })

  test('with no source folder, the highest cached version of any marketplace', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, {
      runs,
      exists: path => path !== SIMO_LIB,
      list: path => {
        if (path === CACHE) return ['team-market', 'public-market']
        if (path === `${CACHE}/team-market/simo-dev`) return ['0.1.9', '0.1.10']
        if (path === `${CACHE}/public-market/simo-dev`) return ['0.1.2']

        return []
      },
    })
    await startSession($)
    const lib = `${CACHE}/team-market/simo-dev/0.1.10/lib`
    expect(new Set(scripts(runs))).toEqual(new Set(SCRIPTS.map(script => `${lib}/${script}`)))
  })

  test('a cached version with no lib left is passed over for the next one down', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    const versions = `${CACHE}/team-market/simo-dev`
    engineBeneath(on, {
      runs,
      exists: path => path !== SIMO_LIB && path !== `${versions}/0.1.10/lib`,
      list: path => (path === CACHE ? ['team-market'] : path === versions ? ['0.1.9', '0.1.10', 'abc1234'] : []),
    })
    await startSession($)
    expect(new Set(scripts(runs))).toEqual(new Set(SCRIPTS.map(script => `${versions}/0.1.9/lib/${script}`)))
  })

  test('not installed: no script runs, nothing fails, the strip draws what git alone says', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, exists: path => !path.includes('simo-dev') })
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:debug' })
    await endTurn($, 't0')

    expect(scripts(runs)).toEqual([])
    // Nor is any python3 asked its version.
    expect(runs.filter(run => run.argv[1] === '-c')).toEqual([])
    const ui = await mountStrip($)
    expect(await textsOf(ui)).toEqual(['acme-api', '⎇ feat/ABC-12-status-strip', '● 2', '↑3 ↓1', 'debug', 'context', '50k (5%)'])
    expect(await ui.findAll({ type: 'Link' })).toEqual([])
  })

  test('a config folder set in the environment is where it is looked for', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, env: { HOME, CLAUDE_CONFIG_DIR: '/etc/claude' } })
    await startSession($)
    expect(scripts(runs)).toContain('/etc/claude/local-marketplace/simo-dev/lib/autorun_state.py')
  })
})

describe('how often simo-dev and the forge are asked', () => {
  const ran = (runs: Run[], word: string) => runs.filter(run => run.argv.join(' ').includes(word)).length
  const GITLAB = 'FORGE=gitlab  SLUG=group/acme-api  API_HOST=gitlab.example.com\n'

  test('the ticket of a branch is asked again only once the answer is two minutes old', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    const clock = engineBeneath(on, { runs })
    await startSession($)
    await endTurn($, 't0')
    await endTurn($, 't1')
    expect([ran(runs, 'derive_ticket_key.py'), ran(runs, 'tracker_config.py')]).toEqual([1, 1])
    await clock.advance(MR_TTL)
    await endTurn($, 't2')
    expect([ran(runs, 'derive_ticket_key.py'), ran(runs, 'tracker_config.py')]).toEqual([2, 2])
  })

  test('an origin simo-dev could not name is asked again after two minutes; one it named, never', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let origin: RunAnswer = { stdout: '', exitCode: 1 }
    const clock = engineBeneath(on, { runs, extra: argv => (argv.join(' ').includes('detect_remote.py') ? origin : undefined) })
    await startSession($)
    await endTurn($, 't0')
    expect(ran(runs, 'detect_remote.py')).toBe(1)
    origin = { stdout: GITLAB }
    await clock.advance(MR_TTL)
    await endTurn($, 't1')
    expect(ran(runs, 'detect_remote.py')).toBe(2)
    await clock.advance(10 * MR_TTL)
    await endTurn($, 't2')
    expect(ran(runs, 'detect_remote.py')).toBe(2)
  })

  test('a refresh landing while the forge still answers does not ask it again', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let answer: (given: RunAnswer) => void = () => undefined
    const clock = engineBeneath(on, {
      runs,
      extra: argv => {
        const line = argv.join(' ')
        if (line.includes('detect_remote.py')) return { stdout: GITLAB }
        if (line.includes('mr list')) return new Promise<RunAnswer>(resolve => (answer = resolve))

        return undefined
      },
    })
    await startSession($)
    await endTurn($, 't0')
    await settled()
    expect(ran(runs, 'mr list')).toBe(1)

    answer({ stdout: '[]' })
    await settled()
    await clock.advance(MR_TTL)
    await endTurn($, 't1')
    await settled()
    expect(ran(runs, 'mr list')).toBe(2)
  })
})
