#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Assign an Azure Boards work item to the user of the token.

The assign_cmd of the `azure-boards` tracker type (lib/tracker_config.py). Already theirs: nothing is written.

Usage:
    azure_boards_assign.py <TICKET_KEY>

The user is the account name `connectionData` gives, which is what the official CLI does for `--assigned-to me`.
DEV_FLOW_NO_TRACKER=1: exit 0, nothing asked.

Exit codes: 0 assigned, or already was; 1 wrong arguments or no project address; 3 Azure DevOps refused or gave no usable answer.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boards_common as boards  # noqa: E402
from boards_common import az  # noqa: E402


def current_account(slug: str) -> str:
    user = az.request("GET", slug.split("/")[0] + "//", "connectionData", version="7.1-preview.1").get("authenticatedUser") or {}
    account = ((user.get("properties") or {}).get("Account") or {}).get("$value")
    if not account or str(user.get("descriptor")).startswith("System:PublicAccess"):  # a bad token on a public project
        raise az.AzureError("Azure DevOps does not say which user this sign-in belongs to: not assigned")
    return account


def main(argv: list[str]) -> int:
    if os.environ.get("DEV_FLOW_NO_TRACKER") == "1":
        return 0
    if len(argv) != 1:
        raise boards.UsageError("usage: azure_boards_assign.py <TICKET_KEY>")
    slug, number = boards.ticket(argv[0])
    item = boards.get_item(slug, number)
    me = current_account(slug)
    if ((item["fields"].get("System.AssignedTo") or {}).get("uniqueName") or "").casefold() == me.casefold():
        print(f"azure_boards_assign: {argv[0]} is already yours", file=sys.stderr)
        return 0
    boards.set_field(slug, item, "System.AssignedTo", me)
    print(f"azure_boards_assign: {argv[0]} is now yours", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(boards.run(main))
