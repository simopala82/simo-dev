import { describe, expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

import type { Plan, PlanStep } from '../types'
import { NO_PLAN, planAfter, planIn, planText } from '../hooks/plan'
import { engineBeneath, launchesAgent, mountStrip, startSession } from './harness'

const UPDATE = 'mcp__ccd_turn__update_plan'
const WRAP_UP = 'mcp__ccd_turn__wrap_up'
const ITEMS = [
  { content: 'Read the code', status: 'completed' },
  { content: 'Write the fix', status: 'in_progress' },
  { content: 'Review and push', status: 'pending' },
]
const PLAN: Plan = { steps: ITEMS as PlanStep[], isClosed: false }
const statuses = (plan: Plan) => plan.steps.map(one => one.status)

describe('the plan after a call', () => {
  test('a list replaces the one before', () => {
    expect(planAfter(UPDATE, { items: ITEMS, intro: 'x', scope: 'first_task' }, NO_PLAN)).toEqual(PLAN)
    expect(planAfter(UPDATE, { items: ITEMS.slice(1) }, PLAN)).toEqual({ ...PLAN, steps: PLAN.steps.slice(1) })
  })

  test('advance ends the step in progress and starts the next pending one; past the last, none is left', () => {
    const second = planAfter(UPDATE, { advance: true }, PLAN)
    expect(statuses(second)).toEqual(['completed', 'completed', 'in_progress'])
    expect(statuses(planAfter(UPDATE, { advance: true }, second))).toEqual(['completed', 'completed', 'completed'])
  })

  test('done and start name steps from 1; a start ends no other step, as in the app', () => {
    expect(statuses(planAfter(UPDATE, { done: [2], start: 3 }, PLAN))).toEqual(['completed', 'completed', 'in_progress'])
    expect(statuses(planAfter(UPDATE, { start: 3 }, PLAN))).toEqual(['completed', 'in_progress', 'in_progress'])
    expect(statuses(planAfter(UPDATE, { done: [2] }, PLAN))).toEqual(['completed', 'completed', 'pending'])
    expect(planAfter(UPDATE, { start: 9 }, PLAN)).toEqual(PLAN)
  })

  test('the wrap-up closes it as it stands, and the next update opens it again', () => {
    const closed = planAfter(WRAP_UP, { recap: 'done' }, PLAN)
    expect(closed).toEqual({ ...PLAN, isClosed: true })
    expect(planText(closed)).toBeNull()
    expect(planText(planAfter(UPDATE, { advance: true }, closed))).toBe('Review and push (3/3)')
  })

  test('another tool leaves it alone', () => {
    expect(planAfter('Bash', { command: 'ls', advance: true }, PLAN)).toBe(PLAN)
  })

  test('an entry that is no step is left out, a list that is no list changes nothing', () => {
    expect(planAfter(UPDATE, { items: [...ITEMS, { content: 3, status: 'pending' }, { content: 'x', status: 'later' }, null] }, NO_PLAN)).toEqual(PLAN)
    expect(planAfter(UPDATE, { items: 'x' }, PLAN)).toEqual(PLAN)
  })
})

test('the text is the step in progress and its place in the list; without one there is none', () => {
  expect(planText(PLAN)).toBe('Write the fix (2/3)')
  expect(planText(NO_PLAN)).toBeNull()
  expect(planText(planAfter(UPDATE, { start: 3 }, PLAN))).toBe('Review and push (3/3)')
  expect(planText(planAfter(UPDATE, { done: [2] }, PLAN))).toBeNull()
})

const call = (tool: string, input: object, extra: object = {}) => ({ tool, input, text: 'ok', ...extra })
const PAST = [
  { role: 'user', text: 'go', toolUses: [] },
  { role: 'assistant', text: '', toolUses: [call(UPDATE, { items: ITEMS }), call('Bash', { command: 'ls' })] },
  { role: 'assistant', text: '', toolUses: [call(UPDATE, { advance: true })] },
  { role: 'assistant', text: '', toolUses: [call(UPDATE, { items: [] }, { isError: true }), call(WRAP_UP, {}, { text: undefined })] },
] as never[]

test('a transcript is replayed, without the calls that failed or got no answer', () => {
  expect(planText(planIn(PAST))).toBe('Review and push (3/3)')
  const closed = [...PAST.slice(0, 2), { role: 'assistant', text: '', toolUses: [call(WRAP_UP, {})] }] as never[]
  expect(planText(planIn(closed))).toBeNull()
  expect(planText(planIn([...closed, ...PAST.slice(2)]))).toBe('Review and push (3/3)')
})

describe('the step of the plan in the strip', () => {
  const answers = (on: On) => on('tool.call', () => ({ result: 'ok' }) as never)
  const update = ($: Engine, input: object) => $.tool.call({ tool: UPDATE, ...input } as never)
  const work = async ($: Engine) => (await (await mountStrip($)).find({ key: 'work' }))?.text

  test('has the last row to itself, follows the list, and is hidden from the wrap-up to the next update', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    answers(on)
    await startSession($)
    expect(await work($)).toBeUndefined()
    await update($, { items: ITEMS })
    expect(await work($)).toBe('Write the fix (2/3)')
    await $.tool.call({ tool: WRAP_UP, recap: 'done' } as never)
    expect(await work($)).toBeUndefined()
    await update($, { advance: true })
    expect(await work($)).toBe('Review and push (3/3)')
  })

  test('comes before the background tasks, set apart from them', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    launchesAgent(on, 'a-1')
    await startSession($)
    await update($, { items: ITEMS })
    await $.tool.call({ tool: 'Agent', description: 'look around', prompt: 'p', run_in_background: true } as never)
    expect((await (await mountStrip($)).find({ key: 'tasks' }))?.text).toBe('Write the fix (2/3)|⟳ look around')
  })

  test("a subagent's list, a denied call and a failed one move nothing", async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    let answer: object = { result: 'ok' }
    on('tool.call', () => answer as never)
    await startSession($)
    await update($, { items: ITEMS })
    await update($, { advance: true, agentId: 'agent-1' })
    answer = { deny: 'no' }
    await update($, { advance: true })
    answer = { result: 'boom', isError: true }
    await update($, { advance: true })
    expect(await work($)).toBe('Write the fix (2/3)')
  })

  test('the terminal line does not carry it', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    answers(on)
    await startSession($)
    await update($, { items: ITEMS })
    expect((await (await mountStrip($, 'terminal')).find({ key: 'line' }))?.text).not.toContain('Write the fix')
  })

  test('/clear drops it; a resume reads it back from the transcript', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    answers(on)
    let rows: never[] = []
    on('session.messages', () => ({ value: rows }))
    await startSession($)
    await update($, { items: ITEMS })
    await $.session.end({ reason: 'clear', sessionId: 'test-session' } as never)
    expect(await work($)).toBeUndefined()
    rows = PAST
    await $.session.end({ reason: 'resume', sessionId: 'test-session', resume: { id: 'other' } } as never)
    await $.turn.start({ text: 'hi', turnId: 't1' })
    expect(await work($)).toBe('Review and push (3/3)')
  })
})
