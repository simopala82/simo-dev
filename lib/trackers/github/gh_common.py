"""What the GitHub Issues scripts in this folder share: the ticket key format and the `gh` call."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

TICKET_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]+-([0-9]+)$")


def run_gh(args: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        print(f"{Path(sys.argv[0]).stem}: gh CLI not found on PATH", file=sys.stderr)
        sys.exit(3)
