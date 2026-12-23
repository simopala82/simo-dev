#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Move an Azure Boards work item forward to a target state.

The transition_cmd of the `azure-boards` tracker type (lib/tracker_config.py).

Usage:
    azure_boards_transition.py <TICKET_KEY> <TARGET_STATE> [--leaf-only] [--sync-parent] [--clear-blocked]

State names change with the process and with the type of the item, their category does not, so the states and their
categories are read from the server. <TARGET_STATE>, in any case and spacing:
    In Progress              the InProgress category: its state of that name, else its first one not named Resolved (Active, Doing)
    Resolved                 the state of that name, in any category; else the Resolved category, else Completed
    Done, Closed, Completed  the Completed category
    any other name           the state with that name; a type without one stays where it is
Only forward: Proposed, InProgress, Resolved, Completed, and inside a category the order in which the server lists its states.
A customized type can list them in another order than the flow's, so two exceptions: the state `In Progress` goes to is the
first of its category, and Resolved comes after a Code Review of the same category.
An item already there or past it, or in a Removed state, stays where it is. Each of these no-ops says so on stderr, exit 0.
Resolved goes by name first because its category changes with the type: Agile has it in InProgress for a user story, a feature
or an epic, CMMI for a requirement or a task, and by category alone the merge would close those.

The three flags are accepted and do nothing here: a parent is moved by hand, and there is no Blocked flag.
DEV_FLOW_NO_TRACKER=1: exit 0, nothing asked.

Exit codes: 0 moved, or nothing to do; 1 wrong arguments or no project address; 3 Azure DevOps refused (a rule of the
process, a change made meanwhile) or gave no usable answer.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boards_common as boards  # noqa: E402
from boards_common import az  # noqa: E402

FLAGS = {"--leaf-only", "--sync-parent", "--clear-blocked"}
ORDER = ("Proposed", "InProgress", "Resolved", "Completed")
BY_CATEGORY = {"inprogress": ("InProgress",), "resolved": ("Resolved", "Completed"),
               "done": ("Completed",), "closed": ("Completed",), "completed": ("Completed",)}


def _norm(name: str) -> str:
    return re.sub(r"[\s/_-]", "", name).lower()


def _in_flow_order(states: list[tuple[str, str]]) -> dict[str, str]:
    """{name: category}, in the order the flow goes through the states: see the module docstring."""
    categories = dict(states)
    names = list(categories)
    working = [name for name in names if categories[name] == "InProgress"]
    if working:
        start = min(working, key=lambda name: (_norm(name) != "inprogress", _norm(name) == "resolved"))
        names.remove(start)
        names.insert(0, start)
    resolved, review = (next((name for name in names if _norm(name) == wanted), "") for wanted in ("resolved", "codereview"))
    if resolved and review and categories[resolved] == categories[review] and names.index(resolved) < names.index(review):
        names.remove(resolved)
        names.insert(names.index(review) + 1, resolved)
    return {name: categories[name] for name in names}


def _of_category(categories: dict[str, str], wanted: tuple[str, ...], target: str) -> str:
    """The state called `target` in the first of the `wanted` categories that has states, else the first one there."""
    first = next((c for c in wanted if c in categories.values()), None)
    found = [name for name, category in categories.items() if category == first]
    return next((name for name in found if _norm(name) == _norm(target)), found[0] if found else "")


def destination(states: list[tuple[str, str]], now: str, target: str) -> tuple[str, str]:
    """(state to move to, "") or ("", why the item stays). `states`: (name, category), as the server lists them."""
    categories = _in_flow_order(states)
    names = list(categories)
    category = categories.get(now)
    if category is None:
        raise az.AzureError(f"the state {now!r} is not one of its type: {', '.join(names) or 'none listed'}")
    if category not in ORDER:
        return "", f"{now} is outside the flow"
    named = next((name for name in names if _norm(name) == _norm(target)), "")
    by_category = _norm(target) in BY_CATEGORY and not (named and _norm(target) == "resolved")
    goal = _of_category(categories, BY_CATEGORY[_norm(target)], target) if by_category else named
    goal_category = categories.get(goal)
    if goal_category not in ORDER:
        return "", f"its type has no state for {target!r}"

    def position(name: str) -> tuple[int, int]:
        return ORDER.index(categories[name]), names.index(name)

    if position(goal) <= position(now) or by_category and goal_category == category:
        return "", f"{now} is already at or past {target!r}"
    return goal, ""


def main(argv: list[str]) -> int:
    if os.environ.get("DEV_FLOW_NO_TRACKER") == "1":
        return 0
    args = [arg for arg in argv if arg not in FLAGS]
    if len(args) != 2 or args[1].startswith("--"):
        raise boards.UsageError("usage: azure_boards_transition.py <TICKET_KEY> <TARGET_STATE> [--leaf-only] [--sync-parent] [--clear-blocked]")
    key, target = args
    slug, number = boards.ticket(key)
    item = boards.get_item(slug, number)
    kind, now = item["fields"]["System.WorkItemType"], item["fields"]["System.State"]
    listed = az.request("GET", slug, f"wit/workitemtypes/{quote(kind, safe='')}/states")["value"]
    goal, why = destination([(state["name"], state["category"]) for state in listed], now, target)
    if not goal:
        print(f"azure_boards_transition: {key} not moved: {why}", file=sys.stderr)
        return 0
    after = boards.set_field(slug, item, "System.State", goal)["fields"]["System.State"]
    if after != goal:
        raise az.AzureError(f"{key} is in {after}, not in {goal}")
    print(f"azure_boards_transition: {key} moved from {now} to {goal}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(boards.run(main))
