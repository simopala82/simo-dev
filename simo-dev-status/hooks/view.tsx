import type { ElementTable, RenderChildren } from 'claude-code'

import type { BgTask, MergeRequest, Place } from '../types'
import { elapsed, MR_STATE_LABEL, TASK_ICON } from './logic'
import type { Figure, UsageFigures } from './usage'

export type StripModel = {
  place: Place | null
  mrs: MergeRequest[]
  step: string | null
  isAutorun: boolean
  // The step of Claude's task list in progress; null: none.
  plan: string | null
  tasks: BgTask[]
  now: number
  // The task of the reviewer holding the edit lock; null: edits are not locked.
  lockedBy: string | null
  isGuardOff: boolean
  // Null: not read yet, or switched off.
  usage: UsageFigures | null
}

// One piece of a row: a link when it has an `href`, else text. A joined one stays on the line of the piece before it.
type Part = { key: string; text: string; href?: string; isBold?: boolean; isDim?: boolean; color?: string; isPill?: boolean; isJoined?: boolean }

// The least room, in characters, a row leaves at the left of its figures: with less, the text there would break inside its words.
const LEFT_MIN = 24

/** Where the session works: the tree, its branch and state, then the ticket and the merge requests. */
export function whereParts(place: Place | null, mrs: readonly MergeRequest[], isTerminal: boolean): Part[] {
  if (place === null) return []
  const parts: Part[] = []
  if (isTerminal || place.repo === null) {
    parts.push({ key: 'tree', text: place.repo === null ? place.folder : `${place.repo}/${place.folder}`, isBold: true })
  } else {
    parts.push({ key: 'repo', text: place.repo, isBold: true }, { key: 'in', text: '›', isDim: true }, { key: 'tree', text: place.folder })
  }
  if (!place.isRepo) return [...parts, { key: 'branch', text: 'not a git repo', isDim: true }]
  parts.push({ key: 'branch', text: place.branch === null ? `detached ${place.detachedAt ?? '?'}` : `⎇ ${place.branch}`, isDim: true })
  if (place.changed > 0) parts.push({ key: 'changed', text: `● ${place.changed}`, color: 'warning' })
  const sync = [place.ahead > 0 ? `↑${place.ahead}` : '', place.behind > 0 ? `↓${place.behind}` : ''].filter(Boolean).join(' ')
  if (sync !== '') parts.push({ key: 'sync', text: sync, isDim: true })
  if (place.ticket !== null && place.ticketUrl !== null) parts.push({ key: 'ticket', text: place.ticket, href: place.ticketUrl })
  for (const mr of mrs) {
    parts.push({ key: `mr-${mr.ref}`, text: mr.ref, href: mr.url })
    if (!isTerminal) parts.push({ key: `mr-state-${mr.ref}`, text: MR_STATE_LABEL[mr.state].text, color: MR_STATE_LABEL[mr.state].color, isJoined: true })
  }

  return parts
}

/** The flow's own state: the guards switched off for the turn, the step, autorun. */
export function flowParts(model: StripModel, isTerminal: boolean): Part[] {
  const parts: Part[] = []
  if (model.isGuardOff) parts.push({ key: 'guards-off', text: isTerminal ? 'guards off' : 'guards off this turn', color: 'warning' })
  if (model.place?.isRepo === true && model.step !== null) {
    parts.push({ key: 'step', text: isTerminal ? `step ${model.step}` : model.step.replace('/', ' › '), isPill: true })
  }
  if (model.isAutorun) parts.push({ key: 'autorun', text: 'autorun', color: 'magenta', isPill: true })

  return parts
}

/** The background tasks, one piece each while running or failed, the one that locks edits with its time and the lock; the finished ones by name only when there is one. */
export function taskParts(tasks: readonly BgTask[], lockedBy: string | null, now: number): Part[] {
  const parts: Part[] = tasks
    .filter(task => task.status !== 'done')
    .flatMap(task => {
      const text = `${TASK_ICON[task.status]} ${task.label}`
      if (task.id !== lockedBy) return [{ key: `task-${task.id}`, text, ...(task.status === 'failed' ? { color: 'error' } : {}) }]

      return [
        { key: `task-${task.id}`, text: `${text} ${elapsed(now - task.startedAt)}` },
        { key: 'locked', text: '· edits locked', color: 'error', isJoined: true },
      ]
    })
  const done = tasks.filter(task => task.status === 'done')
  const [only] = done
  if (done.length === 1 && only !== undefined) parts.push({ key: `task-${only.id}`, text: `${TASK_ICON.done} ${only.label}`, isDim: true })
  if (done.length > 1) parts.push({ key: 'tasks-done', text: `${TASK_ICON.done} ${done.length} done`, isDim: true })

  return parts
}

/** The strip: on desktop a row for the place and the flow, then one for the work in flight, with the session's usage and the account's limits at their right edge; on the terminal one line. */
export function strip(ui: ElementTable, isTerminal: boolean, model: StripModel, below: RenderChildren) {
  const { Box, Text, Link } = ui
  const draw = (part: Part) => {
    if (part.href !== undefined) return <Link key={part.key} href={part.href} label={part.text} />
    const text = (
      <Text key={part.key} bold={part.isBold === true} dimColor={part.isDim === true} {...(part.color === undefined ? {} : { color: part.color })}>
        {part.text}
      </Text>
    )

    return part.isPill === true && !isTerminal ? (
      <Box key={`pill-${part.key}`} backgroundColor="promptBorder" paddingX={1}>
        {text}
      </Box>
    ) : (
      text
    )
  }
  const where = whereParts(model.place, model.mrs, isTerminal)
  const flow = flowParts(model, isTerminal)
  const { session, limits } = model.usage ?? { session: [], limits: [] }
  const running = model.tasks.filter(task => task.status === 'running').length

  if (isTerminal) {
    const groups: Part[][] = [
      where.filter(part => part.href === undefined),
      ...where.filter(part => part.href !== undefined).map(part => [part]),
      ...flow.map(part => [part]),
      ...(running > 0 ? [[{ key: 'bg', text: `bg ${running}`, color: 'cyan' }]] : []),
      ...(model.lockedBy === null ? [] : [[{ key: 'locked', text: 'locked', color: 'error' }]]),
      ...[...session, ...limits].map(one => [{ key: `usage-${one.key}`, text: `${one.short} ${one.value}`, color: one.color }]),
    ].filter(group => group.length > 0)

    return (
      <Box key="simo-dev-status" flexDirection="column">
        <Box key="line" flexDirection="row" flexWrap="wrap" columnGap={1}>
          {groups.flatMap((group, i) => [...(i === 0 ? [] : [draw({ key: `dot-${i}`, text: '·', isDim: true })]), ...group.map(draw)])}
        </Box>
        {below}
      </Box>
    )
  }

  const inFlight = taskParts(model.tasks, model.lockedBy, model.now)
  const tasks: Part[] = [
    ...(model.plan === null ? [] : [{ key: 'plan', text: model.plan }]),
    ...(model.plan === null || inFlight.length === 0 ? [] : [{ key: 'plan-sep', text: '|', isDim: true }]),
    ...inFlight,
  ]

  const figure = (one: Figure) => (
    <Box key={`usage-${one.key}`} flexDirection="row" alignItems="center" columnGap={1}>
      {draw({ key: 'label', text: one.label, isDim: true })}
      {one.bar !== undefined && (
        <Box key="bar" width={5} height={0.3} backgroundColor="promptBorder">
          <Box key={`fill-${one.key}`} width={`${Math.round(one.bar)}%`} height={0.3} backgroundColor={one.color ?? 'suggestion'} />
        </Box>
      )}
      {draw({ key: 'value', text: one.value, color: one.color })}
      {one.detail !== undefined && draw({ key: 'detail', text: one.detail, isDim: true })}
    </Box>
  )
  // The figures that close a row. They stay on its first line while the left side has LEFT_MIN beside them, and what is there wraps, its last
  // pieces first. With less room they drop to a line of their own, still at the right edge.
  const atEdge = (key: string, figures: Figure[]) =>
    figures.length > 0 && (
      <Box key={key} flexDirection="row" flexWrap="wrap" justifyContent="flex-end" alignItems="center" columnGap={2}>
        {figures.map(figure)}
      </Box>
    )
  // Each piece with those joined to it, which wrap as one.
  const drawUnits = (parts: readonly Part[]) => {
    const units: Part[][] = []
    for (const part of parts) {
      if (part.isJoined === true) units.at(-1)?.push(part)
      else units.push([part])
    }

    return units.map(unit => (
      <Box key={`unit-${unit[0]?.key}`} flexDirection="row" alignItems="center" columnGap={1}>
        {unit.map(draw)}
      </Box>
    ))
  }

  return (
    <Box key="simo-dev-status" flexDirection="column">
      <Box key="rows" flexDirection="column" paddingX={1}>
        <Box key="place" flexDirection="row" flexWrap="wrap" justifyContent="flex-end" alignItems="flex-start" columnGap={2}>
          <Box key="here" flexDirection="row" flexWrap="wrap" width={LEFT_MIN} flexGrow={1} flexShrink={1} minWidth={0} alignItems="center" columnGap={1}>
            {drawUnits(where)}
            <Box key="flow" flexDirection="row" alignItems="center" columnGap={1}>
              {flow.map(draw)}
            </Box>
          </Box>
          {atEdge('session', session)}
        </Box>
        {(tasks.length > 0 || limits.length > 0) && (
          <Box key="work" flexDirection="row" flexWrap="wrap" justifyContent="flex-end" alignItems="flex-start" columnGap={2}>
            <Box key="in-flight" flexDirection="row" flexWrap="wrap" width={LEFT_MIN} flexGrow={1} flexShrink={1} minWidth={0} alignItems="center" columnGap={2}>
              {drawUnits(tasks)}
            </Box>
            {atEdge('limits', limits)}
          </Box>
        )}
      </Box>
      {below}
    </Box>
  )
}
