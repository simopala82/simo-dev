"""Tests for lib/fetch_pr_threads.py: which host its `gh api graphql` calls go to."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "fetch_pr_threads.py"
EMPTY = {"data": {"repository": {"pullRequest": {
    "reviewThreads": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}, "reviews": {"nodes": []}}}}}


@pytest.mark.parametrize("args,host", [([], "github.com"), (["github.example.com"], "github.example.com")])
def test_every_query_goes_to_the_given_host(tmp_path, args, host):
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\nfor a in \"$@\"; do printf '%s\\0' \"$a\"; done >> '{tmp_path}/calls'\n"
                  f"printf '\\n--\\n' >> '{tmp_path}/calls'\ncat <<'E'\n{json.dumps(EMPTY)}\nE\n")
    gh.chmod(0o755)
    got = subprocess.run([sys.executable, str(SCRIPT), "o/r", "7", *args], capture_output=True, text=True,
                         env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert got.returncode == 0, got.stderr
    assert "No open review comments found." in got.stdout
    calls = [c.split("\0") for c in (tmp_path / "calls").read_text().split("\n--\n") if c]
    assert len(calls) == 2  # threads, then reviews
    assert all(c[c.index("--hostname") + 1] == host for c in calls)
