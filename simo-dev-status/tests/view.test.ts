import { describe, expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import type { BgTask, MergeRequest, Place } from '../types'
import { flowParts, taskParts, whereParts } from '../hooks/view'
import type { StripModel } from '../hooks/view'
import { engineBeneath, launchesAgent, mountStrip, NOW, settled, startSession, textsOf } from './harness'

const MAIN: Place = { root: '/repo/acme-api', folder: 'acme-api', repo: null, isRepo: true, branch: 'main', detachedAt: null, changed: 0, ahead: 0, behind: 0, ticket: null, ticketUrl: null }
const TASK_TREE: Place = {
  ...MAIN,
  root: '/repo/acme-api/.worktrees/status-strip',
  folder: 'status-strip',
  repo: 'acme-api',
  branch: 'feat/ABC-12-status-strip',
  changed: 3,
  ahead: 2,
  ticket: 'ABC-12',
  ticketUrl: 'https://tracker.example/browse/ABC-12',
}
const OPEN_MR: MergeRequest = { ref: '!482', url: 'https://gitlab.example.com/group/acme-api/-/merge_requests/482', state: 'open' }
const QUIET: StripModel = { place: MAIN, mrs: [], step: null, isAutorun: false, plan: null, tasks: [], now: NOW, lockedBy: null, isGuardOff: false, usage: null }
const texts = (parts: { text: string }[]) => parts.map(part => part.text)

describe('where the session works', () => {
  test('a main checkout with nothing to say is its folder and branch', () => {
    expect(texts(whereParts(MAIN, [], false))).toEqual(['acme-api', '⎇ main'])
    expect(texts(whereParts(MAIN, [], true))).toEqual(['acme-api', '⎇ main'])
  })

  test('a task tree names its repo first, then the changes, the distance, the ticket and the merge request', () => {
    expect(texts(whereParts(TASK_TREE, [OPEN_MR], false))).toEqual(['acme-api', '›', 'status-strip', '⎇ feat/ABC-12-status-strip', '● 3', '↑2', 'ABC-12', '!482', 'open'])
    expect(whereParts(TASK_TREE, [OPEN_MR], false).filter(part => part.href !== undefined).map(part => part.href)).toEqual([TASK_TREE.ticketUrl, OPEN_MR.url])
  })

  test('the terminal joins repo and tree, and leaves the state word out', () => {
    expect(texts(whereParts(TASK_TREE, [OPEN_MR], true))).toEqual(['acme-api/status-strip', '⎇ feat/ABC-12-status-strip', '● 3', '↑2', 'ABC-12', '!482'])
  })

  test('behind and ahead read together; a ticket with no page is not drawn', () => {
    expect(texts(whereParts({ ...TASK_TREE, changed: 0, behind: 4, ticketUrl: null }, [], false))).toEqual(['acme-api', '›', 'status-strip', '⎇ feat/ABC-12-status-strip', '↑2 ↓4'])
  })

  test('a detached HEAD, a folder outside git, and no place yet', () => {
    expect(texts(whereParts({ ...MAIN, branch: null, detachedAt: 'abc1234' }, [], false))).toEqual(['acme-api', 'detached abc1234'])
    expect(texts(whereParts({ ...MAIN, folder: 'notes', isRepo: false, branch: null }, [OPEN_MR], false))).toEqual(['notes', 'not a git repo'])
    expect(whereParts(null, [OPEN_MR], false)).toEqual([])
  })
})

describe('the flow', () => {
  test('a repo with no step yet draws nothing for it', () => {
    expect(flowParts(QUIET, false)).toEqual([])
    expect(flowParts(QUIET, true)).toEqual([])
  })

  test('the step and autorun are pills; the guards switched off come first', () => {
    const busy = { ...QUIET, step: 'task-intake', isAutorun: true, isGuardOff: true }
    expect(texts(flowParts(busy, false))).toEqual(['guards off this turn', 'task-intake', 'autorun'])
    expect(flowParts(busy, false).map(part => part.isPill === true)).toEqual([false, true, true])
    expect(texts(flowParts(busy, true))).toEqual(['guards off', 'step task-intake', 'autorun'])
  })

  test('the phase follows its skill, spaced out on desktop', () => {
    const reviewing = { ...QUIET, step: 'task-intake/review' }
    expect(texts(flowParts(reviewing, false))).toEqual(['task-intake › review'])
    expect(texts(flowParts(reviewing, true))).toEqual(['step task-intake/review'])
  })

  test('outside a repo there is no step', () => {
    expect(flowParts({ ...QUIET, place: { ...MAIN, isRepo: false }, step: 'task-intake' }, false)).toEqual([])
    expect(flowParts({ ...QUIET, place: null, step: 'task-intake' }, false)).toEqual([])
  })
})

describe('the work in flight', () => {
  const task = (id: string, status: BgTask['status'], label: string): BgTask => ({ id, label, status, startedAt: NOW, endedAt: status === 'running' ? null : NOW })

  test('running and failed tasks have a piece each, in order', () => {
    const parts = taskParts([task('a', 'running', 'code-reviewer'), task('b', 'failed', 'build docs'), task('c', 'running', 'pytest lib/tests')], null, NOW)
    expect(texts(parts)).toEqual(['⟳ code-reviewer', '✗ build docs', '⟳ pytest lib/tests'])
    expect(parts.map(part => part.color)).toEqual([undefined, 'error', undefined])
  })

  test('the reviewer that locks edits says so, with the time it has run', () => {
    const parts = taskParts([task('a', 'running', 'review the diff'), task('b', 'running', 'pytest')], 'a', NOW + 4 * 60_000)
    expect(texts(parts)).toEqual(['⟳ review the diff 4m', '· edits locked', '⟳ pytest'])
    expect(parts[1]).toMatchObject({ color: 'error', isJoined: true })
  })

  test('one finished task keeps its name, more are counted', () => {
    expect(texts(taskParts([task('a', 'done', 'pytest lib/tests')], null, NOW))).toEqual(['✓ pytest lib/tests'])
    expect(texts(taskParts([task('a', 'done', 'x'), task('b', 'running', 'y'), task('c', 'done', 'z')], null, NOW))).toEqual(['⟳ y', '✓ 2 done'])
    expect(taskParts([], null, NOW)).toEqual([])
  })
})

describe('the strip as drawn', () => {
  const TREE = '/repo/acme-web/.worktrees/status-strip'
  const MR_LIST = JSON.stringify([{ iid: 482, web_url: 'https://gitlab.example.com/group/acme-web/-/merge_requests/482', state: 'opened', draft: false }])
  // A task tree of acme-web, on a branch with a ticket and an open merge request.
  const inTaskTree = (argv: readonly string[]) => {
    const line = argv.join(' ')
    if (line.includes('detect_remote.py')) return { stdout: 'FORGE=gitlab  SLUG=group/acme-web  API_HOST=gitlab.example.com\n' }
    if (line.includes('derive_ticket_key.py')) return { stdout: 'ABC-12\n' }
    if (line.includes('tracker_config.py')) return { stdout: 'https://tracker.example/browse/{key}\n' }
    if (line.includes('mr list')) return { stdout: MR_LIST }
    if (argv.includes('--git-common-dir')) return { stdout: '/repo/acme-web/.git\n' }
    if (argv.includes('--show-toplevel')) return { stdout: `${TREE}\n` }

    return undefined
  }
  const reviewing = async ($: Engine) => {
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', description: 'review', prompt: 'p', run_in_background: true } as never)
  }

  test('desktop: the place, the links and the step in one row; no work row with nothing in flight', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { extra: inTaskTree, cwd: TREE })
    on('tool.call', () => ({ result: 'ok' }) as never)
    await $.session.start({ cwd: TREE, surface: 'desktop', isInteractive: true })
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:task-intake' } as never)
    await settled()

    const ui = await mountStrip($)
    expect((await ui.find({ key: 'here' }))?.text).toBe('acme-web›status-strip⎇ feat/ABC-12-status-strip● 2↑3 ↓1ABC-12!482opentask-intake')
    expect((await ui.findAll({ type: 'Link' })).map(link => [link.props.label, link.props.href])).toEqual([
      ['ABC-12', 'https://tracker.example/browse/ABC-12'],
      ['!482', 'https://gitlab.example.com/group/acme-web/-/merge_requests/482'],
    ])
    // The state never leaves its merge request for the next line.
    expect((await ui.find({ key: 'unit-mr-!482' }))?.text).toBe('!482open')
    expect(await ui.find({ key: 'pill-step' })).toBeDefined()
    expect(await ui.find({ key: 'work' })).toBeUndefined()
  })

  test('desktop: the last row lists the work in flight, says why edits are locked and ends with the limits', async ($, on) => {
    mock.store(on)
    const clock = engineBeneath(on, { usage: () => TIGHT })
    launchesAgent(on, 'rev-1')
    await startSession($)
    await reviewing($)
    await clock.advance(4 * 60_000)

    const ui = await mountStrip($)
    // One entry for the reviewer and the lock it holds.
    expect((await ui.find({ key: 'unit-task-rev-1' }))?.text).toBe('⟳ review 4m· edits locked')
    expect((await ui.find({ key: 'work' }))?.text).toBe('⟳ review 4m· edits locked5h23%week78%')
  })

  test('terminal: one line, with the background count and the lock as words', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    launchesAgent(on, 'rev-1')
    await startSession($)
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:task-intake' } as never)
    await reviewing($)

    const ui = await mountStrip($, 'terminal')
    expect(await textsOf(ui)).toEqual(['acme-api', '⎇ feat/ABC-12-status-strip', '● 2', '↑3 ↓1', '·', 'step task-intake', '·', 'bg 1', '·', 'locked', '·', 'ctx 50k (5%)'])
    expect(await ui.find({ key: 'work' })).toBeUndefined()
    expect(await ui.find({ key: 'pill-step' })).toBeUndefined()
  })

  test('a folder outside git draws its name and the usage', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { extra: argv => (argv.includes('rev-parse') ? { stdout: '', exitCode: 128 } : undefined), cwd: '/home/u/notes' })
    await $.session.start({ cwd: '/home/u/notes', surface: 'desktop', isInteractive: true })

    const ui = await mountStrip($)
    expect(await textsOf(ui)).toEqual(['notes', 'not a git repo', 'context', '50k (5%)'])
  })

  const TIGHT = {
    context: { window: 1_000_000, tokens: 910_000, percent: 91 },
    rateLimits: [
      { kind: 'five_hour', percentUsed: 23 },
      { kind: 'seven_day', percentUsed: 78 },
    ],
    promptCache: { isWarm: true, expiresAt: NOW + 47 * 60_000, ttl: '1h' as const },
  }

  test('desktop: the session closes the first row and the limits the last, at the right edge, each level as a bar in its color', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => TIGHT })
    await startSession($)

    const ui = await mountStrip($)
    const place = await ui.find({ key: 'place' })
    expect(place?.text).toBe('acme-api⎇ feat/ABC-12-status-strip● 2↑3 ↓1context910k (91%)cache47m')
    // With nothing in flight the last row is there for the limits alone.
    const work = await ui.find({ key: 'work' })
    expect(work?.text).toBe('5h23%week78%')
    // On a narrow window the left side of each row wraps beside the figures. It counts for its least room and not for its full text, so the
    // figures drop to a line of their own, still at the edge, only when that room is not there.
    for (const row of [place, work]) expect(row?.props).toMatchObject({ flexWrap: 'wrap', justifyContent: 'flex-end', alignItems: 'flex-start' })
    for (const key of ['here', 'in-flight']) {
      expect((await ui.find({ key }))?.props).toMatchObject({ width: 24, flexGrow: 1, flexShrink: 1, minWidth: 0, flexWrap: 'wrap' })
    }
    for (const key of ['session', 'limits']) {
      const figures = (await ui.find({ key }))?.props
      expect(figures).toMatchObject({ flexWrap: 'wrap', justifyContent: 'flex-end' })
      expect(figures?.flexGrow).toBeUndefined()
    }
    const fill = async (key: string) => (await ui.find({ key: `fill-${key}` }))?.props
    expect(await fill('context')).toMatchObject({ width: '91%', backgroundColor: 'error' })
    expect(await fill('seven_day')).toMatchObject({ width: '78%', backgroundColor: 'warning' })
    expect(await fill('five_hour')).toMatchObject({ width: '23%', backgroundColor: 'suggestion' })
    expect(await fill('cache')).toBeUndefined()
    expect((await ui.find({ type: 'Text', text: '910k (91%)' }))?.props.color).toBe('error')
  })

  test('terminal: the usage closes the line, a word and a figure each, in its color', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => TIGHT })
    await startSession($)

    const ui = await mountStrip($, 'terminal')
    expect((await textsOf(ui)).slice(-7)).toEqual(['ctx 910k (91%)', '·', 'cache 47m', '·', '5h 23%', '·', 'wk 78%'])
    expect((await ui.find({ type: 'Text', text: 'ctx 910k (91%)' }))?.props.color).toBe('error')
  })

  test('what the mods beneath draw stays under the strip; a survey takes the place of both', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { below: 'another mod' })
    await startSession($)

    expect(await textsOf(await mountStrip($))).toEqual(['acme-api', '⎇ feat/ABC-12-status-strip', '● 2', '↑3 ↓1', 'context', '50k (5%)', 'another mod'])
    const survey = await mountStrip($, 'desktop', true)
    expect(await survey.find({ key: 'simo-dev-status' })).toBeUndefined()
  })
})
