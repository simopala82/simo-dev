#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Print the open review comments of an Azure Repos PR.

Usage: fetch_azure_threads.py <organization/project/repo> <pr_number>

Same output and failure contract as lib/fetch_pr_threads.py: `## <author> — <path> line <N>` and the comment, or
`No open review comments found.`; a failed fetch prints the UNAVAILABLE marker, rc 2, and never that sentence.
A thread counts as open unless its status says it is done. A vote without a comment is not shown.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import azure_devops as az  # noqa: E402
from fetch_pr_threads import unverifiable  # noqa: E402

DONE = {"fixed", "wontFix", "closed", "byDesign"}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit() or argv[0].count("/") != 2:
        unverifiable("Usage: fetch_azure_threads.py <organization/project/repo> <pr_number>")
    slug, number = argv
    try:
        threads = az.request("GET", slug, f"{az.repo_path(slug)}/pullRequests/{number}/threads").get("value")
    except az.AzureError as e:
        unverifiable(f"Error: could not fetch the threads of PR !{number}: {e}")
    if not isinstance(threads, list):
        unverifiable(f"Error: the answer for PR !{number} has no list of threads")
    count = 0
    for thread in threads:
        if thread.get("isDeleted") or thread.get("status") in DONE:
            continue
        where = thread.get("threadContext") or {}
        path = (where.get("filePath") or "").lstrip("/") or "(general comment)"
        line = (where.get("rightFileStart") or where.get("leftFileStart") or {}).get("line", "?")
        for comment in thread.get("comments") or []:
            if comment.get("isDeleted") or comment.get("commentType") == "system":
                continue
            print(f"## {(comment.get('author') or {}).get('displayName')} — {path} line {line}")
            print(comment.get("content") or "")
            print()
            count += 1
    if not count:
        print("No open review comments found.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main(sys.argv[1:]))
