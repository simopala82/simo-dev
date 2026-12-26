import { describe, expect, test } from 'claude-code/testing'

import type { Place } from '../types'
import { bashUse, PAST, PHASE, skillUse } from './harness'
import {
  autorunResumeAt,
  bareGit,
  bgIdOf,
  branchesToAsk,
  cdsElsewhere,
  commandIn,
  elapsed,
  endTask,
  hasMainOk,
  isDesktopTree,
  isTaskTree,
  landingOf,
  lastStepIn,
  latestMrOf,
  mrsOf,
  newestFirst,
  notifiedTasks,
  optionsFrom,
  readGitState,
  rememberBranch,
  remoteFrom,
  settle,
  shownMrsOf,
  shownTasks,
  simoStep,
  startTask,
  stepAfter,
  stepOf,
  taskLabel,
  ticketPrefixOf,
  ticketUrlFrom,
  worktreeIn,
  worktreeTwin,
  AUTORUN_IDLE_MS,
  BG_KEEP,
} from '../hooks/logic'

describe('options', () => {
  test('the edit lock is on and the worktree guard off unless set', () => {
    expect(optionsFrom({})).toEqual({ editLock: true, worktreeGuard: false, usage: true })
    expect(optionsFrom({ editLock: false, worktreeGuard: true })).toEqual({ editLock: false, worktreeGuard: true, usage: true })
    // A value of another type reads as the default.
    expect(optionsFrom({ editLock: 'no', worktreeGuard: 'yes' })).toEqual({ editLock: true, worktreeGuard: false, usage: true })
    expect(optionsFrom({ usage: false }).usage).toBe(false)
  })
})

describe('git state', () => {
  const status = (...lines: string[]) => [...lines, ''].join('\n')

  test('reads the branch, the distance from the upstream and the changed entries', () => {
    const out = status(
      '# branch.oid 1234567890abcdef1234567890abcdef12345678',
      '# branch.head feat/ABC-12-strip',
      '# branch.upstream origin/feat/ABC-12-strip',
      '# branch.ab +4 -1',
      '1 .M N... 100644 100644 100644 1111111 2222222 docs/guide.md',
      '2 R. N... 100644 100644 100644 aaaa bbbb R100 new.md\told.md',
      '? todo.txt',
    )
    expect(readGitState(out)).toEqual({ branch: 'feat/ABC-12-strip', detachedAt: null, changed: 3, ahead: 4, behind: 1 })
  })

  test('a branch with no upstream has no distance', () => {
    expect(readGitState(status('# branch.oid 1234567890abcdef', '# branch.head main'))).toEqual({ branch: 'main', detachedAt: null, changed: 0, ahead: 0, behind: 0 })
  })

  test('a detached HEAD has no branch, only the short commit', () => {
    const detached = readGitState(status('# branch.oid 1234567890abcdef1234567890abcdef12345678', '# branch.head (detached)'))
    expect(detached.branch).toBeNull()
    expect(detached.detachedAt).toBe('1234567')
  })

  test('a repo before its first commit, and no output at all', () => {
    expect(readGitState(status('# branch.oid (initial)', '# branch.head main'))).toEqual({ branch: 'main', detachedAt: null, changed: 0, ahead: 0, behind: 0 })
    expect(readGitState(status('# branch.oid (initial)', '# branch.head (detached)')).detachedAt).toBeNull()
    expect(readGitState('')).toEqual({ branch: null, detachedAt: null, changed: 0, ahead: 0, behind: 0 })
  })
})

describe('ticket', () => {
  test('a key is a tracker prefix, a dash and digits', () => {
    expect(ticketPrefixOf('ABC-12')).toBe('ABC')
    expect(ticketPrefixOf('X1-3')).toBe('X1')
    expect(ticketPrefixOf('NOTAKEY')).toBeNull()
    expect(ticketPrefixOf('ABC-12-extra')).toBeNull()
    expect(ticketPrefixOf('')).toBeNull()
  })

  test('the page comes from the browse_url template', () => {
    expect(ticketUrlFrom('https://tracker.example/browse/{key}\n', 'ABC-12', null)).toBe('https://tracker.example/browse/ABC-12')
    expect(ticketUrlFrom('{repo_url}/issues/{number}', 'GH-34', 'https://github.com/o/r')).toBe('https://github.com/o/r/issues/34')
    expect(ticketUrlFrom('https://dev.example/org/_workitems/edit/{number}', 'AB-5', null)).toBe('https://dev.example/org/_workitems/edit/5')
  })

  test('no page without a template, or without the repo URL the template needs', () => {
    expect(ticketUrlFrom('', 'ABC-12', 'https://github.com/o/r')).toBeNull()
    expect(ticketUrlFrom('\n', 'ABC-12', null)).toBeNull()
    expect(ticketUrlFrom('{repo_url}/issues/{number}', 'GH-34', null)).toBeNull()
  })
})

describe('what simo-dev says of the origin', () => {
  test('a GitLab or GitHub repo gives the forge and its web URL', () => {
    expect(remoteFrom('FORGE=gitlab  SLUG=group/sub/repo  API_HOST=gitlab.example.com\n')).toEqual({ forge: 'gitlab', repoUrl: 'https://gitlab.example.com/group/sub/repo' })
    expect(remoteFrom('FORGE=github  SLUG=o/r  API_HOST=github.com\n')).toEqual({ forge: 'github', repoUrl: 'https://github.com/o/r' })
  })

  test('another forge, or no answer, lists no merge requests', () => {
    expect(remoteFrom('FORGE=azure  SLUG=org/project/repo  API_HOST=dev.azure.com\n')).toEqual({ forge: null, repoUrl: null })
    expect(remoteFrom('')).toEqual({ forge: null, repoUrl: null })
  })
})

describe('simo-dev lookup helpers', () => {
  test('cached versions are tried newest first, compared by number and not by text', () => {
    expect(newestFirst(['0.1.9', '0.1.10', '0.1.2'])).toEqual(['0.1.10', '0.1.9', '0.1.2'])
    expect(newestFirst(['0.2.0', '0.10.0', '0.9.9'])).toEqual(['0.10.0', '0.9.9', '0.2.0'])
    expect(newestFirst(['1.0', '1.0.1'])).toEqual(['1.0.1', '1.0'])
    expect(newestFirst([])).toEqual([])
  })

  test('a folder that is not a version comes after every version', () => {
    expect(newestFirst(['def5678', '0.1.362', 'abc1234'])).toEqual(['0.1.362', 'abc1234', 'def5678'])
  })
})

describe('elapsed time', () => {
  test('minutes, then hours and minutes', () => {
    expect(elapsed(0)).toBe('<1m')
    expect(elapsed(59_000)).toBe('<1m')
    expect(elapsed(4 * 60_000 + 30_000)).toBe('4m')
    expect(elapsed(65 * 60_000)).toBe('1h 5m')
  })
})

describe('flow step', () => {
  test('lastStepIn takes the newest answered simo-dev skill, typed or called', () => {
    expect(lastStepIn(PAST)).toBe('grill-me')
    expect(lastStepIn(PAST.slice(0, 1))).toBe('task-intake')
    expect(lastStepIn([{ role: 'assistant', text: '', toolUses: [skillUse('simo-dev:debug', {})] }] as never[])).toBeNull()
    expect(lastStepIn([{ role: 'user', text: 'run /simo-dev:debug', toolUses: [] }] as never[])).toBeNull()
    expect(lastStepIn([])).toBeNull()
  })

  test('entering a phase names it after its skill, whatever the step was', () => {
    expect(stepAfter(PHASE('review'), 'task-intake')).toBe('task-intake/review')
    expect(stepAfter(PHASE('review'), 'task-intake/implement')).toBe('task-intake/review')
    expect(stepAfter(PHASE('plan'), 'grill-me')).toBe('task-intake/plan')
    expect(stepAfter(PHASE('plan'), null)).toBe('task-intake/plan')
  })

  test('the phase is read amid other commands, over two lines, and the last one wins', () => {
    const telemetry = 'python3 "$R/lib/flow_telemetry.py" event'
    expect(stepAfter(`R="/x"; [ -d "$R" ] || R="$HOME/y"\n${telemetry} --type gate --field gate=plan; ${PHASE('implement')}; git status`, null)).toBe('task-intake/implement')
    expect(stepAfter(`${telemetry} --type step_start \\\n  --task "t" --field "skill=simo-dev:task-intake/mr"`, null)).toBe('task-intake/mr')
    expect(stepAfter(`${PHASE('mr')} && ${PHASE('followup')}`, null)).toBe('task-intake/followup')
  })

  test('the field may be quoted whole or in its value', () => {
    const phase = (field: string) => stepAfter(`python3 "$R/lib/flow_telemetry.py" event --type step_start --field ${field}`, null)
    expect(phase('"skill=simo-dev:task-intake/review"')).toBe('task-intake/review')
    expect(phase('skill="simo-dev:task-intake/review"')).toBe('task-intake/review')
    expect(phase("skill='simo-dev:task-intake/review'")).toBe('task-intake/review')
  })

  test('a skill takes the place of the step, but autorun leaves task-intake in its phase', () => {
    expect(stepOf('debug', 'task-intake/implement')).toBe('debug')
    expect(stepOf('task-intake', 'task-intake/merge')).toBe('task-intake')
    expect(stepOf('autorun-task-intake', 'task-intake/followup')).toBe('task-intake/followup')
    expect(stepOf('autorun-task-intake', 'task-intake')).toBe('autorun-task-intake')
    expect(stepOf('autorun-task-intake', 'debug')).toBe('autorun-task-intake')
    expect(stepOf('autorun-task-intake', null)).toBe('autorun-task-intake')
  })

  test('closing the task leaves the skill alone', () => {
    const close = 'python3 "$R/lib/flow_telemetry.py" close --session "$S" --task "t"'
    expect(stepAfter(close, 'task-intake/merge')).toBe('task-intake')
    expect(stepAfter(`${PHASE('merge')}; ${close}`, null)).toBe('task-intake')
    expect(stepAfter(close, null)).toBeNull()
  })

  test('a command that only names the script, another event or a skill with no phase changes nothing', () => {
    const same = (command: string) => expect(stepAfter(command, 'debug')).toBe('debug')
    same(`echo '${PHASE('review')}'`)
    same(`rg -n "flow_telemetry.py event --type step_start --field skill=simo-dev:task-intake/review" lib`)
    same('python3 "$R/lib/flow_telemetry.py" event --type gate --field skill=simo-dev:task-intake/review')
    same('python3 "$R/lib/flow_telemetry.py" event --type step_start --field skill=simo-dev:task-intake')
    same('python3 "$R/lib/flow_telemetry.py" event --type step_start --field skill=other:thing/review')
    same('git status')
  })

  test('lastStepIn reads the phase too, until another skill runs', () => {
    const rows = (...toolUses: object[]) => [{ role: 'assistant', text: '', toolUses }] as never[]
    expect(lastStepIn(rows(skillUse('simo-dev:task-intake'), bashUse(PHASE('review'))))).toBe('task-intake/review')
    expect(lastStepIn(rows(bashUse(PHASE('review')), skillUse('simo-dev:debug')))).toBe('debug')
    expect(lastStepIn(rows(bashUse(PHASE('review')), skillUse('simo-dev:autorun-task-intake')))).toBe('task-intake/review')
    // A compaction dropped the phase's own call: autorun coming back leaves the stored one.
    expect(lastStepIn(rows(skillUse('simo-dev:autorun-task-intake')), 'task-intake/review')).toBe('task-intake/review')
    expect(lastStepIn(rows(skillUse('simo-dev:debug')), 'task-intake/review')).toBe('debug')
    const typed = { role: 'user', text: '<command-name>/simo-dev:autorun-task-intake</command-name>', toolUses: [] }
    expect(lastStepIn([...rows(bashUse(PHASE('review'))), typed] as never[])).toBe('task-intake/review')
    expect(lastStepIn(rows(skillUse('simo-dev:task-intake'), { ...bashUse(PHASE('review')), text: undefined }))).toBe('task-intake')
  })

  test('a skill of another plugin is no step, a bare simo-dev skill name is', () => {
    expect(simoStep('simo-dev:task-intake')).toBe('task-intake')
    expect(simoStep('task-intake')).toBe('task-intake')
    expect(simoStep('other:task-intake')).toBeNull()
    expect(simoStep('unknown-skill')).toBeNull()
    expect(commandIn('<command-message>x</command-message>\n<command-name>/simo-dev:guide</command-name>')).toBe('simo-dev:guide')
    expect(commandIn('a plain prompt')).toBeNull()
  })
})

describe('merge requests', () => {

  test('reads glab mr list JSON', () => {
    const one = (state: string, draft: boolean) => JSON.stringify([{ iid: 423, web_url: 'https://gitlab.example/x/-/merge_requests/423', state, draft }])
    expect(mrsOf('gitlab', one('opened', false))).toEqual([{ ref: '!423', url: 'https://gitlab.example/x/-/merge_requests/423', state: 'open' }])
    expect(mrsOf('gitlab', one('opened', true))[0]?.state).toBe('draft')
    expect(mrsOf('gitlab', one('merged', false))[0]?.state).toBe('merged')
    expect(mrsOf('gitlab', one('closed', false))[0]?.state).toBe('closed')
  })

  test('reads gh pr list JSON', () => {
    const one = (state: string, isDraft: boolean) => JSON.stringify([{ number: 12, url: 'https://github.com/o/r/pull/12', state, isDraft }])
    expect(mrsOf('github', one('OPEN', false))).toEqual([{ ref: '#12', url: 'https://github.com/o/r/pull/12', state: 'open' }])
    expect(mrsOf('github', one('OPEN', true))[0]?.state).toBe('draft')
    expect(mrsOf('github', one('MERGED', false))[0]?.state).toBe('merged')
    expect(mrsOf('github', one('CLOSED', false))[0]?.state).toBe('closed')
  })

  test('no MR, or output that is not the expected JSON, gives none', () => {
    expect(mrsOf('gitlab', '[]')).toEqual([])
    expect(mrsOf('github', '[]')).toEqual([])
    expect(mrsOf('gitlab', 'not json')).toEqual([])
    expect(mrsOf('gitlab', JSON.stringify([{ iid: 'x' }]))).toEqual([])
    expect(mrsOf('github', JSON.stringify({ number: 1 }))).toEqual([])
  })

  test('shows every open MR, up to three, else the most recent one', () => {
    const mr = (iid: number, state: string, draft = false) => ({ iid, web_url: `https://g/x/-/merge_requests/${iid}`, state, draft })
    const refs = (list: object[]) => mrsOf('gitlab', JSON.stringify(list)).map(m => m.ref)
    expect(refs([mr(3, 'opened'), mr(2, 'merged'), mr(1, 'opened', true)])).toEqual(['!3', '!1'])
    expect(refs([mr(3, 'merged'), mr(2, 'closed')])).toEqual(['!3'])
    expect(refs([mr(4, 'opened'), mr(3, 'opened'), mr(2, 'opened'), mr(1, 'opened')])).toEqual(['!4', '!3', '!2'])
    // An entry that does not parse is skipped, not taken as the most recent.
    expect(refs([{ iid: 'x' }, mr(1, 'merged')])).toEqual(['!1'])
  })

  test('the newest MR whatever its state, for a branch that is not the current one', () => {
    const mr = (iid: number, state: string) => ({ iid, web_url: `https://g/x/-/merge_requests/${iid}`, state, draft: false })
    expect(latestMrOf('gitlab', JSON.stringify([mr(5, 'merged'), mr(4, 'opened')]))?.ref).toBe('!5')
    expect(latestMrOf('gitlab', '[]')).toBeNull()
    expect(latestMrOf('gitlab', 'not json')).toBeNull()
  })

  test('remembers branches most recent first, per repo, skipping a detached HEAD', () => {
    let seen = rememberBranch([], '/r', 'a')
    seen = rememberBranch(seen, '/r', 'b')
    seen = rememberBranch(seen, '/o', 'x')
    seen = rememberBranch(seen, '/r', 'a')
    seen = rememberBranch(seen, '/r', null)
    expect(seen).toEqual([{ root: '/r', branch: 'a' }, { root: '/o', branch: 'x' }, { root: '/r', branch: 'b' }])
    expect(branchesToAsk(seen, '/r')).toEqual(['a', 'b'])
    const many = Array.from({ length: 6 }, (_, k) => k).reduce((list, k) => rememberBranch(list, '/r', `b${k}`), [] as ReturnType<typeof rememberBranch>)
    expect(branchesToAsk(many, '/r')).toEqual(['b5', 'b4', 'b3', 'b2'])
  })

  test('draws the current branch first, then the newest MR of each other branch, four in all', () => {
    const mr = (iid: number, state: 'open' | 'merged') => ({ ref: `!${iid}`, url: `https://g/${iid}`, state })
    const place: Place = { root: '/r', folder: 'r', repo: null, isRepo: true, branch: 'cur', detachedAt: null, changed: 0, ahead: 0, behind: 0, ticket: null, ticketUrl: null }
    const seen = [{ root: '/r', branch: 'cur' }, { root: '/r', branch: 'b1' }, { root: '/o', branch: 'x' }, { root: '/r', branch: 'b2' }]
    const cache = {
      '/r@cur': { at: 0, found: [mr(9, 'open'), mr(8, 'open'), mr(7, 'open')], latest: mr(9, 'open') },
      '/r@b1': { at: 0, found: [mr(5, 'open')], latest: mr(6, 'merged') },
      '/r@b2': { at: 0, found: [mr(3, 'merged')], latest: mr(3, 'merged') },
      '/o@x': { at: 0, found: [mr(1, 'open')], latest: mr(1, 'open') },
    }
    const refs = (p: typeof place, c: object) => shownMrsOf(p, seen, c as never).map(m => m.ref)
    expect(refs(place, cache)).toEqual(['!9', '!8', '!7', '!6'])
    expect(refs(place, { ...cache, '/r@cur': { at: 0, found: [mr(9, 'open')], latest: mr(9, 'open') } })).toEqual(['!9', '!6', '!3'])
    expect(refs({ ...place, branch: null, detachedAt: 'abc1234' }, cache)).toEqual(['!9', '!6', '!3'])
    expect(refs({ ...place, root: '/o', branch: 'x' }, cache)).toEqual(['!1'])
    expect(shownMrsOf(null, seen, cache)).toEqual([])
  })
})


describe('worktree guard helpers', () => {
  test('maps a main-checkout path to its worktree twin', () => {
    expect(worktreeTwin('/r/main/hooks/a.ts', '/r/main', '/r/main/.worktrees/x')).toBe('/r/main/.worktrees/x/hooks/a.ts')
    expect(worktreeTwin('/r/main/.worktrees/x/hooks/a.ts', '/r/main', '/r/main/.worktrees/x')).toBeNull()
    expect(worktreeTwin('/r/main/.worktrees/y/a.ts', '/r/main', '/r/main/.worktrees/x')).toBeNull()
    expect(worktreeTwin('/r/mainline/a.ts', '/r/main', '/r/main/.worktrees/x')).toBeNull()
    expect(worktreeTwin('/elsewhere/a.ts', '/r/main', '/r/main/.worktrees/x')).toBeNull()
    // The main checkout's git dir is shared by every worktree: no twin.
    expect(worktreeTwin('/r/main/.git/info/exclude', '/r/main', '/r/main/.worktrees/x')).toBeNull()
    // A desktop-app tree sits inside the main checkout: its own files are not the main checkout's.
    const dt = '/r/main/.claude/worktrees/brave-x'
    expect(worktreeTwin('/r/main/hooks/a.ts', '/r/main', dt)).toBe(`${dt}/hooks/a.ts`)
    expect(worktreeTwin(`${dt}/hooks/a.ts`, '/r/main', dt)).toBeNull()
    expect(worktreeTwin('/r/main/.claude/worktrees/other/a.ts', '/r/main', dt)).toBeNull()
  })

  test('finds a git call without -C, unless the command cds into the worktree', () => {
    const wt = '/r/main/.worktrees/x'
    expect(bareGit('git status', wt)).toBe(true)
    expect(bareGit('ls && git diff --stat', wt)).toBe(true)
    expect(bareGit('GIT_PAGER=cat git log -1', wt)).toBe(true)
    expect(bareGit(`git -C "${wt}" status`, wt)).toBe(false)
    expect(bareGit('git -C /r/main status', wt)).toBe(false)
    expect(bareGit(`cd ${wt} && git status`, wt)).toBe(false)
    expect(bareGit('ls -la; echo git', wt)).toBe(false)
    expect(bareGit('python3 x.py', wt)).toBe(false)
    expect(bareGit('echo $(git rev-parse HEAD)', wt)).toBe(true)
    // Quoted text and heredoc bodies are not commands.
    expect(bareGit(`git -C ${wt} commit -m "x; git y"`, wt)).toBe(false)
    expect(bareGit(`git -C ${wt} commit -F - <<'EOF'\ngit is great\nEOF`, wt)).toBe(false)
    // A command that names the tree it read runs bare git on purpose.
    expect(bareGit('git diff --cached --name-status; git rev-parse --show-toplevel --show-prefix; git diff-index --cached --name-status HEAD', wt)).toBe(false)
    // Worktree management names its paths itself.
    expect(bareGit('git worktree add /r/main/.worktrees/y -b feat/y origin/master', wt)).toBe(false)
    expect(bareGit('git worktree list', wt)).toBe(false)
    // Command substitution, backticks, a heredoc's opening line and shell keywords are still code.
    expect(bareGit('echo "$(git status)"', wt)).toBe(true)
    expect(bareGit('echo `git status`', wt)).toBe(true)
    expect(bareGit('cat <<EOF | git apply\nx\nEOF', wt)).toBe(true)
    expect(bareGit('if true; then git status; fi', wt)).toBe(true)
    // Only a global -C scopes the call; a subcommand's -C is something else.
    expect(bareGit('git grep -n -C 3 x', wt)).toBe(true)
    expect(bareGit('git -c core.pager=cat -C /r/main status', wt)).toBe(false)
    // An empty -C argument (an unset variable substituted) answers about the cwd.
    expect(bareGit('git -C "" status', wt)).toBe(true)
    expect(bareGit('timeout 5 git status', wt)).toBe(true)
    expect(bareGit('nohup git fetch', wt)).toBe(true)
    // git as a condition.
    expect(bareGit('if git diff --quiet; then echo same; fi', wt)).toBe(true)
    expect(bareGit('if ! git diff --quiet; then echo x; fi', wt)).toBe(true)
    expect(bareGit('while git fetch; do sleep 1; done', wt)).toBe(true)
    expect(bareGit('until git pull; do sleep 1; done', wt)).toBe(true)
    // Only a command that starts by cd-ing into the worktree is left alone.
    expect(bareGit(`git add -A; cd ${wt} && ls`, wt)).toBe(true)
    expect(bareGit(`(cd ${wt} && make); git commit -m x`, wt)).toBe(true)
    // A leading cd into the worktree followed by a cd elsewhere is not in the worktree any more.
    expect(bareGit(`cd ${wt} && cd /r/main && git commit -am x`, wt)).toBe(true)
    expect(bareGit(`cd ${wt} && cd .. && git status`, wt)).toBe(true)
  })

  test('finds a cd, pushd or popd that leaves the worktree', () => {
    const wt = '/r/main/.worktrees/x'
    expect(cdsElsewhere('cd /r/main && git status', wt)).toBe(true)
    expect(cdsElsewhere('cd .. && ls', wt)).toBe(true)
    expect(cdsElsewhere('cd && ls', wt)).toBe(true)
    expect(cdsElsewhere('pushd /r/main && git commit', wt)).toBe(true)
    expect(cdsElsewhere('popd; git status', wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt}/sub && ls`, wt)).toBe(false)
    expect(cdsElsewhere(`cd "${wt}" && ls`, wt)).toBe(false)
    expect(cdsElsewhere('abcd /x; git --cd y; ls /x/cd', wt)).toBe(false)
    // Fail-closed: quotes, escapes and heredocs are not parsed, so a cd mentioned in text counts too.
    expect(cdsElsewhere('git commit -m "fix cd handling"', wt)).toBe(true)
    expect(cdsElsewhere("git commit -F - <<'EOF'\nonly a leading cd into the worktree\nEOF", wt)).toBe(true)
    // A quoted cd argument, then more quoted text.
    expect(cdsElsewhere(`cd "${wt}" && git commit -m "msg"`, wt)).toBe(false)
    expect(cdsElsewhere(`cd '${wt}' && git commit -m 'msg'`, wt)).toBe(false)
    // Command substitution inside double quotes is code; an escaped quote opens nothing.
    expect(cdsElsewhere('echo "$(cd /r/main && git commit -am x)"', wt)).toBe(true)
    expect(cdsElsewhere('git log -1 --format=%cd "HEAD" && cd /r/main && git commit -m "x"', wt)).toBe(true)
    // A cd after a quoted substitution, the heredoc-commit form included.
    expect(cdsElsewhere(`git commit -m "$(cat <<'EOF'\nfix: x\nEOF\n)" && cd /r/main && git pull && echo "done"`, wt)).toBe(true)
    expect(cdsElsewhere('echo "$(date)"; cd /r/main; echo "x"; git commit -am y', wt)).toBe(true)
    // Quotes nested inside a substitution cannot be paired: with $( or a backtick, every quote is code.
    expect(cdsElsewhere(`git commit -m "$(echo "don't")" && cd /r/main && git commit --amend -m 'y'`, wt)).toBe(true)
    expect(cdsElsewhere(`echo "$(echo 'a"b')"; cd /r/main; git commit -m "x"`, wt)).toBe(true)
    expect(bareGit(`cd ${wt} && git commit -m "$(echo "don't")" && cd /r/main && git push -o 'x'`, wt)).toBe(true)
    // ANSI-C quoting, a comment with an apostrophe, a here-string, heredocs.
    expect(cdsElsewhere(`cd ${wt} && git commit -m $'it\\'s' && cd /r/main && git commit --amend -m 'y'`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && git status # don't care\ncd /r/main && git commit -am 'x'`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && cat <<<EOF\ncd /r/main && git commit -am x\nEOF`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && cat <<EOF >/tmp/e\nEOF\ncd /r/main && git commit -am x\ncat <<EOF\nok\nEOF`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && cat <<EOF\n$(cd /r/main && git commit -am x)\nEOF`, wt)).toBe(true)
    // A target that keeps going past a quote, or holds an expansion.
    expect(cdsElsewhere(`cd ${wt}"/../.." && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt}/$(echo ..)/.. && git commit -am x`, wt)).toBe(true)
    // The command name written as \cd or "cd".
    expect(cdsElsewhere('\\cd /r/main && git commit -am x', wt)).toBe(true)
    expect(cdsElsewhere('"cd" /r/main && git commit -am x', wt)).toBe(true)
    // zsh's `cd OLD NEW`, a quoted target with spaces, a line continuation, a redirect, chdir.
    expect(cdsElsewhere(`cd ${wt} /r/main && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd "${wt}/a b/../../.." && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && cd ${wt}\\\n/.. && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere('c\\\nd /r/main && git commit -am x', wt)).toBe(true)
    expect(cdsElsewhere('cd</dev/null /r/main && git commit -am x', wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && chdir /r/main && git commit -am x`, wt)).toBe(true)
    // A target with anything but plain path characters: a glued redirect, a zsh qualifier, a brace group, a glob.
    expect(cdsElsewhere(`cd ${wt}/..>/dev/null && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt}/..(/) && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt} && {cd ${wt}/..}; git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt}/.[.] && git commit -am x`, wt)).toBe(true)
    // Accepted false deny: a redirect glued to an in-tree target.
    expect(cdsElsewhere(`cd ${wt}/sub>/dev/null && ls`, wt)).toBe(true)
    // A cd inside backticks, and a target climbing out with `..`.
    expect(cdsElsewhere(`cd ${wt} && echo \`cd /r/main; git commit -am x\``, wt)).toBe(true)
    expect(cdsElsewhere(`cd ${wt}/../.. && git commit -am x`, wt)).toBe(true)
    expect(cdsElsewhere('echo \\" ; cd /r/main && git commit -am x; echo \\"', wt)).toBe(true)
    expect(bareGit(`cd ${wt} && echo "$(cd /r/main && git commit -am x)"`, wt)).toBe(true)
  })

  test('finds where a path lands through its nearest existing ancestor', async () => {
    const fake = (existing: Record<string, string>) => async (path: string) => existing[path]
    expect(await landingOf('/m/a.ts', fake({ '/m/a.ts': '/real/m/a.ts' }))).toBe('/real/m/a.ts')
    expect(await landingOf('/m/new/dir/x.md', fake({ '/m': '/real/m' }))).toBe('/real/m/new/dir/x.md')
    expect(await landingOf('/m/new/', fake({ '/': '/' }))).toBe('/m/new')
    expect(await landingOf('rel/a.ts', fake({ '/': '/' }))).toBeNull()
    expect(await landingOf('/nowhere/a', fake({}))).toBeNull()
  })

  test('reads #main-ok only as a whole word', () => {
    expect(hasMainOk('add the note #main-ok')).toBe(true)
    expect(hasMainOk('#main-ok')).toBe(true)
    expect(hasMainOk('no#main-ok')).toBe(false)
    expect(hasMainOk('#main-okay')).toBe(false)
    // As the first argument of a slash command (turn.start text).
    expect(hasMainOk('<command-name>/simo-dev:task-intake</command-name>\n<command-args>#main-ok</command-args>')).toBe(true)
  })
})


describe('background task helpers', () => {
  const run = (id: string, startedAt = 0) => ({ id, label: id, startedAt, status: 'running' as const, endedAt: null })

  test('reads the id of a backgrounded Bash or Agent call', () => {
    expect(bgIdOf({ stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'b1' })).toBe('b1')
    expect(bgIdOf({ status: 'async_launched', agentId: 'a1', description: 'd', prompt: 'p' })).toBe('a1')
    expect(bgIdOf({ status: 'completed', agentId: 'a1' })).toBeNull()
    expect(bgIdOf({ stdout: 'x' })).toBeNull()
    expect(bgIdOf('ok')).toBeNull()
  })

  test('starts, ends, settles and expires tasks', () => {
    let tasks = startTask([], run('a'))
    tasks = startTask(tasks, run('b'))
    expect(tasks.map(t => t.id)).toEqual(['a', 'b'])
    tasks = endTask(tasks, 'a', 'failed', 200)
    expect(tasks[0]).toEqual(expect.objectContaining({ status: 'failed', endedAt: 200 }))
    // Ending an already ended task changes nothing.
    expect(endTask(tasks, 'a', 'done', 250)).toEqual(tasks)
    // A stopped one goes, running or already ended.
    expect(endTask(tasks, 'a', 'stopped', 250).map(t => t.id)).toEqual(['b'])
    expect(endTask(tasks, 'b', 'stopped', 250).map(t => t.id)).toEqual(['a'])
    // b is no longer in flight at Stop: done.
    tasks = settle(tasks, [], 200)
    expect(tasks[1]).toEqual(expect.objectContaining({ status: 'done', endedAt: 200 }))
    expect(shownTasks(tasks, 200 + BG_KEEP - 1).map(t => t.id)).toEqual(['a', 'b'])
    expect(shownTasks(tasks, 200 + BG_KEEP).map(t => t.id)).toEqual([])
    // A settle past the window drops finished tasks for good.
    expect(settle(tasks, [], 200 + BG_KEEP)).toEqual([])
  })

  test('a task still in flight stays running', () => {
    expect(settle([run('a')], ['a'], 50)[0]?.status).toBe('running')
  })

  test('reads the task a notification reports on', () => {
    const text = (status: string) =>
      `<task-notification>\n<task-id>bjs54g9yb</task-id>\n<tool-use-id>toolu_1</tool-use-id>\n<status>${status}</status>\n<summary>x</summary>\n</task-notification>`
    expect(notifiedTasks(text('completed'))).toEqual([{ id: 'bjs54g9yb', status: 'done' }])
    expect(notifiedTasks(text('failed'))).toEqual([{ id: 'bjs54g9yb', status: 'failed' }])
    for (const status of ['killed', 'stopped']) expect(notifiedTasks(text(status))).toEqual([{ id: 'bjs54g9yb', status: 'stopped' }])
    expect(notifiedTasks('hello <task-id>x</task-id>')).toEqual([])
    // Several notifications dequeued together.
    const two = `${text('completed')}\n${text('failed').replace('bjs54g9yb', 'a1')}`
    expect(notifiedTasks(two)).toEqual([{ id: 'bjs54g9yb', status: 'done' }, { id: 'a1', status: 'failed' }])
  })

  test('cuts a long label', () => {
    expect(taskLabel('x'.repeat(60))).toBe(`${'x'.repeat(39)}…`)
    expect(taskLabel('  short  ')).toBe('short')
  })
})


describe('autorun resume time', () => {
  const T = Date.parse('2026-10-02T09:00:00Z')
  const at = (minutes: number) => new Date(T + minutes * 60_000).toISOString()

  test('is the idle time after the last turn with no used-up limit', () => {
    expect(autorunResumeAt(T, [])).toEqual({ at: T + AUTORUN_IDLE_MS, isLimit: false })
    expect(autorunResumeAt(T, [{ percentUsed: 99.9, resetsAt: at(60) }])).toEqual({ at: T + AUTORUN_IDLE_MS, isLimit: false })
  })

  test('waits for a used-up limit to reset, plus a minute', () => {
    expect(autorunResumeAt(T, [{ percentUsed: 100, resetsAt: at(80) }])).toEqual({ at: T + 81 * 60_000, isLimit: true })
    expect(autorunResumeAt(T, [{ percentUsed: 100, resetsAt: at(10) }, { percentUsed: 120, resetsAt: at(90) }])).toEqual({
      at: T + 91 * 60_000,
      isLimit: true,
    })
  })

  test('still counts a limit that reset less than a minute ago, after a long idle', () => {
    // Idle for two hours, the limit reset 30 s ago and still reads 100%: due 30 s from now, from the limit.
    expect(autorunResumeAt(T - 120 * 60_000, [{ percentUsed: 100, resetsAt: at(-0.5) }])).toEqual({ at: T + 30_000, isLimit: true })
  })

  test('ignores a used-up limit with no reset time, or one resetting before the idle rule', () => {
    expect(autorunResumeAt(T, [{ percentUsed: 100 }])).toEqual({ at: T + AUTORUN_IDLE_MS, isLimit: false })
    expect(autorunResumeAt(T, [{ percentUsed: 100, resetsAt: at(-1) }])).toEqual({ at: T + AUTORUN_IDLE_MS, isLimit: false })
    expect(autorunResumeAt(T, [{ percentUsed: 100, resetsAt: at(5) }])).toEqual({ at: T + AUTORUN_IDLE_MS, isLimit: false })
  })
})


describe('task worktrees', () => {
  test('finds a .worktrees path in a tool input', () => {
    expect(worktreeIn('git -C "/r/acme/.worktrees/foo-bar" status')).toBe('/r/acme/.worktrees/foo-bar')
    expect(worktreeIn('/r/acme/.worktrees/foo-bar/src/a.ts')).toBe('/r/acme/.worktrees/foo-bar')
    expect(worktreeIn('git status')).toBeNull()
    expect(worktreeIn('(cd /r/acme/.worktrees/foo-bar; make)')).toBe('/r/acme/.worktrees/foo-bar')
  })

  test('finds a desktop-app .claude/worktrees path in a tool input', () => {
    expect(worktreeIn('/r/acme/.claude/worktrees/brave-x/src/a.ts')).toBe('/r/acme/.claude/worktrees/brave-x')
    expect(worktreeIn('git -C "/r/acme/.claude/worktrees/brave-x" status')).toBe('/r/acme/.claude/worktrees/brave-x')
    expect(worktreeIn('/r/acme/.claude/reference/a.md')).toBeNull()
    expect(isDesktopTree('/r/acme/.claude/worktrees/brave-x')).toBe(true)
    expect(isDesktopTree('/r/acme/.worktrees/foo-bar')).toBe(false)
    expect(isDesktopTree('/r/acme/.claude/worktrees/brave-x/src')).toBe(false)
    expect(isTaskTree('/r/acme/.worktrees/foo-bar')).toBe(true)
    expect(isTaskTree('/r/acme/.claude/worktrees/brave-x')).toBe(true)
    expect(isTaskTree('/r/acme')).toBe(false)
    expect(isTaskTree('/r/acme/.worktrees/foo-bar/src')).toBe(false)
  })
})
