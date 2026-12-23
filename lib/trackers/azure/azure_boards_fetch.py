#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Print one Azure Boards work item as plain text, with its last comments.

The scope_fetch_cmd of the `azure-boards` tracker type (lib/tracker_config.py).

Usage:
    azure_boards_fetch.py <TICKET_KEY> <COMMENTS>

<COMMENTS> is how many of the latest comments to print, 0 for none, 200 at most. Description, repro steps and acceptance
criteria are printed when the item has them; HTML becomes text, Markdown stays as it is.

Exit codes: 0 printed; 1 wrong arguments or no project address; 3 Azure DevOps refused or gave no usable answer.
"""
from __future__ import annotations

import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boards_common as boards  # noqa: E402
from boards_common import az  # noqa: E402

SECTIONS = (("", "System.Description"), ("Repro steps", "Microsoft.VSTS.TCM.ReproSteps"),
            ("Acceptance criteria", "Microsoft.VSTS.Common.AcceptanceCriteria"))
BLOCKS = {"address", "blockquote", "dd", "div", "dl", "dt", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "ol", "p", "pre", "table", "tr", "ul"}
MAX_COMMENTS = 200


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.bullet, self.lists, self.pre, self.hidden, self.href = "", "", 0, 0, 0, ""

    def new_line(self):
        if self.out and not self.out.endswith("\n") and self.out != self.bullet:  # a block right after its bullet stays there
            self.out += "\n"

    def handle_starttag(self, tag, attrs):
        if tag in BLOCKS or tag == "li":
            self.new_line()
        if tag in ("ul", "ol"):
            self.lists += 1
        elif tag == "li":
            self.out += "  " * (self.lists - 1) + "- "
            self.bullet = self.out
        elif tag == "br":
            self.out += "\n"
        elif tag in ("td", "th") and not self.out.endswith("\n"):
            self.out += " | "
        elif tag == "img":
            self.out += "[image]"
        elif tag == "a":
            self.href = dict(attrs).get("href") or ""
        self.pre += tag == "pre"
        self.hidden += tag in ("style", "script")

    def handle_endtag(self, tag):
        if tag == "a":
            if self.href.startswith(("http://", "https://")) and not self.out.endswith(self.href):
                self.out += f" ({self.href})"
            self.href = ""
        if tag in ("ul", "ol"):
            self.lists = max(0, self.lists - 1)
        if tag == "li":
            self.bullet = ""
        if tag in BLOCKS or tag == "li":
            self.new_line()
        self.pre = max(0, self.pre - (tag == "pre"))
        self.hidden = max(0, self.hidden - (tag in ("style", "script")))

    def handle_data(self, data):
        if self.hidden:
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
            if self.out.endswith(("\n", " ")) or not self.out:
                data = data.lstrip()
        self.out += data


def plain(text: str | None, kind: str | None) -> str:
    """The text of a field or comment; `kind`: the format the server says it has, `html` or `markdown`."""
    if str(kind).lower() == "markdown":
        text = html.unescape(text or "")  # `<` and `>` are stored escaped
    else:
        parser = _Text()
        parser.feed(text or "")
        parser.close()
        text = re.sub(r"[ \t]+$", "", parser.out.replace("\xa0", " "), flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def related(item: dict, prefix: str, kind: str) -> str:
    return ", ".join(f"{prefix}-{link['url'].rsplit('/', 1)[-1]}" for link in item.get("relations") or []
                     if link["rel"] == f"System.LinkTypes.Hierarchy-{kind}")


def render(key: str, slug: str, item: dict) -> str:
    fields, formats, prefix = item["fields"], item.get("multilineFieldsFormat") or {}, key.rpartition("-")[0]
    lines = [f"{key}: {fields['System.Title']}", f"Type: {fields['System.WorkItemType']}", f"Status: {fields['System.State']}"]
    for label, value in (("Assigned to", (fields.get("System.AssignedTo") or {}).get("displayName")), ("Tags", fields.get("System.Tags")),
                         ("Parent", related(item, prefix, "Reverse")), ("Children", related(item, prefix, "Forward"))):
        if value:
            lines.append(f"{label}: {value}")
    lines.append(f"URL: {boards.web_url(slug, item['id'])}")
    texts = [(title, plain(fields.get(field), formats.get(field))) for title, field in SECTIONS]
    for title, text in texts:
        if text:
            lines += ["", *([f"--- {title} ---"] if title else []), text]
    if not any(text for _, text in texts):
        lines += ["", "(no description)"]
    return "\n".join(lines) + "\n"


def render_comments(answer: dict) -> str:
    shown = answer["comments"][::-1]
    lines = ["", f"--- last {len(shown)} of {answer['totalCount']} comments ---"] if shown else []
    for comment in shown:
        author = (comment.get("createdBy") or {}).get("displayName") or "unknown"
        lines += ["", f"{author}, {comment['createdDate']}:", plain(comment.get("text"), comment.get("format"))]
    return "\n".join(lines) + "\n" if lines else ""


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit():
        raise boards.UsageError("usage: azure_boards_fetch.py <TICKET_KEY> <COMMENTS>")
    key, count = argv[0], min(int(argv[1]), MAX_COMMENTS)
    slug, number = boards.ticket(key)
    text = render(key, slug, boards.get_item(slug, number))
    if count:
        text += render_comments(az.request("GET", slug, f"wit/workItems/{number}/comments", {"$top": count, "order": "desc"},
                                           version=boards.COMMENTS_VERSION))
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(boards.run(main))
