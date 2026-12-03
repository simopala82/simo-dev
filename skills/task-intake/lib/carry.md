# Carry files into the phase-5 worktree

Read when `simo-dev:grill-me`, escalated from phase 3, wrote files (spec, mockup, `CONTEXT.md`, ADRs) in the session's checkout `<repo>`, and phase 5's `<WT>` is another checkout. Part 1 runs before phase 5, part 2 right after it.

Not `mv` or `cp`: a modified tracked file would leave a deletion behind, and a copy left behind blocks a later `git pull --ff-only`. Not the stash: `refs/stash` is one stack shared by every worktree, so a push here and a pop there can pair with another session's entry. A commit on a detached HEAD keeps the base branch still; worktrees share the object database, so `<carry-sha>` is readable from `<WT>`.

## Part 1: before phase 5

First check every path is yours (`-uall` lists files inside an untracked dir):

```bash
git -C "<repo>" status --porcelain -uall -- CONTEXT.md docs/adr docs/specs docs/plans
```

Nothing yours → skip this file. A path you did not write this session → in the block below (the copy you run, not this file), replace the pathspec on both `FILES` lines with your own paths.

```bash
git -C "<repo>" symbolic-ref --short HEAD || { echo "STOP: detached base checkout"; exit 1; }   # <basebranch>
git -C "<repo>" fetch origin <base> --quiet || { echo "STOP: fetch failed"; exit 1; }
[ -z "$(git -C "<repo>" ls-files -u)" ] || { echo "STOP: unmerged paths in the base checkout"; exit 1; }
git -C "<repo>" switch --detach || { echo "STOP: detach refused, nothing has moved"; exit 1; }
git -C "<repo>" rev-parse HEAD                 # <pre-sha>
FILES=()
while IFS= read -r -d '' f; do [ -n "$f" ] && FILES+=("$f"); done < <(
  git -C "<repo>" diff --name-only -z HEAD -- CONTEXT.md docs/adr docs/specs docs/plans
  git -C "<repo>" ls-files --others --exclude-standard -z -- CONTEXT.md docs/adr docs/specs docs/plans)
[ ${#FILES[@]} -gt 0 ] && git -C "<repo>" add -- "${FILES[@]}"
git -C "<repo>" -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -m "CARRY: do not push"
git -C "<repo>" rev-parse HEAD                 # <carry-sha>
git -C "<repo>" switch "<basebranch>" || { echo "STOP: still detached on <carry-sha>"; exit 1; }
```

`<carry-sha>` equal to `<pre-sha>` → nothing was carried: skip part 2, never cherry-pick it (on a checkout ahead of `origin/<base>` that would stage an unrelated commit). Keep `<carry-sha>` for part 2.

## Part 2: after phase 5

```bash
git -C "<WT>" cherry-pick -n "<carry-sha>" \
  || { echo "STOP: collision, or <WT> is missing; do NOT run the reset below"; exit 1; }
git -C "<WT>" reset --quiet                 # index back to HEAD; the files stay on disk
```

A file that was staged-new in `<repo>` comes back untracked: `git add` it again if it belongs in the first commit.

## Rules

- Never soften a line that fails closed (the four before `<pre-sha>`, the `switch` back, the `cherry-pick`) into a print. Every `-C` is needed: run bare from another cwd, git acts on that repo instead.
- `core.hooksPath=/dev/null`, not `--no-verify`: a failing `prepare-commit-msg` hook would abort the commit with the files staged.
- The `ls-files -u` test catches an unmerged index the detach does not refuse.
- Recovery after a `STOP` past the `switch` back: `<carry-sha>` is the only handle. `git -C "<repo>" cherry-pick -n "<carry-sha>"` puts the files back in `<repo>`. After a collision `<WT>` keeps the conflicted index with no `CHERRY_PICK_HEAD` (so `--abort` fails): clear it with `git -C "<WT>" reset --hard`, or resolve the unmerged paths by hand and then run the `reset --quiet`.
- A permission classifier refusing the detach + commit sequence → ask the user to allow it; no `mv` fallback.
