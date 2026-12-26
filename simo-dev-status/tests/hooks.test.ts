import { describe, expect, mock, test } from 'claude-code/testing'
import type { AgentInfo, On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

import { AUTORUN_IDLE_MS } from '../hooks/logic'
import { endTurn, engineBeneath, NOW, notify, REPO, startSession, typed } from './harness'
import type { Beneath } from './harness'

describe('worktree guard', () => {
  const WT = '/repo/acme-api/.worktrees/feat-x'
  type Guarded = {
    // Main paths check-ignore answers rc 0 for.
    ignored?: string[]
    // WT does not exist at the first fs.exists, as during the `git worktree add` naming it.
    isNewTree?: boolean
    // What --git-common-dir answers; a bare repo's has no `/.git` tail.
    commonDir?: string
    runs?: { argv: readonly string[]; env?: Record<string, string> }[]
    // Overrides the fs.exists answer.
    exists?: (path: string) => boolean
    drop?: string
    cwd?: string
  }
  // The main checkout owning WT is /repo/acme-api unless commonDir says otherwise.
  const guarded = (on: On, { ignored = [], isNewTree = false, commonDir = '/repo/acme-api/.git', runs, exists, drop, cwd }: Guarded = {}) => {
    let wtChecks = 0
    return engineBeneath(on, {
      runs,
      drop,
      cwd,
      exists: exists ?? (path => (path === WT ? (wtChecks += 1) > 1 || !isNewTree : true)),
      extra: argv => {
        if (argv.includes('--git-common-dir')) return { stdout: `${commonDir}\n` }
        if (argv.includes(WT) && argv.includes('--show-toplevel')) return { stdout: `${WT}\n` }
        if (argv.includes('check-ignore')) return { stdout: '', exitCode: ignored.some(p => argv.includes(p)) ? 0 : 1 }
        return undefined
      },
    })
  }
  const denyOf = (answer: unknown) => (answer as { deny?: string }).deny ?? ''
  // Records which tool calls reached the engine.
  const reached = (on: On) => {
    const tools: string[] = []
    on('tool.call', ($, e) => {
      tools.push(e.tool)
      return { result: 'ok' } as never
    })
    return tools
  }
  const enterWorktree = ($: Engine) => $.tool.call({ tool: 'Bash', command: `git -C ${WT} status` } as never)
  const edit = (file_path: string, agentId?: string) => ({ tool: 'Edit', file_path, old_string: 'a', new_string: 'b', ...(agentId ? { agentId } : {}) }) as never

  test('denies an Edit on the main checkout and names the worktree twin', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    const answer = await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(denyOf(answer)).toContain(`${WT}/hooks/a.ts`)
    expect(denyOf(answer)).toContain('#main-ok')
    expect(tools).not.toContain('Edit')
  })

  // A desktop-app tree inside the main checkout, followed only while its git dir holds the marker.
  const DT = '/repo/acme-api/.claude/worktrees/brave-x'
  const DT_MARKER = '/repo/acme-api/.git/worktrees/brave-x/claude-desktop-worktree'
  // isGitDirDown: `git rev-parse --absolute-git-dir` fails, so the marker cannot be looked up.
  const desktop = (on: On, isMarked: boolean, isGitDirDown = false) =>
    engineBeneath(on, {
      exists: path => isMarked || path !== DT_MARKER,
      extra: argv => {
        if (argv.includes('--git-common-dir')) return { stdout: '/repo/acme-api/.git\n' }
        if (argv.includes('--absolute-git-dir')) return isGitDirDown ? { stdout: '', exitCode: 128 } : { stdout: '/repo/acme-api/.git/worktrees/brave-x\n' }
        if (argv.includes(DT) && argv.includes('--show-toplevel')) return { stdout: `${DT}\n` }
        if (argv.includes('check-ignore')) return { stdout: '', exitCode: 1 }
        return undefined
      },
    })

  test('a marked desktop-app tree arms the guard, and its own files go through', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    desktop(on, true)
    const tools = reached(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C ${DT} status` } as never)
    const answer = await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(denyOf(answer)).toContain(`${DT}/hooks/a.ts`)
    await $.tool.call(edit(`${DT}/hooks/a.ts`))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('an unmarked .claude/worktrees tree is not followed', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    desktop(on, false)
    const tools = reached(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C ${DT} status` } as never)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('a .claude/worktrees tree whose git dir git cannot name is not followed', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    desktop(on, true, true)
    const tools = reached(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C ${DT} status` } as never)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('denies a Write reached through the ~/.claude symlink', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    const answer = await $.tool.call({ tool: 'Write', file_path: '/home/.claude/reference/notes.md', content: 'x' } as never)
    expect(denyOf(answer)).toContain(`${WT}/.claude/reference/notes.md`)
    expect(tools).not.toContain('Write')
  })

  test('lets through a gitignored main path, a worktree path, and anything before a worktree is known', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on, { ignored: ['/repo/acme-api/.claude/state/s.json'] })
    const tools = reached(on)
    await startSession($)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    await enterWorktree($)
    await $.tool.call({ tool: 'Write', file_path: '/repo/acme-api/.claude/state/s.json', content: 'x' } as never)
    await $.tool.call(edit(`${WT}/hooks/a.ts`))
    expect(tools).toEqual(['Edit', 'Bash', 'Write', 'Edit'])
  })

  test('a Read of the main checkout goes through with a note naming the twin', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    const answer = await $.tool.call({ tool: 'Read', file_path: '/repo/acme-api/hooks/a.ts' } as never)
    expect(tools).toContain('Read')
    expect(((answer as { context?: readonly string[] }).context ?? []).join('')).toContain(`${WT}/hooks/a.ts`)
  })

  test("denies a subagent's Edit too", { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts', 'sub-1'))
    expect(tools).not.toContain('Edit')
  })

  test('denies a git call without -C while the session cwd is the main checkout', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    const answer = await $.tool.call({ tool: 'Bash', command: 'git status' } as never)
    expect(denyOf(answer)).toContain(`git -C "${WT}"`)
    await $.tool.call({ tool: 'Bash', command: `cd ${WT} && git status` } as never)
    await $.tool.call({ tool: 'Bash', command: 'ls -la' } as never)
    expect(tools).toEqual(['Bash', 'Bash', 'Bash'])
  })

  test('a cd away from the worktree is checked even when the session sits in it', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on, { cwd: WT })
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.tool.call({ tool: 'Bash', command: 'git status' } as never)
    const answer = await $.tool.call({ tool: 'Bash', command: 'cd /repo/acme-api && git commit -am x' } as never)
    expect(denyOf(answer)).toContain('git -C')
    expect(tools).toEqual(['Bash', 'Bash'])
  })

  test('arms once the worktree exists when the call naming it was the one creating it', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on, { isNewTree: true })
    const tools = reached(on)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C /repo/acme-api worktree add ${WT} -b feat/x origin/master` } as never)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash'])
  })

  test('asks git once for a worktree with no main checkout, and lets everything through', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    const runs: { argv: readonly string[]; env?: Record<string, string> }[] = []
    guarded(on, { commonDir: '/repo/bare.git', runs })
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    await $.tool.call(edit('/repo/acme-api/hooks/b.ts'))
    expect(tools).toEqual(['Bash', 'Edit', 'Edit'])
    expect(runs.filter(r => r.argv.includes('--git-common-dir')).length).toBe(1)
  })

  test('a standalone clone under .worktrees/ is its own main checkout: nothing to guard', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on, { commonDir: `${WT}/.git` })
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.tool.call(edit(`${WT}/hooks/a.ts`))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('guards a NotebookEdit like an Edit', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    const answer = await $.tool.call({ tool: 'NotebookEdit', notebook_path: '/repo/acme-api/nb.ipynb', new_source: 'x' } as never)
    expect(denyOf(answer)).toContain(`${WT}/nb.ipynb`)
    expect(tools).toEqual(['Bash'])
  })

  test('stands down once the followed worktree is removed', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    let isRemoved = false
    guarded(on, { exists: path => !(isRemoved && path === WT) })
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    // `git worktree remove` ran; the band forgets the tree only at the next turn.complete.
    isRemoved = true
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('#main-ok turns the guard off until that turn completes', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await typed($, 'add the note to the main checkout #main-ok', 't1')
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer' })
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('#main-ok typed during a running turn holds for that turn only', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.turn.start({ text: 'go on', turnId: 't1' })
    await $.prompt.submit({ text: '#main-ok', origin: { kind: 'composer' }, wait: false, turnId: 't1' } as never)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer' })
    // Fail-closed: if that prompt opened a turn of its own instead, the user retypes the token there.
    await $.turn.start({ text: '#main-ok', turnId: 't2' })
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash', 'Edit'])
  })

  test('#main-ok delivered into the running turn does not carry to an unrelated later turn', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.turn.start({ text: 'go on', turnId: 't1' })
    // The token alone, as the deny message asks for it.
    await $.prompt.submit({ text: '#main-ok', origin: { kind: 'composer' }, wait: false, turnId: 't1' } as never)
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer' })
    // A notification quoting a deny, so its text carries the token too.
    await $.turn.start({ text: '<task-notification><result>denied: add #main-ok to the prompt</result></task-notification>', turnId: 't2' })
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't2', reason: 'answer' })
    await typed($, 'fix the typo', 't3')
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash'])
  })

  test('/clear turns the guards back on', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.prompt.submit({ text: '/compact keep it short #main-ok', origin: { kind: 'composer' }, wait: false } as never)
    await $.session.end({ reason: 'clear', sessionId: 'test-session', resume: { id: 'test-session' } } as never)
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash'])
  })

  test('a dropped prompt with #main-ok turns nothing off', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on, { drop: 'refused by another plugin' })
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    await $.prompt.submit({ text: 'add the note #main-ok', origin: { kind: 'composer' }, wait: false } as never)
    await $.turn.start({ text: 'something else', turnId: 't1' })
    await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    expect(tools).toEqual(['Bash'])
  })

  test('#main-ok quoted by a notification or another agent turns nothing off', { options: { worktreeGuard: true } }, async ($, on) => {
    mock.store(on)
    guarded(on)
    const tools = reached(on)
    await startSession($)
    await enterWorktree($)
    for (const kind of ['task-notification', 'peer']) {
      await $.prompt.submit({ text: `<task-notification><result>denied: add #main-ok to the prompt</result></task-notification>`, origin: { kind }, wait: false } as never)
      await $.turn.start({ text: 'denied: add #main-ok to the prompt', turnId: kind })
      await $.tool.call(edit('/repo/acme-api/hooks/a.ts'))
    }
    expect(tools).toEqual(['Bash'])
  })
})


describe('code reviewer', () => {
  // What the Agent tool decided before the spawn; the hook may rewrite `background`.
  const spawn = (subagentType: string, background: boolean) =>
    ({ tool_use_id: 'tu-1', prompt: 'p', description: 'review', subagentType, provider: { plugin: 'engine', tier: 'core' }, parentModel: 'claude-opus-5-5', background, fork: false }) as never

  test('spawns simo-dev:code-reviewer in the foreground; other agents keep their choice', async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    const seen: boolean[] = []
    on('agent.spawn', ($, e) => {
      seen.push(e.background)
      return { model: 'claude-opus-5-5', agentId: 'a1' }
    })
    await startSession($)
    await $.agent.spawn(spawn('simo-dev:code-reviewer', true))
    await $.agent.spawn(spawn('simo-dev:code-reviewer', false))
    await $.agent.spawn(spawn('Explore', true))
    expect(seen).toEqual([false, false, true])
  })

  test('with the edit lock off, the reviewer keeps the background it was given', { options: { editLock: false } }, async ($, on) => {
    mock.store(on)
    engineBeneath(on)
    const seen: boolean[] = []
    on('agent.spawn', ($, e) => {
      seen.push(e.background)
      return { model: 'claude-opus-5-5', agentId: 'a1' }
    })
    await startSession($)
    await $.agent.spawn(spawn('simo-dev:code-reviewer', true))
    expect(seen).toEqual([true])
  })

  // Where the spawn stays in the background anyway (a 2.1.288 terminal session ignores the rewrite).
  const reviewing = (on: On) => {
    const tools: string[] = []
    on('tool.call', ($, e) => {
      tools.push(e.tool)
      if (e.tool !== 'Agent') return { result: 'ok' } as never
      const agentId = (e as { subagent_type?: string }).subagent_type === 'simo-dev:code-reviewer' ? 'rev-1' : 'exp-1'
      return { result: { status: 'async_launched', agentId, description: 'd', prompt: 'p' } } as never
    })
    return tools
  }
  const edit = { tool: 'Edit', file_path: '/repo/acme-api/a.ts', old_string: 'a', new_string: 'b' } as never
  const done = ($: Engine, id: string) =>
    $.prompt.submit({ text: `<task-notification>\n<task-id>${id}</task-id>\n<status>completed</status>\n</task-notification>`, origin: { kind: 'task-notification' }, wait: false } as never)

  // Files of /repo/acme-api, .claude/state/ ignored; /tmp is no repo.
  const reviewEngine = (on: On) =>
    engineBeneath(on, {
      extra: argv => {
        if (argv.includes('check-ignore')) return { stdout: '', exitCode: argv.some(a => a.includes('/.claude/state/')) ? 0 : 1 }
        if (argv.includes('rev-parse') && argv.some(a => a.startsWith('/tmp'))) return { stdout: '', exitCode: 128 }
        return undefined
      },
    })

  test('denies edits while a background review runs, until its notification', async ($, on) => {
    mock.store(on)
    reviewEngine(on)
    const tools = reviewing(on)
    await startSession($)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
    const answer = await $.tool.call(edit)
    expect((answer as { deny?: string }).deny ?? '').toContain('For the caller')
    // Quoted, so a pasted deny does not turn the guards off.
    expect((answer as { deny?: string }).deny ?? '').toContain('`#main-ok`')
    await $.tool.call({ tool: 'Write', file_path: '/repo/acme-api/b.ts', content: 'x', agentId: 'sub-1' } as never)
    await done($, 'rev-1')
    await $.tool.call(edit)
    expect(tools).toEqual(['Agent', 'Edit'])
  })

  for (const [how, stop] of [
    ['its notification', ($: Engine) => notify($, 'rev-1', 'killed')],
    ['the end of its turn', ($: Engine) => endTurn($, 'x', 'aborted', { agentId: 'rev-1' })],
  ] as const) {
    test(`a review that was stopped lets edits through, from ${how}`, async ($, on) => {
      mock.store(on)
      reviewEngine(on)
      const tools = reviewing(on)
      await startSession($)
      await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
      await $.tool.call(edit)
      expect(tools).toEqual(['Agent'])
      await stop($)
      await $.tool.call(edit)
      expect(tools).toEqual(['Agent', 'Edit'])
    })
  }

  test('another background agent, or #main-ok, lets edits through', async ($, on) => {
    mock.store(on)
    reviewEngine(on)
    const tools = reviewing(on)
    await startSession($)
    await $.tool.call({ tool: 'Agent', subagent_type: 'Explore', prompt: 'p', description: 'look' } as never)
    await $.tool.call(edit)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
    await typed($, 'apply the fix anyway #main-ok', 't1')
    await $.tool.call(edit)
    expect(tools).toEqual(['Agent', 'Edit', 'Agent', 'Edit'])
  })

  test('a file outside any repo is not held by a review', async ($, on) => {
    mock.store(on)
    reviewEngine(on)
    const tools = reviewing(on)
    await startSession($)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
    await $.tool.call({ tool: 'Write', file_path: '/tmp/claude_x/a.py', content: 'x' } as never)
    await $.tool.call({ tool: 'Write', file_path: '/repo/acme-api/.claude/state/s.json', content: 'x' } as never)
    expect(tools).toEqual(['Agent', 'Write', 'Write'])
  })

  test('a review lock lapses after 30 minutes, and /clear drops it', async ($, on) => {
    mock.store(on)
    const clock = reviewEngine(on)
    const tools = reviewing(on)
    await startSession($)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
    await clock.advance(30 * 60_000 + 1000)
    await $.tool.call(edit)
    await $.tool.call({ tool: 'Agent', subagent_type: 'simo-dev:code-reviewer', prompt: 'p', description: 'review' } as never)
    await $.session.end({ reason: 'clear', sessionId: 'test-session', resume: { id: 'test-session' } } as never)
    await $.tool.call(edit)
    expect(tools).toEqual(['Agent', 'Edit', 'Agent', 'Edit'])
  })
})


describe('autorun watchdog', () => {
  const T = NOW
  const AUTORUN_TURN = '<command-message>simo-dev:autorun-task-intake</command-message>\n<command-name>/simo-dev:autorun-task-intake</command-name>'
  const RESUME = 'simo-dev:autorun-task-intake (host watchdog re-fire, not a user message)'
  // What agent.list answers for one agent: the watchdog reads its type and status alone.
  const agent = (id: string, type: string, status: 'running' | 'completed') => ({ id, description: id, type, status }) as AgentInfo

  async function autorunSession($: Engine, on: On, limits: Beneath['limits'] = []) {
    mock.store(on)
    const submits: string[] = []
    const toasts: string[] = []
    const runs: { argv: readonly string[] }[] = []
    // What the engine answers beneath the plugin; a test flips these mid-run.
    const state = {
      status: 'active',
      exitCode: 0,
      isRepo: true,
      isUsageDown: false,
      isDropped: false,
      isRejected: false,
      isAgentsDown: false,
      agents: [] as AgentInfo[],
    }
    const clock = engineBeneath(on, {
      toasts,
      runs,
      limits,
      isUsageDown: () => state.isUsageDown,
      agents: () => {
        if (state.isAgentsDown) throw new Error('agents down')
        return state.agents
      },
      extra: argv => {
        if (argv.join(' ').includes('autorun_state.py')) return { stdout: `${state.status}\n`, exitCode: state.exitCode }
        if (!state.isRepo && argv.includes('--show-toplevel')) return { stdout: '', exitCode: 128 }
        return undefined
      },
      submit: e => {
        submits.push(e.text)
        if (state.isRejected) throw new Error('submit failed')

        return state.isDropped ? { drop: 'blocked' } : { text: e.text, origin: e.origin }
      },
    })
    await startSession($)

    // How many times autorun_state.py ran so far: followPlace runs it too, on session start and after each main turn.
    const autorunRuns = () => runs.filter(run => run.argv.join(' ').includes('autorun_state.py')).length

    return { clock, submits, toasts, state, autorunRuns, runs }
  }

  test('resumes an idle autorun session after the idle time, not before', async ($, on) => {
    const { clock, submits, toasts, autorunRuns, runs } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS - 60_000)
    expect(submits).toEqual([])
    const before = autorunRuns()
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
    expect(toasts).toContain('autorun: resumed after 65m idle')
    // The watchdog's own question, like the refresh's, is about the followed tree.
    const asked = runs.filter(run => run.argv.join(' ').includes('autorun_state.py')).map(run => run.argv.slice(2).join(' '))
    expect(asked.slice(before)).toEqual([`status --repo ${REPO}`])
  })

  test('a Skill call to simo-dev:autorun-task-intake arms it too', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: 'go autorun', turnId: 't1' })
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:autorun-task-intake' } as never)
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME])
  })

  test('never resumes while a turn is open', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await $.turn.start({ text: '', turnId: 't2' })
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
  })

  test('one resume while it is pending, another once it is as old as the idle time', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    await clock.advance(AUTORUN_IDLE_MS - 60_000)
    expect(submits).toEqual([RESUME])
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME, RESUME])
  })

  test('a subagent turn ending does not restart the idle count', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS - 5 * 60_000)
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 'sub', reason: 'answer', agentId: 'a1' } as never)
    await clock.advance(5 * 60_000)
    expect(submits).toEqual([RESUME])
  })

  test("a subagent turn ending under the parent's turn id leaves that turn open", async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await $.turn.start({ text: '', turnId: 't2' })
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't2', reason: 'answer', agentId: 'a1' } as never)
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
  })

  test('an interrupted main turn drops the watchdog until simo-dev:autorun-task-intake runs again', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: true, turnId: 't1', reason: 'aborted' } as never)
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't2' })
    await endTurn($, 't2')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME])
  })

  test('waits while a subagent still runs, not for a teammate', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.agents = [agent('a1', 'general-purpose', 'running'), agent('m1', 'teammate', 'running')]
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    state.agents = [agent('a1', 'general-purpose', 'completed'), state.agents[1]!]
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
  })

  test('a prompt on its way in restarts the idle count before its turn starts', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS - 60_000)
    await $.prompt.submit({ text: 'back' } as never)
    await clock.advance(60_000)
    expect(submits).toEqual(['back'])
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual(['back', RESUME])
  })

  test('a message the user types drops the watchdog until simo-dev:autorun-task-intake runs again', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await $.prompt.submit({ text: 'quick question', origin: { kind: 'composer' } } as never)
    await $.turn.start({ text: 'quick question', turnId: 't2' })
    await endTurn($, 't2')
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual(['quick question'])
    await $.prompt.submit({ text: AUTORUN_TURN, origin: { kind: 'composer' } } as never)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't3' })
    await endTurn($, 't3')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual(['quick question', AUTORUN_TURN, RESUME])
  })

  // The skill answers a message and keeps driving: its turn then ends with `arm`, which takes over again.
  test('after a typed message, a main-loop autorun_state.py arm that went through re-arms the watchdog', async ($, on) => {
    let beneath: { result: string; isError?: boolean } | { deny: string } = { result: 'ok' }
    on('tool.call', () => beneath as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    const ARM = 'python3 "$R/lib/autorun_state.py" arm --repo /r'
    const answered = async (turnId: string, calls: () => Promise<unknown>) => {
      await $.prompt.submit({ text: 'quick question', origin: { kind: 'composer' } } as never)
      await $.turn.start({ text: 'quick question', turnId })
      await calls()
      await endTurn($, turnId)
    }
    // Neither a mention of the script, a ScheduleWakeup, a failed nor a denied arm takes over.
    await answered('t2', async () => {
      await $.tool.call({ tool: 'Bash', command: "rg -n 'autorun_state.py arm' lib/" } as never)
      await $.tool.call({ tool: 'Bash', command: `rg -n 'python3 "$R/lib/autorun_state.py" arm' lib/` } as never)
      await $.tool.call({ tool: 'Bash', command: 'echo python3 autorun_state.py arm' } as never)
      await $.tool.call({ tool: 'ScheduleWakeup', delaySeconds: 1800, prompt: 'simo-dev:autorun-task-intake' } as never)
      beneath = { result: 'boom', isError: true }
      await $.tool.call({ tool: 'Bash', command: ARM } as never)
      beneath = { deny: 'no' }
      await $.tool.call({ tool: 'Bash', command: ARM } as never)
      beneath = { result: 'ok' }
    })
    await $.tool.call({ tool: 'Bash', command: ARM, agentId: 'a1' } as never)
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual(['quick question'])
    // The skill's own shape: the R= prelude, then the call on its own line (here indented, by an absolute interpreter).
    const PRELUDE = 'R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/x"\n  /usr/bin/'
    await answered('t3', () => $.tool.call({ tool: 'Bash', command: PRELUDE + ARM } as never))
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual(['quick question', 'quick question', RESUME])
  })

  test('a resumed turn that does not run simo-dev:autorun-task-intake drops the watchdog; one that does keeps it', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME])
    await $.turn.start({ text: RESUME, turnId: 't2' })
    await $.tool.call({ tool: 'Skill', skill: 'simo-dev:autorun-task-intake' } as never)
    await endTurn($, 't2')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
    await $.turn.start({ text: RESUME, turnId: 't3' })
    await endTurn($, 't3')
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
  })

  test('a resumed turn that dies on an API error keeps the watchdog for the next try', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    await $.turn.start({ text: RESUME, turnId: 't2' })
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't2', reason: 'error' } as never)
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
  })

  test('a resumed turn that re-arms ScheduleWakeup, or types /simo-dev:autorun-task-intake, keeps the watchdog', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    await $.turn.start({ text: RESUME, turnId: 't2' })
    await $.tool.call({ tool: 'ScheduleWakeup', delaySeconds: 1800, prompt: 'simo-dev:autorun-task-intake', reason: 'net' } as never)
    await endTurn($, 't2')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't3' })
    await endTurn($, 't3')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME, RESUME])
  })

  test('a dropped resume leaves no pending turn behind', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    state.isDropped = true
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    // A task notification, not the resume: the model goes on without calling the skill.
    await $.turn.start({ text: 'task done', turnId: 't2' })
    await endTurn($, 't2')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
  })

  for (const way of ['dropped', 'rejected'] as const) {
    test(`a resume ${way} every time is retried once per idle period, not every minute`, async ($, on) => {
      const { clock, submits, state } = await autorunSession($, on)
      if (way === 'dropped') state.isDropped = true
      else state.isRejected = true
      await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
      await endTurn($, 't1')
      await clock.advance(AUTORUN_IDLE_MS)
      await clock.advance(5 * 60_000)
      expect(submits).toEqual([RESUME])
      await clock.advance(AUTORUN_IDLE_MS)
      expect(submits).toEqual([RESUME, RESUME])
    })
  }

  test('only an autorun_state.py arm or a ScheduleWakeup settles a resumed turn, not the stop-check nor a loop stop', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    await $.turn.start({ text: RESUME, turnId: 't2' })
    await $.tool.call({ tool: 'Bash', command: 'python3 "$R/lib/autorun_state.py" arm --repo /r' } as never)
    await endTurn($, 't2')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
    await $.turn.start({ text: RESUME, turnId: 't3' })
    await $.tool.call({ tool: 'Bash', command: 'python3 "$R/lib/autorun_state.py" is-stopped --repo /r' } as never)
    await $.tool.call({ tool: 'ScheduleWakeup', stop: true } as never)
    await endTurn($, 't3')
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME])
  })

  // An SDK host's own automated prompts (a CI monitor, an auto-resume) arrive as sdk too: not the user.
  for (const kind of ['task-notification', 'sdk'] as const) {
    test(`a ${kind} prompt does not drop the watchdog`, async ($, on) => {
      const { clock, submits } = await autorunSession($, on)
      await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
      await endTurn($, 't1')
      await $.prompt.submit({ text: 'event', origin: { kind } } as never)
      await $.turn.start({ text: 'event', turnId: 't2' })
      await endTurn($, 't2')
      await clock.advance(AUTORUN_IDLE_MS)
      expect(submits).toEqual(['event', RESUME])
    })
  }

  test('three autorun turns in a row that die on an error drop the watchdog', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    for (const turnId of ['r1', 'r2', 'r3']) {
      await clock.advance(AUTORUN_IDLE_MS)
      await $.turn.start({ text: RESUME, turnId })
      await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId, reason: 'error' } as never)
    }
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME, RESUME])
  })

  test('an error count is in a row: an answered turn in between starts it again', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    const resumed = async (turnId: string, reason: 'error' | 'answer') => {
      await clock.advance(AUTORUN_IDLE_MS)
      await $.turn.start({ text: RESUME, turnId })
      if (reason === 'answer') await $.tool.call({ tool: 'Skill', skill: 'simo-dev:autorun-task-intake' } as never)
      await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId, reason } as never)
    }
    await resumed('r1', 'error')
    await resumed('r2', 'error')
    await resumed('r3', 'answer')
    await resumed('r4', 'error')
    await resumed('r5', 'error')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toHaveLength(6)
  })

  test('an error count does not survive a disarm and an answered turn before the next arm', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    for (const turnId of ['r1', 'r2']) {
      await clock.advance(AUTORUN_IDLE_MS)
      await $.turn.start({ text: RESUME, turnId })
      await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId, reason: 'error' } as never)
    }
    await $.prompt.submit({ text: 'hi', origin: { kind: 'composer' } } as never)
    await $.turn.start({ text: 'hi', turnId: 'u1' })
    await endTurn($, 'u1')
    await $.prompt.submit({ text: AUTORUN_TURN, origin: { kind: 'composer' } } as never)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 'u2' })
    await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 'u2', reason: 'error' } as never)
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME, 'hi', AUTORUN_TURN, RESUME])
  })

  // A typed message starts the count again, however its own turn ends; a typed /simo-dev:autorun-task-intake included.
  for (const between of ['a user turn that also errors', 'none']) {
    test(`an error count does not survive a typed message (${between})`, async ($, on) => {
      const { clock, submits } = await autorunSession($, on)
      await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
      await endTurn($, 't1')
      for (const turnId of ['r1', 'r2']) {
        await clock.advance(AUTORUN_IDLE_MS)
        await $.turn.start({ text: RESUME, turnId })
        await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId, reason: 'error' } as never)
      }
      if (between !== 'none') {
        await $.prompt.submit({ text: 'hi', origin: { kind: 'composer' } } as never)
        await $.turn.start({ text: 'hi', turnId: 'u1' })
        await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 'u1', reason: 'error' } as never)
      }
      await $.prompt.submit({ text: AUTORUN_TURN, origin: { kind: 'composer' } } as never)
      await $.turn.start({ text: AUTORUN_TURN, turnId: 'u2' })
      await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 'u2', reason: 'error' } as never)
      await clock.advance(AUTORUN_IDLE_MS)
      expect(submits.at(-1)).toBe(RESUME)
      expect(submits.filter(text => text === RESUME)).toHaveLength(3)
    })
  }

  test('an error after simo-dev:autorun-task-intake took over in the resumed turn still counts', async ($, on) => {
    on('tool.call', () => ({ result: 'ok' }) as never)
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    for (const turnId of ['r1', 'r2', 'r3']) {
      await clock.advance(AUTORUN_IDLE_MS)
      await $.turn.start({ text: RESUME, turnId })
      await $.tool.call({ tool: 'Skill', skill: 'simo-dev:autorun-task-intake' } as never)
      await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId, reason: 'error' } as never)
    }
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME, RESUME, RESUME])
  })

  test('a failed agent list skips the tick without disarming', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.isAgentsDown = true
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    state.isAgentsDown = false
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
  })

  test('no toast when a hook drops the resume', async ($, on) => {
    const { clock, submits, toasts, state } = await autorunSession($, on)
    state.isDropped = true
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([RESUME])
    expect(toasts.filter(text => text.startsWith('autorun:'))).toEqual([])
  })

  for (const reason of ['clear', 'resume'] as const) {
    test(`a session end by ${reason} drops the watchdog until simo-dev:autorun-task-intake runs again`, async ($, on) => {
      const { clock, submits } = await autorunSession($, on)
      await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
      await endTurn($, 't1')
      await $.session.end({ sessionId: 'test-session', reason } as never)
      await clock.advance(2 * AUTORUN_IDLE_MS)
      expect(submits).toEqual([])
    })
  }

  test('a failed autorun_state read skips the tick without disarming', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.status = 'boom'
    state.exitCode = 2
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    state.status = 'active'
    state.exitCode = 0
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
  })

  test('a failed usage read skips the tick without disarming', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.isUsageDown = true
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    state.isUsageDown = false
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
  })

  test('an unresolved work tree skips the tick without disarming', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.isRepo = false
    await clock.advance(AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
    state.isRepo = true
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
  })

  test('stops for good once autorun_state is not active', async ($, on) => {
    const { clock, submits, state } = await autorunSession($, on)
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    state.status = 'stopped'
    await clock.advance(AUTORUN_IDLE_MS)
    state.status = 'active'
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
  })

  test('never resumes a session that did not run simo-dev:autorun-task-intake', async ($, on) => {
    const { clock, submits } = await autorunSession($, on)
    await $.turn.start({ text: '<command-message>simo-dev:task-intake</command-message>\n<command-name>/simo-dev:task-intake</command-name>', turnId: 't1' })
    await endTurn($, 't1')
    await clock.advance(2 * AUTORUN_IDLE_MS)
    expect(submits).toEqual([])
  })

  test('waits for a used-up limit to reset', async ($, on) => {
    const resetsAt = new Date(T + AUTORUN_IDLE_MS + 25 * 60_000).toISOString()
    const { clock, submits, toasts, autorunRuns, runs } = await autorunSession($, on, [{ kind: 'five_hour', percentUsed: 100, resetsAt }])
    await $.turn.start({ text: AUTORUN_TURN, turnId: 't1' })
    await endTurn($, 't1')
    const before = { autorun: autorunRuns(), all: runs.length }
    await clock.advance(AUTORUN_IDLE_MS + 25 * 60_000)
    expect(submits).toEqual([])
    // While the limit is used up, no process runs at all (no git, no autorun_state.py): the usage read comes first.
    expect({ autorun: autorunRuns(), all: runs.length }).toEqual(before)
    await clock.advance(60_000)
    expect(submits).toEqual([RESUME])
    expect(toasts).toContain('autorun: resumed after limit reset')
  })
})

