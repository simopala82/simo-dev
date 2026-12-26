import { describe, expect, mock, test } from 'claude-code/testing'

import { MR_TTL } from '../hooks/logic'
import { endTurn, engineBeneath, mountStrip, REPO, settled, SIMO_LIB, startSession, textsOf } from './harness'
import type { Run, RunAnswer } from './harness'

const GITLAB = 'FORGE=gitlab  SLUG=group/acme-api  API_HOST=gitlab.example.com\n'
const MR_URL = 'https://gitlab.example.com/group/acme-api/-/merge_requests/482'
const OPEN_MR = JSON.stringify([{ iid: 482, web_url: MR_URL, state: 'opened', draft: false }])
const BRANCH = 'feat/ABC-12-status-strip'

// What simo-dev's scripts and the forge CLI answer; a field left out falls to the harness's own answer.
type Answers = { remote?: string; ticket?: string; page?: string; autorun?: string; mrs?: RunAnswer; status?: string }
const asked = (given: () => Answers) => (argv: readonly string[]) => {
  const line = argv.join(' ')
  const now = given()
  if (line.includes('detect_remote.py') && now.remote !== undefined) return { stdout: now.remote }
  if (line.includes('derive_ticket_key.py') && now.ticket !== undefined) return { stdout: now.ticket }
  if (line.includes('tracker_config.py') && now.page !== undefined) return { stdout: now.page }
  if (line.includes('autorun_state.py') && now.autorun !== undefined) return { stdout: now.autorun }
  if ((argv[0]?.endsWith('glab') === true || argv[0]?.endsWith('gh') === true) && now.mrs !== undefined) return now.mrs
  if (argv.includes('status') && argv[0] === 'git' && now.status !== undefined) return { stdout: now.status }

  return undefined
}
const status = (head: string) => ['# branch.oid 1234567890abcdef1234567890abcdef12345678', `# branch.head ${head}`, ''].join('\n')
const scripts = (runs: Run[], name: string) => runs.filter(run => run.argv[1]?.endsWith(`/${name}`) === true).map(run => run.argv.slice(2).join(' '))
const forgeRuns = (runs: Run[], cli = 'glab') => runs.filter(run => run.argv[0]?.endsWith(`/${cli}`) === true)
// Answers the version check of each python3 candidate: only the ones listed are recent enough.
const pythons = (recent: string[]) => (argv: readonly string[]) => (argv[1] === '-c' ? { stdout: '', exitCode: recent.includes(argv[0] ?? '') ? 0 : 1 } : undefined)
const linksOf = async (ui: Awaited<ReturnType<typeof mountStrip>>) => (await ui.findAll({ type: 'Link' })).map(link => [link.props.label, link.props.href])

describe('what is asked, and of whom', () => {
  test('each simo-dev script is asked about the followed tree, with a time bound', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs })
    await startSession($)
    const python = runs.filter(run => run.argv[1]?.endsWith('.py') === true)
    expect(python.map(run => run.argv.slice(1).join(' ')).sort()).toEqual([
      `${SIMO_LIB}/autorun_state.py status --repo ${REPO}`,
      `${SIMO_LIB}/derive_ticket_key.py ${BRANCH} --cwd ${REPO}`,
      `${SIMO_LIB}/detect_remote.py ${REPO}`,
      `${SIMO_LIB}/tracker_config.py get ABC browse_url`,
    ])
    expect(new Set(python.map(run => `${run.argv[0]} ${run.timeoutMs}`))).toEqual(new Set(['/opt/homebrew/bin/python3 3000']))
    expect(runs.filter(run => run.argv[0] === 'git' && run.argv.includes('status')).map(run => run.argv.join(' '))).toEqual([`git -C ${REPO} status --porcelain=v2 --branch`])
  })

  test('a python3 older than 3.10 is passed over, wherever it sits; each candidate is asked once', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, extra: pythons(['/usr/local/bin/python3', 'python3']) })
    await startSession($)
    await endTurn($, 't0')
    expect(new Set(runs.filter(run => run.argv[1]?.endsWith('.py') === true).map(run => run.argv[0]))).toEqual(new Set(['/usr/local/bin/python3']))
    expect(runs.filter(run => run.argv[1] === '-c').map(run => run.argv[0])).toEqual(['/opt/homebrew/bin/python3', '/usr/local/bin/python3'])
  })

  test('with no recent python3 the one on the PATH runs the scripts, and the candidates are asked again after two minutes', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let recent: string[] = []
    const clock = engineBeneath(on, { runs, extra: argv => pythons(recent)(argv) })
    const probes = () => runs.filter(run => run.argv[1] === '-c').map(run => `${run.argv[0]} ${run.timeoutMs}`)
    const runners = (from: number) => new Set(runs.slice(from).filter(run => run.argv[1]?.endsWith('.py') === true).map(run => run.argv[0]))
    await startSession($)
    await endTurn($, 't0')
    expect(probes()).toEqual(['/opt/homebrew/bin/python3 3000', '/usr/local/bin/python3 3000', 'python3 3000'])
    expect(runners(0)).toEqual(new Set(['python3']))

    recent = ['/usr/local/bin/python3']
    const before = runs.length
    await clock.advance(MR_TTL)
    await endTurn($, 't1')
    expect(probes().slice(3)).toEqual(['/opt/homebrew/bin/python3 3000', '/usr/local/bin/python3 3000'])
    expect(runners(before)).toEqual(new Set(['/usr/local/bin/python3']))
  })

  test('a forge CLI in no known folder goes by its bare name, and is looked for again at the next ask', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let isInstalled = false
    const clock = engineBeneath(on, { runs, extra: asked(() => ({ remote: GITLAB, mrs: { stdout: OPEN_MR } })), exists: path => !path.endsWith('/glab') || isInstalled })
    await startSession($)
    await settled()
    isInstalled = true
    await clock.advance(MR_TTL)
    await endTurn($, 't0')
    await settled()
    expect(runs.filter(run => run.argv[1] === 'mr').map(run => run.argv[0])).toEqual(['glab', '/opt/homebrew/bin/glab'])
  })

  test('python3 goes by its bare name when no known folder has a recent one, the forge CLI by the first folder that holds it', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    const answers = asked(() => ({ remote: GITLAB, mrs: { stdout: '[]' } }))
    engineBeneath(on, { runs, extra: argv => pythons(['python3'])(argv) ?? answers(argv), exists: path => !path.startsWith('/opt/homebrew/bin/') })
    await startSession($)
    await settled()
    expect(new Set(runs.filter(run => run.argv[1] !== '-c').map(run => run.argv[0]))).toEqual(new Set(['git', 'python3', '/usr/local/bin/glab']))
  })

  test('every process runs with git optional locks off, and none is a porcelain git diff', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, extra: asked(() => ({ remote: GITLAB, mrs: { stdout: OPEN_MR } })) })
    await startSession($)
    await endTurn($, 't0')
    await settled()
    expect(runs.some(run => run.argv.includes('status'))).toBe(true)
    expect(runs.some(run => run.argv[0]?.endsWith('python3') === true)).toBe(true)
    expect(forgeRuns(runs)).toHaveLength(1)
    expect(runs.filter(run => run.env?.GIT_OPTIONAL_LOCKS !== '0').map(run => run.argv.join(' '))).toEqual([])
    // A porcelain `git diff` rewrites the index even with GIT_OPTIONAL_LOCKS=0.
    expect(runs.filter(run => run.argv[0] === 'git' && run.argv.includes('diff')).map(run => run.argv.join(' '))).toEqual([])
  })

  test('the forge CLI runs in the repo, for the branch, with a time bound', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, extra: asked(() => ({ remote: GITLAB, mrs: { stdout: OPEN_MR } })) })
    await startSession($)
    await settled()
    expect(forgeRuns(runs).map(run => [run.argv.join(' '), run.cwd, run.timeoutMs])).toEqual([
      [`/opt/homebrew/bin/glab mr list --all --source-branch ${BRANCH} --order created_at --sort desc --per-page 10 -F json`, REPO, 10_000],
    ])
    expect(await linksOf(await mountStrip($))).toEqual([['!482', MR_URL]])
  })

  test('a GitHub repo is asked through gh, in the repo, for the branch, with a time bound', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    const pr = JSON.stringify([{ number: 12, url: 'https://github.com/o/r/pull/12', state: 'MERGED', isDraft: false }])
    engineBeneath(on, { runs, extra: asked(() => ({ remote: 'FORGE=github  SLUG=o/r  API_HOST=github.com\n', mrs: { stdout: pr } })) })
    await startSession($)
    await settled()
    expect(forgeRuns(runs)).toEqual([])
    expect(forgeRuns(runs, 'gh').map(run => [run.argv.join(' '), run.cwd, run.timeoutMs])).toEqual([
      [`/opt/homebrew/bin/gh pr list --head ${BRANCH} --state all --limit 10 --json number,url,state,isDraft`, REPO, 10_000],
    ])
    expect(await linksOf(await mountStrip($))).toEqual([['#12', 'https://github.com/o/r/pull/12']])
  })
})

describe('the followed tree', () => {
  const TREE = `${REPO}/.worktrees/feat-x`
  // git's canonical toplevel of the tree differs from the path typed in the tool input.
  const ROOT = `/private${TREE}`
  const inTree = (argv: readonly string[]) => {
    if (argv.includes('--git-common-dir')) return { stdout: `${REPO}/.git\n` }
    if (argv.includes(TREE) && argv.includes('rev-parse')) return { stdout: `${ROOT}\n` }

    return undefined
  }

  test('a worktree named in a tool input is followed from the next turn end, and simo-dev is asked about it', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, extra: inTree })
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C ${TREE} status` } as never)
    expect((await textsOf(await mountStrip($)))[0]).toBe('acme-api')

    await endTurn($, 't0')
    expect((await textsOf(await mountStrip($))).slice(0, 3)).toEqual(['acme-api', '›', 'feat-x'])
    expect(scripts(runs, 'detect_remote.py')).toEqual([REPO, ROOT])
    expect(scripts(runs, 'autorun_state.py')).toEqual([`status --repo ${REPO}`, `status --repo ${ROOT}`])
    expect(scripts(runs, 'derive_ticket_key.py')).toEqual([`${BRANCH} --cwd ${REPO}`, `${BRANCH} --cwd ${TREE}`])
  })

  test("a subagent's tool input does not move the followed tree", async ($, on) => {
    mock.store(on)
    engineBeneath(on, { extra: inTree })
    on('tool.call', () => ({ result: 'ok' }) as never)
    await startSession($)
    await $.tool.call({ tool: 'Bash', command: `git -C ${TREE} status`, agentId: 'sub-1' } as never)
    await endTurn($, 't0')
    expect((await textsOf(await mountStrip($))).slice(0, 2)).toEqual(['acme-api', `⎇ ${BRANCH}`])
  })

  test('a change of the session folder is followed at once', async ($, on) => {
    mock.store(on)
    let cwd = REPO
    engineBeneath(on, { cwd: () => cwd, extra: argv => (argv.includes('/repo/acme-web') && argv.includes('rev-parse') ? { stdout: '/repo/acme-web\n' } : undefined) })
    await startSession($)
    cwd = '/repo/acme-web'
    await $.classic.CwdChanged({ old_cwd: REPO, new_cwd: cwd } as never)
    expect((await textsOf(await mountStrip($)))[0]).toBe('acme-web')
  })
})

describe('the ticket and the autorun mark', () => {
  test('a page template that needs the repo URL gets the one simo-dev names', async ($, on) => {
    mock.store(on)
    const github = { remote: 'FORGE=github  SLUG=o/r  API_HOST=github.com\n', ticket: 'GH-34\n', page: '{repo_url}/issues/{number}\n', mrs: { stdout: '[]' } }
    engineBeneath(on, { extra: asked(() => github) })
    await startSession($)
    expect(await linksOf(await mountStrip($))).toEqual([['GH-34', 'https://github.com/o/r/issues/34']])
  })

  test('another branch is asked about at once, the same branch only after two minutes', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let head = BRANCH
    engineBeneath(on, { runs, extra: asked(() => ({ status: status(head) })) })
    await startSession($)
    await endTurn($, 't0')
    head = 'feat/ABC-99-other'
    await endTurn($, 't1')
    await endTurn($, 't2')
    expect(scripts(runs, 'derive_ticket_key.py')).toEqual([`${BRANCH} --cwd ${REPO}`, `feat/ABC-99-other --cwd ${REPO}`])
  })

  test('text that is not a ticket key links nothing and asks for no page', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    engineBeneath(on, { runs, extra: asked(() => ({ ticket: 'NOTAKEY\n', page: 'https://tracker.example/browse/{key}\n' })) })
    await startSession($)
    expect(scripts(runs, 'tracker_config.py')).toEqual([])
    expect(await linksOf(await mountStrip($))).toEqual([])
  })

  for (const script of ['derive_ticket_key.py', 'tracker_config.py']) {
    test(`${script} failing keeps the ticket link already known, and the ticket is asked about again only after two minutes`, async ($, on) => {
      mock.store(on)
      const runs: Run[] = []
      let isDown = false
      const answers = asked(() => ({ page: 'https://tracker.example/browse/{key}\n' }))
      const clock = engineBeneath(on, { runs, extra: argv => (isDown && argv.join(' ').includes(script) ? { stdout: '', exitCode: 1 } : answers(argv)) })
      await startSession($)
      isDown = true
      await clock.advance(MR_TTL)
      await endTurn($, 't0')
      await endTurn($, 't1')
      expect(scripts(runs, 'derive_ticket_key.py')).toHaveLength(2)
      expect(scripts(runs, script)).toHaveLength(2)
      expect(await linksOf(await mountStrip($))).toEqual([['ABC-12', 'https://tracker.example/browse/ABC-12']])

      await clock.advance(MR_TTL)
      await endTurn($, 't2')
      expect(scripts(runs, script)).toHaveLength(3)
      expect(await linksOf(await mountStrip($))).toEqual([['ABC-12', 'https://tracker.example/browse/ABC-12']])
    })

    test(`${script} failing from the first ask links nothing, and the ticket is asked about again only after two minutes`, async ($, on) => {
      mock.store(on)
      const runs: Run[] = []
      const answers = asked(() => ({ page: 'https://tracker.example/browse/{key}\n' }))
      const clock = engineBeneath(on, { runs, extra: argv => (argv.join(' ').includes(script) ? { stdout: '', exitCode: 1 } : answers(argv)) })
      await startSession($)
      await endTurn($, 't0')
      await endTurn($, 't1')
      expect(scripts(runs, 'derive_ticket_key.py')).toHaveLength(1)
      expect(scripts(runs, script)).toHaveLength(1)
      expect(await linksOf(await mountStrip($))).toEqual([])

      await clock.advance(MR_TTL)
      await endTurn($, 't2')
      expect(scripts(runs, script)).toHaveLength(2)
    })
  }

  test('the autorun mark is what autorun_state.py says of the tree', async ($, on) => {
    mock.store(on)
    let autorun = 'active\n'
    engineBeneath(on, { extra: asked(() => ({ autorun })) })
    await startSession($)
    expect(await textsOf(await mountStrip($))).toContain('autorun')
    autorun = 'absent\n'
    await endTurn($, 't0')
    expect(await textsOf(await mountStrip($))).not.toContain('autorun')
  })

  test('autorun_state.py failing leaves the autorun mark as it was; only another answer takes it off', async ($, on) => {
    mock.store(on)
    let answer: RunAnswer = { stdout: 'active\n' }
    engineBeneath(on, { extra: argv => (argv.join(' ').includes('autorun_state.py') ? answer : undefined) })
    await startSession($)
    answer = { stdout: '', exitCode: 1 }
    await endTurn($, 't0')
    expect(await textsOf(await mountStrip($))).toContain('autorun')
    answer = { stdout: 'absent\n' }
    await endTurn($, 't1')
    expect(await textsOf(await mountStrip($))).not.toContain('autorun')
  })

  test('with simo-dev gone mid-session the autorun mark goes too', async ($, on) => {
    mock.store(on)
    let isInstalled = true
    engineBeneath(on, { extra: asked(() => ({ autorun: 'active\n' })), exists: path => isInstalled || !path.includes('simo-dev') })
    await startSession($)
    expect(await textsOf(await mountStrip($))).toContain('autorun')
    isInstalled = false
    await endTurn($, 't0')
    expect(await textsOf(await mountStrip($))).not.toContain('autorun')
  })
})

describe('merge requests over time', () => {
  test('asks the forge again only after two minutes on the same branch, and looks for its CLI once', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    const looked: string[] = []
    const clock = engineBeneath(on, {
      runs,
      extra: asked(() => ({ remote: GITLAB, mrs: { stdout: OPEN_MR } })),
      exists: path => {
        looked.push(path)

        return true
      },
    })
    await startSession($)
    await settled()
    await endTurn($, 't0')
    await settled()
    expect(forgeRuns(runs)).toHaveLength(1)

    await clock.advance(MR_TTL)
    await endTurn($, 't1')
    await settled()
    expect(forgeRuns(runs)).toHaveLength(2)
    expect(looked.filter(path => path.endsWith('/glab'))).toEqual(['/opt/homebrew/bin/glab'])
  })

  test('a failed CLI run keeps the merge request already found for the branch', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let mrs: RunAnswer = { stdout: OPEN_MR }
    const clock = engineBeneath(on, { runs, extra: asked(() => ({ remote: GITLAB, mrs })) })
    await startSession($)
    await settled()

    mrs = { stdout: '', exitCode: 1 }
    await clock.advance(MR_TTL)
    await endTurn($, 't0')
    await settled()
    expect(forgeRuns(runs)).toHaveLength(2)
    expect(await linksOf(await mountStrip($))).toEqual([['!482', MR_URL]])
  })

  test('a detached HEAD asks for no ticket, and keeps the merge request of the branch seen', async ($, on) => {
    mock.store(on)
    const runs: Run[] = []
    let head = BRANCH
    engineBeneath(on, { runs, extra: asked(() => ({ remote: GITLAB, mrs: { stdout: OPEN_MR }, status: status(head) })) })
    await startSession($)
    await settled()
    expect(await linksOf(await mountStrip($))).toEqual([['!482', MR_URL]])

    head = '(detached)'
    await endTurn($, 't0')
    await settled()
    // The branch seen is asked about again once its answer is two minutes old, detached or not: not yet here.
    expect(forgeRuns(runs)).toHaveLength(1)
    expect(scripts(runs, 'derive_ticket_key.py')).toHaveLength(1)
    const ui = await mountStrip($)
    expect((await textsOf(ui))[1]).toBe('detached 1234567')
    expect(await linksOf(ui)).toEqual([['!482', MR_URL]])
  })
})
