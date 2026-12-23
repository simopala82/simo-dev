#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Create an Azure Boards work item. Called by the skill simo-dev:azure-boards.

Usage:
    azure_boards_create.py <PREFIX> --title TITLE --body-file FILE [--type TYPE] [--parent KEY] [--dry-run]

The project is the one of <PREFIX> in tracker.json. FILE is UTF-8 Markdown and becomes the description, or the repro steps
for a type that has them (a Bug), since its form does not show a description.
--type: a type of the project, in any case. Default: the project's own default requirement type (Issue, User Story,
Product Backlog Item, Requirement), or its default task type with --parent.
--parent: the new item becomes a child of that one, which has the same prefix.
--dry-run: reads the project, prints what would be created, creates nothing.

Prints the key of the new item and its address, one per line.

Exit codes: 0 created, or dry run done; 1 wrong arguments, unknown type, or no project address; 2 a missing or unknown
option; 3 Azure DevOps refused or gave no usable answer.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boards_common as boards  # noqa: E402
from boards_common import az  # noqa: E402

REPRO_STEPS = "Microsoft.VSTS.TCM.ReproSteps"


def type_of(slug: str, name: str | None, child: bool) -> dict:
    """The work item type as the project defines it."""
    if not name:
        category = "Microsoft.TaskCategory" if child else "Microsoft.RequirementCategory"
        name = az.request("GET", slug, f"wit/workitemtypecategories/{category}")["defaultWorkItemType"]["name"]
    types = [t for t in az.request("GET", slug, "wit/workitemtypes")["value"] if not t.get("isDisabled")]
    found = next((t for t in types if t["name"].casefold() == name.casefold()), None)
    if not found:
        raise boards.UsageError(f"the project has no type {name!r}, it has: {', '.join(t['name'] for t in types)}")
    return found


def document(slug: str, kind: dict, title: str, text: str, parent: str) -> list[dict]:
    field = REPRO_STEPS if REPRO_STEPS in {f["referenceName"] for f in kind["fields"]} else "System.Description"
    # `&` stays as it is in a field, unlike in a comment: Microsoft's MCP server, the only reference found, does the same.
    values = {"/fields/System.Title": title, f"/fields/{field}": text.replace("<", "&lt;").replace(">", "&gt;"),
              f"/multilineFieldsFormat/{field}": "Markdown"}
    if parent:
        values["/relations/-"] = {"rel": "System.LinkTypes.Hierarchy-Reverse",
                                  "url": f"{az.API}/{quote(slug.split('/')[0])}/_apis/wit/workItems/{parent}"}
    return [{"op": "add", "path": path, "value": value} for path, value in values.items()]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("prefix")
    parser.add_argument("--title", required=True)
    parser.add_argument("--body-file", required=True)
    parser.add_argument("--type")
    parser.add_argument("--parent", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    args.prefix = args.prefix.upper()
    if not args.title.strip():
        raise boards.UsageError("the title is empty")
    if args.parent and args.parent.rpartition("-")[0] != args.prefix:
        raise boards.UsageError(f"the parent {args.parent!r} is not a {args.prefix}-<N> key")
    slug, text = boards.project_of(args.prefix), boards.read_body(args.body_file)
    parent = boards.ticket(args.parent)[1] if args.parent else ""
    if parent:
        boards.get_item(slug, parent)
    kind = type_of(slug, args.type, bool(parent))
    if args.dry_run:
        print(f"dry run, nothing created\nproject: {slug.rstrip('/')}\ntype: {kind['name']}\ntitle: {args.title}"
              + (f"\nparent: {args.parent}" if parent else ""))
        return 0
    new = boards.write("POST", slug, "wit/workitems/$" + quote(kind["name"], safe=""),
                       body=document(slug, kind, args.title, text, parent))
    print(f"{args.prefix}-{new['id']}\n{boards.web_url(slug, new['id'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(boards.run(main))
