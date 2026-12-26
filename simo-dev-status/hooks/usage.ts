// What the session has used, as the strip shows it: pure rules, no engine calls.

import type { SessionMeasureInput, TurnUsage } from 'claude-code'

import type { Usage } from '../types'
import { resetAt } from './logic'

const MINUTE = 60_000
const WARN_AT = 75
const BAD_AT = 90
// Where the turns left are counted to, as a share of the window: past it a compaction is near.
const FULL_AT = 0.9
// Turn ends kept to average the growth of the context.
const FILLS_KEEP = 6

/** How long before the prompt cache expires the strip and the toast say so. */
export const CACHE_LEAD_MS = 2 * MINUTE

type Reading = Pick<Usage, 'tokens' | 'percent' | 'window' | 'limits' | 'cacheExpiresAt'>

/** What the strip keeps of the engine's figures. */
export const readingOf = ({ context, rateLimits, promptCache }: Pick<SessionMeasureInput, 'context' | 'rateLimits' | 'promptCache'>): Reading => ({
  tokens: context.tokens ?? null,
  percent: context.percent ?? null,
  window: context.window,
  limits: rateLimits,
  cacheExpiresAt: promptCache?.expiresAt ?? null,
})

/** The usage once its conversation is over: the limits are the account's and stay. */
export const forgetConversation = (usage: Usage): Usage => ({ ...usage, tokens: null, percent: null, cacheExpiresAt: null, fills: [], hit: null })

/** The share of a turn's cacheable input that the prompt cache served, as a whole percentage; null when there was none. */
export function hitShare(usage: Pick<TurnUsage, 'cache_read_input_tokens' | 'cache_creation_input_tokens'> | undefined): number | null {
  if (usage === undefined) return null
  const cached = usage.cache_read_input_tokens + usage.cache_creation_input_tokens

  return cached === 0 ? null : Math.round((usage.cache_read_input_tokens / cached) * 100)
}

/** The context's size at the last turn ends, oldest first. One smaller than the last (a compaction) starts over. */
export function nextFills(fills: readonly number[], tokens: number | null): number[] {
  if (tokens === null) return []
  const last = fills.at(-1)
  if (last === tokens) return [...fills]

  return last !== undefined && tokens < last ? [tokens] : [...fills, tokens].slice(-FILLS_KEEP)
}

/** Whole turns before the context is 90% full, at the average growth between the turn ends kept; null when unknown. */
export function turnsLeft(fills: readonly number[], tokens: number | null, window: number): number | null {
  const [first] = fills
  const last = fills.at(-1)
  if (tokens === null || first === undefined || last === undefined || fills.length < 2) return null
  const perTurn = (last - first) / (fills.length - 1)

  return Math.max(0, Math.floor((window * FULL_AT - tokens) / perTurn))
}

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** When a limit resets, in local time: the time today, the weekday within six days, else the date. */
export function resetText(at: number, now: number): string {
  const day = new Date(at)
  const time = `${String(day.getHours()).padStart(2, '0')}:${String(day.getMinutes()).padStart(2, '0')}`
  if (day.toDateString() === new Date(now).toDateString()) return `↻ ${time}`

  return at - now < 6 * 24 * 60 * MINUTE ? `↻ ${DAYS[day.getDay()]} ${time}` : `↻ ${day.getDate()} ${MONTHS[day.getMonth()]}`
}

/** One figure of the strip. `bar`: how full its bar is, 0 to 100; `detail`: only once the figure has a color. */
export type Figure = { key: string; label: string; short: string; value: string; bar?: number; color?: 'warning' | 'error'; detail?: string }

const UNKNOWN = '—'

// A percentage with its bar; past a threshold it takes a color and `detail`.
function level(percent: number, detail: string | null): Pick<Figure, 'value' | 'bar' | 'color' | 'detail'> {
  // Rounded down: 99.6% is not used up yet.
  const plain = { value: `${Math.floor(percent)}%`, bar: Math.min(percent, 100) }
  if (percent < WARN_AT) return plain

  return { ...plain, color: percent < BAD_AT ? 'warning' : 'error', ...(detail === null ? {} : { detail }) }
}

function contextFigure({ percent, tokens, window, fills }: Usage): Figure {
  const name = { key: 'context', label: 'context', short: 'ctx' }
  if (percent === null) return { ...name, value: UNKNOWN }
  const turns = turnsLeft(fills, tokens, window)
  const fill = level(percent, turns === null ? null : turns === 0 ? '<1 turn' : `~${turns} turn${turns === 1 ? '' : 's'}`)

  return { ...name, ...fill, value: tokens === null ? fill.value : `${Math.round(tokens / 1000)}k (${fill.value})` }
}

function cacheFigure(expiresAt: number, hit: number | null, now: number): Figure {
  const name = { key: 'cache', label: 'cache', short: 'cache' }
  const left = expiresAt - now
  if (left <= 0) return { ...name, value: 'expired', color: 'warning' }
  const value = `${Math.ceil(left / MINUTE)}m`

  return left > CACHE_LEAD_MS ? { ...name, value } : { ...name, value, color: 'warning', ...(hit === null ? {} : { detail: `hit ${hit}%` }) }
}

// The windows the engine's types name, in the order they are drawn. One of another kind is left out.
const LIMITS = [
  { key: 'five_hour', label: '5h', short: '5h' },
  { key: 'seven_day', label: 'week', short: 'wk' },
  { key: 'spend_limit', label: 'spend', short: 'spend' },
]

function limitFigures(limits: Usage['limits'], now: number): Figure[] {
  return LIMITS.flatMap(name => {
    const limit = limits.find(one => one.kind === name.key)
    if (limit === undefined) return []
    const resets = resetAt(limit)
    // The reading is from before the reset: nothing says how much of the new window is used.
    if (resets <= now) return [{ ...name, value: UNKNOWN }]

    return [{ ...name, ...level(limit.percentUsed, Number.isNaN(resets) ? null : resetText(resets, now)) }]
  })
}

export type UsageFigures = { session: Figure[]; limits: Figure[] }

/** What the strip shows: the session's own figures (context, cache) and the account's limits. */
export const usageFigures = (usage: Usage, now: number): UsageFigures => ({
  session: [contextFigure(usage), ...(usage.cacheExpiresAt === null ? [] : [cacheFigure(usage.cacheExpiresAt, usage.hit, now)])],
  limits: limitFigures(usage.limits, now),
})
