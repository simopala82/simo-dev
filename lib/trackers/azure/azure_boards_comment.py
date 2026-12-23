#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Post one file as one comment of an Azure Boards work item.

The comment_cmd of the `azure-boards` tracker type (lib/tracker_config.py).

Usage:
    azure_boards_comment.py <TICKET_KEY> <BODY_FILE>

<BODY_FILE> is UTF-8 Markdown. `<`, `>` and `&` are sent escaped, as Microsoft's own MCP server does.
DEV_FLOW_NO_TRACKER=1: exit 0, nothing asked.

Exit codes: 0 posted; 1 wrong arguments, an unreadable or empty file, or no project address; 3 Azure DevOps refused or
gave no usable answer.
"""
from __future__ import annotations

import html
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boards_common as boards  # noqa: E402


def main(argv: list[str]) -> int:
    if os.environ.get("DEV_FLOW_NO_TRACKER") == "1":
        return 0
    if len(argv) != 2:
        raise boards.UsageError("usage: azure_boards_comment.py <TICKET_KEY> <BODY_FILE>")
    slug, number = boards.ticket(argv[0])
    text = boards.read_body(argv[1])
    boards.get_item(slug, number)  # refuses an item of another project
    boards.write("POST", slug, f"wit/workItems/{number}/comments", query={"format": "markdown"},
                 body={"text": html.escape(text, quote=False)}, version=boards.COMMENTS_VERSION)
    return 0


if __name__ == "__main__":
    raise SystemExit(boards.run(main))
