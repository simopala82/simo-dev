#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Detect the git forge and repo slug from origin. Python port of detect_remote.sh
(OSS migration step 7c) -- same URL classification (git@host:path.git,
ssh://git@host/path, https://host/path[.git]), same SSH host-alias resolution via
`ssh -G`, same DETECT_REMOTE_URL test-isolation override.

The forge of a host: its entry in ~/.claude/simo-dev/forge.json (lib/forge_config.py), else the
built-in rules of each forge (`api_host` in lib/forges/): gitlab.* is GitLab, github.com is GitHub, dev.azure.com and
*.visualstudio.com are Azure DevOps.

Usage: detect_remote.py <worktree-abs>
Prints `FORGE=<name>  SLUG=<owner/repo>  API_HOST=<hostname>` to stdout (Azure DevOps: SLUG is organization/project/repo) and
exits 0 on success. On failure (missing argument, unresolvable forge) prints a
message to stderr and exits 1 -- this is a deliberate contract CHANGE from the bash
predecessor (approved design, Decision 1): the bash version was `source`d and
`export`ed FORGE/SLUG/API_HOST into the caller's shell, which a Python subprocess
cannot do. Its callers are now Python (lib/mr_create.py and lib/mr_followup.py import
detect()); the stdout line stays for a manual run.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys

_LIB_DIR = os.path.dirname(os.path.abspath(__file__))
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)
import forge_config  # noqa: E402
from forges import FORGES  # noqa: E402
from forges.azure import canonical_url  # noqa: E402

_SUPPORTED_URLS = ("https://", "http://", "git@", "ssh://git@")


def _classify(names: list[str]) -> tuple[str, str] | None:
    """(forge, API host) of origin's host, None when unknown. `names`: the host as written in the URL,
    then the one its SSH alias stands for, if any. ValueError on a broken forge.json."""
    for name in names:
        configured = forge_config.forge_type(name)
        if configured:
            return configured, name
    tries = [(name, False) for name in names] + [(name, True) for name in reversed(names)]
    return next(((forge, host) for name, loose in tries for forge, f in FORGES.items() if (host := f.api_host(name, loose))), None)


def _host_from_url(url: str) -> str:
    host = re.sub(r"^(ssh://)?git@", "", url)
    host = re.sub(r"^https?://([^/]*@)?", "", host)
    host = re.sub(r"[:/].*$", "", host)
    return host


def _resolve_ssh_alias(host: str) -> str:
    """Resolve a custom SSH host alias to its real HostName via `ssh -G`. Returns ''
    on any failure or on no `hostname` line -- the caller treats that the same as an
    alias that did not resolve."""
    try:
        result = subprocess.run(["ssh", "-G", host], capture_output=True, text=True, check=False)
    except OSError:
        return ""
    for line in result.stdout.splitlines():
        if line.startswith("hostname "):
            return line.split(None, 1)[1].strip()
    return ""


def detect(repo: str | None) -> tuple[str, str, str] | None:
    """Returns (forge, slug, api_host) on success, None on failure (a message is
    already printed to stderr in that case)."""
    override = os.environ.get("DETECT_REMOTE_URL", "")
    if override:
        url = override
    elif not repo:
        print("detect_remote: missing repo path argument (pass the absolute "
              "worktree/repo path as the first argument)", file=sys.stderr)
        return None
    else:
        result = subprocess.run(["git", "-C", repo, "remote", "get-url", "origin"],
                                capture_output=True, text=True, check=False)
        url = result.stdout.strip()

    url = canonical_url(url) or url  # one form for the many Azure Repos addresses
    host = _host_from_url(url)
    names = [host]
    if url.startswith(("git@", "ssh://git@")):
        resolved = _resolve_ssh_alias(host)
        if resolved and resolved != host:
            names.append(resolved)
    try:
        found = _classify(names)
    except ValueError as e:
        print(f"detect_remote: {e}", file=sys.stderr)
        return None
    if found is None:
        # Never the URL: an https origin can carry a password.
        if not url.startswith(_SUPPORTED_URLS):
            print("detect_remote: unknown forge: origin is missing or not one of https://<host>/, git@<host>:, "
                  "ssh://git@<host>/", file=sys.stderr)
            return None
        other = f" (or {names[0]!r}, if that is its web address)" if len(names) > 1 else ""
        print(f"detect_remote: unknown forge for origin's host {names[-1]!r}{other}. A GitLab or GitHub server? Configure it: "
              f'python3 "{_LIB_DIR}/forge_config.py" set {shlex.quote(names[-1])} type <{"|".join(forge_config.FORGE_TYPES)}>',
              file=sys.stderr)
        return None
    forge, api_host = found
    slug = FORGES[forge].slug_from_url(url)
    if slug is None:
        print(f"detect_remote: the path of origin on {names[-1]!r} names no {forge} repo", file=sys.stderr)
        return None
    return forge, slug, api_host


def main(argv: list[str]) -> int:
    repo = argv[0] if argv else None
    result = detect(repo)
    if result is None:
        return 1
    forge, slug, api_host = result
    print("FORGE={}  SLUG={}  API_HOST={}".format(forge, slug, api_host))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
