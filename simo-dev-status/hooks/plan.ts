// The task list Claude keeps in the desktop app: pure rules, no engine calls.

import type { SessionMessage } from 'claude-code'

import type { Plan, PlanStep } from '../types'

// The desktop app's own tools: one keeps the list, the other closes it at the end of a turn.
const UPDATE = 'mcp__ccd_turn__update_plan'
const WRAP_UP = 'mcp__ccd_turn__wrap_up'
const STATUSES: unknown[] = ['pending', 'in_progress', 'completed'] satisfies PlanStep['status'][]

const isStep = (one: unknown): one is PlanStep =>
  typeof one === 'object' && one !== null && 'content' in one && typeof one.content === 'string' && 'status' in one && STATUSES.includes(one.status)

/** Before Claude keeps any list. */
export const NO_PLAN: Plan = { steps: [], isClosed: false }

/**
 * The list after a tool call that went through. An update holds the whole list (`items`), or moves the one before,
 * also one a wrap-up closed: `advance` to the next step, or `done` and `start` by number, from 1. As in the app, a
 * `start` ends no other step.
 */
export function planAfter(tool: string, input: Record<string, unknown>, before: Plan): Plan {
  if (tool === WRAP_UP) return { ...before, isClosed: true }
  if (tool !== UPDATE) return before
  if (Array.isArray(input.items)) return { steps: input.items.filter(isStep).map(({ content, status }) => ({ content, status })), isClosed: false }
  const done: unknown[] = Array.isArray(input.done) ? input.done : []
  const ended = before.steps.map((one, i): PlanStep => (done.includes(i + 1) || (input.advance === true && one.status === 'in_progress') ? { ...one, status: 'completed' } : one))
  const next = input.advance === true ? ended.findIndex(one => one.status === 'pending') : typeof input.start === 'number' ? input.start - 1 : -1

  return { steps: ended.map((one, i): PlanStep => (i === next ? { ...one, status: 'in_progress' } : one)), isClosed: false }
}

/** The list a transcript leaves, from its main-loop calls that went through. */
export const planIn = (messages: readonly SessionMessage[]): Plan =>
  messages
    .flatMap(message => message.toolUses)
    .filter(use => use.text !== undefined && use.isError !== true)
    .reduce((plan, { tool, input }) => planAfter(tool, input, plan), NO_PLAN)

/** The step in progress and its place in the list (`Write the fix (2/3)`), the last one of several; null when there is none, or the list is closed. */
export function planText({ steps, isClosed }: Plan): string | null {
  const at = steps.findLastIndex(one => one.status === 'in_progress')

  return isClosed || at === -1 ? null : `${steps[at]?.content} (${at + 1}/${steps.length})`
}
