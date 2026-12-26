export type Options = { editLock: boolean; worktreeGuard: boolean; usage: boolean }

// What `git status` says about a work tree. A detached HEAD has no branch: `detachedAt` is its short commit.
export type GitState = { branch: string | null; detachedAt: string | null; changed: number; ahead: number; behind: number }

export type Place = GitState & {
  // git's toplevel of the tree on show, or the folder itself outside a repo.
  root: string
  folder: string
  // The repo owning a task worktree; null for a main checkout or outside a repo.
  repo: string | null
  isRepo: boolean
  ticket: string | null
  // From the `browse_url` simo-dev's tracker config has for the ticket's prefix; null: no link, no ticket shown.
  ticketUrl: string | null
}

export type Forge = 'gitlab' | 'github'

export type MergeRequest = { ref: string; url: string; state: 'open' | 'draft' | 'merged' | 'closed' }

// The forge's answer for one branch at `at`: what to show while it is the current branch (`found`, empty: no MR)
// and its newest MR whatever its state (`latest`), shown once the session has moved to another branch.
export type MrCache = { at: number; found: MergeRequest[]; latest: MergeRequest | null }

// A branch the session has been on, in the repo at `root`.
export type SeenBranch = { root: string; branch: string }

export type BgTask = {
  id: string
  label: string
  startedAt: number
  status: 'running' | 'done' | 'failed'
  endedAt: number | null
  // A simo-dev:code-reviewer run: edits wait for it to end.
  isReview?: true
}

// One step of the task list Claude keeps in the desktop app.
export type PlanStep = { content: string; status: 'pending' | 'in_progress' | 'completed' }

// Closed at the end of a turn, the list keeps its steps: a later turn may go on with it.
export type Plan = { steps: PlanStep[]; isClosed: boolean }

// The main checkout owning the followed tree; `main` null: it has none (a bare repo, a submodule).
export type MainCheckout = { tree: string; main: string | null }

export type UsedLimit = { percentUsed: number; resetsAt?: string }

// The engine's figures as last read, and what the session's turns add to them.
export type Usage = {
  // How full the context is; null until a response of the conversation tells.
  tokens: number | null
  percent: number | null
  window: number
  limits: (UsedLimit & { kind: string })[]
  // Null: nothing is cached.
  cacheExpiresAt: number | null
  // `tokens` at the last main turn ends, oldest first.
  fills: number[]
  // The cached share of the last main turn that counted any, in percent.
  hit: number | null
}

declare module 'claude-code' {
  interface PluginState {
    'simo-dev-status': {
      place: Place | null
      // Keyed `<root>@<branch>`.
      mrs: Record<string, MrCache>
      seenBranches: SeenBranch[]
      // Written each minute, to redraw what on show depends on the time.
      clock: number
      // Whether simo-dev's autorun drives the followed tree; false also outside a repo, or without simo-dev.
      isAutorun: boolean
      // The task worktree last named in a tool input.
      worktree: string | null
      // The last simo-dev skill that ran, with the phase it is in when it told one: `task-intake/review`.
      step: string | null
      // Claude's task list; no steps: none yet.
      plan: Plan
      mainCheckout: MainCheckout | null
      // The user typed #main-ok: both guards are off until the turn completes.
      isGuardOff: boolean
      bgTasks: BgTask[]
      // autorun watchdog: this session ran simo-dev:autorun-task-intake; turns started and not completed; the last
      // main turn's end; a resume submitted and not yet started; the turn a resume started; API errors in a row.
      isAutorunDriver: boolean
      openTurns: string[]
      idleSince: number | null
      resumePendingSince: number | null
      resumeTurnId: string | null
      resumeErrors: number
      // Null until the first reading, or with the `usage` option off.
      usage: Usage | null
      // The cache expiry the last toast warned about.
      cacheWarnedFor: number | null
    }
  }
}
