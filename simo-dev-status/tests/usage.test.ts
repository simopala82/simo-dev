import { describe, expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import type { Usage } from '../types'
import { CACHE_LEAD_MS, forgetConversation, hitShare, nextFills, readingOf, resetText, turnsLeft, usageFigures } from '../hooks/usage'
import { endTurn, engineBeneath, mountStrip, NOW, startSession, textsOf } from './harness'
import type { Figures } from './harness'

const MINUTE = 60_000
const at = (ms: number) => new Date(ms).toISOString()
const CALM: Usage = { tokens: 410_000, percent: 41, window: 1_000_000, limits: [], cacheExpiresAt: null, fills: [], hit: null }
const session = (usage: Partial<Usage>) => usageFigures({ ...CALM, ...usage }, NOW).session
const limits = (...list: Usage['limits']) => usageFigures({ ...CALM, limits: list }, NOW).limits

describe('a reading of the engine', () => {
  test('keeps the fill, the limits and the cache expiry; what is absent is null', () => {
    const limit = { kind: 'five_hour', percentUsed: 23.5, resetsAt: at(NOW) }
    expect(readingOf({ context: { window: 200_000, tokens: 5_000, percent: 3 }, rateLimits: [limit], promptCache: { isWarm: true, expiresAt: NOW, ttl: '1h' } })).toEqual({
      tokens: 5_000,
      percent: 3,
      window: 200_000,
      limits: [limit],
      cacheExpiresAt: NOW,
    })
    expect(readingOf({ context: { window: 200_000 }, rateLimits: [] })).toEqual({ tokens: null, percent: null, window: 200_000, limits: [], cacheExpiresAt: null })
  })

  test('a new conversation keeps the limits and forgets the rest', () => {
    const limit = { kind: 'five_hour', percentUsed: 23 }
    expect(forgetConversation({ ...CALM, limits: [limit], cacheExpiresAt: NOW, fills: [1, 2], hit: 80 })).toEqual({
      tokens: null,
      percent: null,
      window: 1_000_000,
      limits: [limit],
      cacheExpiresAt: null,
      fills: [],
      hit: null,
    })
  })
})

describe('the cached share of a turn', () => {
  test('is what was read over what was read and written', () => {
    expect(hitShare({ cache_read_input_tokens: 64, cache_creation_input_tokens: 36 })).toBe(64)
    expect(hitShare({ cache_read_input_tokens: 0, cache_creation_input_tokens: 10 })).toBe(0)
  })

  test('is unknown when the turn cached nothing or counted nothing', () => {
    expect(hitShare({ cache_read_input_tokens: 0, cache_creation_input_tokens: 0 })).toBeNull()
    expect(hitShare(undefined)).toBeNull()
  })
})

describe('the turns left', () => {
  test('come from the average growth of the last turns, up to 90% of the window', () => {
    expect(turnsLeft([100, 110, 130], 130, 200)).toBe(3)
    expect(turnsLeft([100, 110], 175, 200)).toBe(0)
    expect(turnsLeft([100, 110], 190, 200)).toBe(0)
  })

  test('are unknown before two turns, or before a first response', () => {
    expect(turnsLeft([], 100, 200)).toBeNull()
    expect(turnsLeft([100], 100, 200)).toBeNull()
    expect(turnsLeft([100, 110], null, 200)).toBeNull()
  })

  test('the fills kept are the last six; a smaller one (a compaction) starts over', () => {
    expect(nextFills([1, 2, 3, 4, 5, 6], 7)).toEqual([2, 3, 4, 5, 6, 7])
    expect(nextFills([100, 200], 50)).toEqual([50])
    expect(nextFills([100, 200], null)).toEqual([])
  })

  test('a turn that added nothing is no sample', () => {
    expect(nextFills([100, 200], 200)).toEqual([100, 200])
  })
})

describe('when a limit resets', () => {
  // Local times: the test holds in any time zone.
  const now = new Date(2026, 9, 2, 9, 0).getTime()
  const reset = (...day: [number, number, number, number, number]) => resetText(new Date(...day).getTime(), now)

  test('today by its time, within six days by its weekday, later by its date', () => {
    expect(reset(2026, 9, 2, 14, 5)).toBe('↻ 14:05')
    expect(reset(2026, 9, 3, 8, 0)).toBe('↻ Sat 08:00')
    expect(reset(2026, 9, 6, 9, 0)).toBe('↻ Tue 09:00')
    expect(reset(2026, 9, 9, 9, 0)).toBe('↻ 9 Oct')
    expect(reset(2026, 10, 1, 0, 0)).toBe('↻ 1 Nov')
  })
})

describe('the figures of the session', () => {
  test('context is its size and percentage alone until 75%, then a color, then a stronger one', () => {
    expect(session({})).toEqual([{ key: 'context', label: 'context', short: 'ctx', value: '410k (41%)', bar: 41 }])
    expect(session({ percent: 74 })[0]?.color).toBeUndefined()
    expect(session({ percent: 75 })[0]?.color).toBe('warning')
    expect(session({ percent: 89 })[0]?.color).toBe('warning')
    expect(session({ percent: 90 })[0]?.color).toBe('error')
  })

  test('the size is in whole thousands of tokens; without it the percentage stands alone', () => {
    expect(session({ tokens: 46_499, percent: 23.9 })[0]?.value).toBe('46k (23%)')
    expect(session({ tokens: 46_500, percent: 23.9 })[0]?.value).toBe('47k (23%)')
    expect(session({ tokens: null })[0]?.value).toBe('41%')
  })

  test('the turns left show past the threshold only, and only when known', () => {
    const fills = [700_000, 730_000, 760_000]
    expect(session({ percent: 76, tokens: 760_000, fills })[0]?.detail).toBe('~4 turns')
    expect(session({ percent: 86, tokens: 860_000, fills })[0]?.detail).toBe('~1 turn')
    expect(session({ percent: 91, tokens: 910_000, fills })[0]?.detail).toBe('<1 turn')
    expect(session({ percent: 76, tokens: 760_000 })[0]?.detail).toBeUndefined()
    expect(session({ percent: 41, fills })[0]?.detail).toBeUndefined()
  })

  test('before the first response the fill is a dash with no bar', () => {
    expect(session({ tokens: null, percent: null })).toEqual([{ key: 'context', label: 'context', short: 'ctx', value: '—' }])
  })

  test('the cache counts down in minutes, warns with its hit two minutes before, then says expired', () => {
    const cache = (left: number, hit: number | null = 64) => session({ cacheExpiresAt: NOW + left, hit })[1]
    expect(cache(47 * MINUTE)).toEqual({ key: 'cache', label: 'cache', short: 'cache', value: '47m' })
    expect(cache(2 * MINUTE + 1)?.value).toBe('3m')
    expect(cache(2 * MINUTE + 1)?.color).toBeUndefined()
    expect(cache(2 * MINUTE)).toEqual({ key: 'cache', label: 'cache', short: 'cache', value: '2m', color: 'warning', detail: 'hit 64%' })
    expect(cache(2 * MINUTE, null)?.detail).toBeUndefined()
    expect(cache(1)?.value).toBe('1m')
    expect(cache(0)).toEqual({ key: 'cache', label: 'cache', short: 'cache', value: 'expired', color: 'warning' })
  })

  test('nothing cached: no cache figure', () => {
    expect(session({}).map(figure => figure.key)).toEqual(['context'])
  })
})

describe('the figures of the limits', () => {
  const tomorrow = at(NOW + 24 * 60 * MINUTE)

  test('session, week, spend, in this order, whatever order they came in; an unknown one is left out', () => {
    const drawn = limits({ kind: 'spend_limit', percentUsed: 5 }, { kind: 'seven_day', percentUsed: 58 }, { kind: 'other', percentUsed: 9 }, { kind: 'five_hour', percentUsed: 23 })
    expect(drawn.map(figure => [figure.label, figure.short, figure.value])).toEqual([
      ['5h', '5h', '23%'],
      ['week', 'wk', '58%'],
      ['spend', 'spend', '5%'],
    ])
    expect(limits()).toEqual([])
  })

  test('the reset shows past the threshold only', () => {
    expect(limits({ kind: 'five_hour', percentUsed: 74.9, resetsAt: tomorrow })).toEqual([{ key: 'five_hour', label: '5h', short: '5h', value: '74%', bar: 74.9 }])
    const [week] = limits({ kind: 'seven_day', percentUsed: 96, resetsAt: tomorrow })
    expect(week?.color).toBe('error')
    expect(week?.detail).toBe(resetText(Date.parse(tomorrow), NOW))
    expect(limits({ kind: 'seven_day', percentUsed: 80 })[0]).toEqual({ key: 'seven_day', label: 'week', short: 'wk', value: '80%', bar: 80, color: 'warning' })
  })

  test('almost used up does not read as used up; an exceeded one fills its bar and no more', () => {
    expect(limits({ kind: 'five_hour', percentUsed: 99.6 })[0]?.value).toBe('99%')
    expect(limits({ kind: 'spend_limit', percentUsed: 130 })[0]).toEqual({ key: 'spend_limit', label: 'spend', short: 'spend', value: '130%', bar: 100, color: 'error' })
  })

  test('a limit whose reset has passed since the reading is unknown again', () => {
    expect(limits({ kind: 'five_hour', percentUsed: 96, resetsAt: at(NOW) })).toEqual([{ key: 'five_hour', label: '5h', short: '5h', value: '—' }])
  })
})

const figures = (percent: number, extra: Partial<Figures> = {}): Figures => ({ context: { window: 1_000_000, tokens: percent * 10_000, percent }, rateLimits: [], ...extra })
// The same with a prompt cache that expires in `left`.
const warm = (left: number, percent = 41) => figures(percent, { promptCache: { isWarm: true, expiresAt: NOW + left, ttl: '1h' } })

describe('usage in the session', () => {
  const measure = ($: Engine, now: Figures) => $.session.measure({ ...now, changed: ['context'] })
  // The session's figures, then the account's limits.
  const usageOf = async ($: Engine) => {
    const ui = await mountStrip($)
    const groups = [await ui.find({ key: 'session' }), await ui.find({ key: 'limits' })]

    return groups.flatMap(group => (group === undefined ? [] : [group.text])).join('|')
  }
  // A main turn that ends with `usage`.
  const turn = ($: Engine, turnId: string, read = 0, written = 0) =>
    endTurn($, turnId, 'answer', { usage: { model: 'm', input_tokens: 1, output_tokens: 1, cache_read_input_tokens: read, cache_creation_input_tokens: written } })

  test('is read when the session starts', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => figures(12, { rateLimits: [{ kind: 'five_hour', percentUsed: 23 }] }) })
    await startSession($)
    expect(await usageOf($)).toBe('context120k (12%)|5h23%')
  })

  test('follows each measurement', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => figures(12) })
    await startSession($)
    await measure($, figures(33, { rateLimits: [{ kind: 'seven_day', percentUsed: 58 }] }))
    expect(await usageOf($)).toBe('context330k (33%)|week58%')
  })

  test('is read again each minute, as requests inside a long turn move it', async ($, on) => {
    mock.store(on)
    let now = warm(10 * MINUTE)
    const clock = engineBeneath(on, { usage: () => now })
    await startSession($)
    expect(await usageOf($)).toContain('cache10m')
    now = warm(60 * MINUTE)
    await clock.advance(MINUTE)
    expect(await usageOf($)).toContain('cache59m')
  })

  test('the turns that end give the turns left and the hit', async ($, on) => {
    mock.store(on)
    let now = figures(80)
    engineBeneath(on, { usage: () => now })
    await startSession($)
    await turn($, 't1')
    now = warm(MINUTE, 84)
    await turn($, 't2', 90, 10)
    expect(await usageOf($)).toBe('context840k (84%)~1 turncache1mhit 90%')
  })

  test('a turn that counted no tokens keeps the hit of the one before', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => warm(MINUTE) })
    await startSession($)
    await turn($, 't1', 90, 10)
    await endTurn($, 't2', 'aborted')
    expect(await usageOf($)).toContain('hit 90%')
  })

  test("a subagent's end is no turn of the session", async ($, on) => {
    mock.store(on)
    let now = figures(80)
    engineBeneath(on, { usage: () => now })
    await startSession($)
    await turn($, 't1')
    now = figures(84)
    await endTurn($, 'a1', 'answer', { agentId: 'agent-1' })
    await measure($, now)
    expect(await usageOf($)).toBe('context840k (84%)')
  })

  test('a failed reading keeps the last one', async ($, on) => {
    mock.store(on)
    let isDown = false
    engineBeneath(on, { usage: () => figures(12), isUsageDown: () => isDown })
    await startSession($)
    isDown = true
    await endTurn($, 't1')
    expect(await usageOf($)).toBe('context120k (12%)')
  })

  test('/clear forgets the conversation and keeps the limits', async ($, on) => {
    mock.store(on)
    engineBeneath(on, { usage: () => ({ ...warm(47 * MINUTE), rateLimits: [{ kind: 'five_hour', percentUsed: 23 }] }) })
    await startSession($)
    expect(await usageOf($)).toBe('context410k (41%)cache47m|5h23%')
    await $.session.end({ reason: 'clear', sessionId: 'test-session' } as never)
    expect(await usageOf($)).toBe('context—|5h23%')
  })
})

describe('the warning before the cache expires', () => {
  const TOAST = 'prompt cache expires in 2 minutes'

  test('comes once, two minutes before', async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    const clock = engineBeneath(on, { toasts, usage: () => warm(10 * MINUTE) })
    await startSession($)
    await clock.advance(10 * MINUTE - CACHE_LEAD_MS - 1)
    expect(toasts).toEqual([])
    await clock.advance(1)
    expect(toasts).toEqual([TOAST])
    await clock.advance(20 * MINUTE)
    expect(toasts).toEqual([TOAST])
  })

  test('comes on time when the expiry falls between two of the minute reads, with one timer at a time', async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    let reads = 0
    const clock = engineBeneath(on, {
      toasts,
      usage: () => {
        reads += 1

        return warm(10 * MINUTE + 30_000)
      },
    })
    await startSession($)
    await clock.advance(8 * MINUTE + 29_999)
    expect(toasts).toEqual([])
    await clock.advance(1)
    expect(toasts).toEqual([TOAST])
    // The start, eight minutes, the timer.
    expect(reads).toBe(10)
  })

  test('says less when a session opens in the last minute', async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    engineBeneath(on, { toasts, usage: () => warm(MINUTE) })
    await startSession($)
    expect(toasts).toEqual(['prompt cache expires in a minute'])
  })

  test('waits when a request moved the expiry, and comes again for the new one', async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    let expiresIn = 10 * MINUTE
    const clock = engineBeneath(on, { toasts, usage: () => warm(expiresIn) })
    await startSession($)
    await clock.advance(7 * MINUTE + 30_000)
    expiresIn = 30 * MINUTE
    await clock.advance(MINUTE)
    expect(toasts).toEqual([])
    await clock.advance(20 * MINUTE)
    expect(toasts).toEqual([TOAST])
    expiresIn = 60 * MINUTE
    await clock.advance(35 * MINUTE)
    expect(toasts).toEqual([TOAST, TOAST])
  })

  test('does not come for a conversation that /clear ended', async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    let now: Figures = warm(10 * MINUTE)
    const clock = engineBeneath(on, { toasts, usage: () => now })
    await startSession($)
    now = { context: { window: 100 }, rateLimits: [] }
    await $.session.end({ reason: 'clear', sessionId: 'test-session' } as never)
    await clock.advance(20 * MINUTE)
    expect(toasts).toEqual([])
  })
})

describe('with usage off', () => {
  test('nothing is read, drawn or warned about', { options: { usage: false } }, async ($, on) => {
    mock.store(on)
    const toasts: string[] = []
    let reads = 0
    const clock = engineBeneath(on, {
      toasts,
      usage: () => {
        reads += 1

        return warm(5 * MINUTE, 95)
      },
    })
    await startSession($)
    await endTurn($, 't1')
    await clock.advance(20 * MINUTE)
    const ui = await mountStrip($)
    expect(await ui.find({ key: 'session' })).toBeUndefined()
    expect(await ui.find({ key: 'limits' })).toBeUndefined()
    expect((await textsOf(ui)).join(' ')).not.toContain('context')
    expect(toasts).toEqual([])
    expect(reads).toBe(0)
  })
})
