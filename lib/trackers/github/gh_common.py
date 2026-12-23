"""What the GitHub Issues scripts in this folder share: the ticket key format, the `gh` call and its server."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

TICKET_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]+-([0-9]+)$")
REPO_URL_ARGS = ["repo", "view", "--json", "url", "-q", ".url"]


def run_gh(args: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        print(f"{Path(sys.argv[0]).stem}: gh CLI not found on PATH", file=sys.stderr)
        sys.exit(3)


def target_repo(url: str) -> tuple[str, str]:
    """(owner/repo, the same with the host in front unless it is github.com) of a repo's web URL, REPO_URL_ARGS' answer.

    Every later gh call of this process then goes to that server. Without GH_HOST, `gh api`, `gh project` and
    `--repo owner/repo` go to github.com when gh is logged in there too, and `gh project` has no flag for the host."""
    parts = urlsplit(url.strip())
    host, repo = parts.hostname, parts.path.strip("/")
    os.environ["GH_HOST"] = host
    return repo, repo if host == "github.com" else f"{host}/{repo}"
