---
name: azure-boards
description: Use to create an Azure Boards work item as a simo-dev ticket (task-intake's create_skill for a prefix of type azure-boards), with child items for a split, or to set up Azure Boards as the tracker of a project. Ticket keys are <PREFIX>-<N>, N the work item number.
---

# Azure Boards as the tracker

A ticket key is `<PREFIX>-<N>`: N is the work item number in the project the prefix is set up for. Azure DevOps Services only (`dev.azure.com`, `*.visualstudio.com`), not a self-hosted server.

## Setup

```bash
R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
python3 "$R/lib/tracker_config.py" set <PREFIX> type azure-boards
python3 "$R/lib/tracker_config.py" set <PREFIX> url https://dev.azure.com/<organization>/<project>
```

`<PREFIX>`: 2 or more uppercase letters or digits, starting with a letter. A space in the project name is `%20`. Sign-in: `${CLAUDE_PLUGIN_ROOT}/docs/canonical-flow.md`, "Azure Repos", with the token scope Work items (read & write). The user makes the token and stores it: never ask for it in chat.

Code on GitHub, not on Azure Repos → also `python3 "$R/lib/tracker_config.py" set <PREFIX> pr_body_ticket_line "AB#{number}"`: a plain `#12` there names an issue of the repo.

Check: `python3 "$R/lib/tracker_config.py" run <PREFIX> scope_fetch_cmd <PREFIX>-<N> 3`, with an item that exists.

## Create

1. Write the caller's description, unchanged, to a temp file, then:

   ```bash
   R="${CLAUDE_PLUGIN_ROOT}"; [ -d "$R" ] || R="$HOME/.claude/local-marketplace/simo-dev"; [ -d "$R" ] || R="$(find -H "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -mindepth 3 -maxdepth 3 -type d 2>/dev/null | grep "/simo-dev/[^/]*$" | sort -V | tail -1)"
   python3 "$R/lib/trackers/azure/azure_boards_create.py" <PREFIX> --title "<title>" --body-file "<file>" --dry-run
   ```

   Type: the project's default one, unless the user or the caller names another (`--type "<type>"`). An unknown type prints the valid ones.
2. Tell the user the project, type and title it prints, and wait for their explicit yes.
3. Same command without `--dry-run`: it prints the key and the address. `may have gone through` → look in the project first, no blind retry.

The item is left unassigned, in its first state: the flow assigns and moves it.

## Child items

With a parent key, create each child as above with `--parent <PREFIX>-<P>` (one yes covers the batch). Default type: the project's task type; an Epic as parent wants `--type` with the requirement type (Issue, User Story, Product Backlog Item, Requirement). A dependency between children goes in the child's description: `Depends on #<M>`. The parent is moved and closed by hand.

## What a transition does

- It goes by the category of a state and only forward: `In Progress` → Active, Doing or Committed; after the merge, Resolved where the type has it, else Done or Closed. To always close: `set <PREFIX> post_merge_state Completed`.
- `CodeReview`, asked when the PR is created, moves the item only when its type has a state with that name.
- Cases and limits: docstring of `${CLAUDE_PLUGIN_ROOT}/lib/trackers/azure/azure_boards_transition.py`.
