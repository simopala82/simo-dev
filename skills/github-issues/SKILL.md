---
name: github-issues
description: Use to create a GitHub issue as a simo-dev ticket (task-intake's create_skill for a prefix of type github-issues), with sub-issues for a split, or to set up GitHub Issues as the tracker of a repo. Ticket keys are <PREFIX>-<N>, N the issue number.
---

# GitHub Issues as the tracker

A ticket key is `<PREFIX>-<N>`: N is the issue number in the repo `gh` resolves from the working directory. Nothing checks that the prefix belongs to that repo, so run every command from the right checkout and look at the repo name it prints.

## Setup

```bash
R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
python3 "$R/lib/tracker_config.py" set <PREFIX> type github-issues
```

`<PREFIX>`: 2 or more uppercase letters or digits, starting with a letter. That one line covers fetch, comments, transitions, this skill, sub-issues, closing on merge and the `Closes #N` line of the PR. Needs `gh`, logged in to the server of the repo (GitHub Enterprise: `gh auth login --hostname <host>`).

## Create

1. `gh repo view --json url -q .url` prints `https://<host>/<owner/repo>`. Tell the user that repo, and wait for their explicit yes: from a wrong directory the next command writes an issue in someone else's repo, with no dry run.
2. Write the caller's description, unchanged, to a temp file, then `gh issue create --repo "<host>/<owner/repo>" --title "<title>" --body-file "<file>"`.
3. The number at the end of the printed URL gives the key: `<PREFIX>-<N>`.

No `--assignee`: the move to In Progress assigns the issue.

## Sub-issues

With a parent key `<PREFIX>-<P>`, create each child as above (one yes covers the batch), with `Part of #<P>` as the first line of its body, then link it:

```bash
SID=$(gh api --hostname "<host>" "repos/<owner/repo>/issues/<N>" --jq .id)
gh api --hostname "<host>" -X POST "repos/<owner/repo>/issues/<P>/sub_issues" -F sub_issue_id="$SID"
gh api --hostname "<host>" "repos/<owner/repo>/issues/<P>/sub_issues" --jq '.[].number'
```

- `sub_issue_id` is the issue's `id`, not its number, and must go as an integer: `-F`, not `-f`.
- The last command must list `<N>`. A failed link → report it, no blind retry.
- A dependency between children goes in the child's body: `Depends on #<M>`.
- The parent closes by hand, after its last child.

## What a transition does

- `In Progress`: adds the `in-progress` label and assigns you. `Closed`: closes the issue and removes the label. Any other state: nothing.
- Both also set the `Status` of a linked GitHub Project, when it has one with that option.
- An issue spread over several PRs: write `Refs #N` in the PR body, in place of `Closes #N`, before the merge. The issue then stays open until a PR closes it, or `gh issue close <N>`. Cases and limits: docstring of `${CLAUDE_PLUGIN_ROOT}/lib/trackers/github/github_issue_transition.py`.
