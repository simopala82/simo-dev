#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Read/write the global simo-dev forge config: which forge a git host runs.

lib/detect_remote.py knows github.com and hosts named gitlab.* by itself. Any
other host (a self-hosted GitLab, a GitHub Enterprise Server) needs an entry
here. An entry wins over the built-in rules.

Path: ~/.claude/simo-dev/forge.json (override for tests only via
SIMO_DEV_FORGE_CONFIG). One file, global per user:

    {"git.example.com": {"type": "gitlab"}}

Usage:
    forge_config.py get <HOST> <FIELD>
    forge_config.py set <HOST> <FIELD> <VALUE>

HOST is the bare hostname of the forge's web address: no scheme, port, user or
path, and not an SSH alias (`ssh -G` resolves it).
FIELD is one of: type (a FORGE_TYPES name). The forge's CLI must be logged in to
the host: `glab auth login --hostname <HOST>` or `gh auth login --hostname <HOST>`.

`get` prints the value, or nothing when unset, exit 0 either way.

Exit codes:
    0   success
    1   the config file is not valid JSON, or not of the shape above
    2   argparse usage error, or set: HOST is not a bare hostname, or an unknown type
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forges import FORGES  # noqa: E402

FIELDS = ("type",)
FORGE_TYPES = tuple(sorted(name for name, f in FORGES.items() if f.SELF_HOSTED))
_HOSTNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


def config_path() -> Path:
    override = os.environ.get("SIMO_DEV_FORGE_CONFIG")
    if override:
        return Path(override)
    return Path.home() / ".claude" / "simo-dev" / "forge.json"


def _load() -> dict:
    """The whole file, {} when there is none. ValueError when it is broken: read as "not configured",
    a typo would come out as an unknown forge."""
    path = config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(f"{path} is not valid JSON: {e}") from None
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise ValueError(f"{path} must be a JSON object of objects")
    for host, entry in data.items():
        if entry.get("type") not in FORGE_TYPES:
            raise ValueError(f"{path}: type of {host!r} must be one of: {', '.join(FORGE_TYPES)}")
    return {host.lower(): entry for host, entry in data.items()}


def forge_type(host: str) -> str:
    """The configured forge of `host`, "" when it has no entry. ValueError on a broken file."""
    return _load().get(host.lower(), {}).get("type", "")


def set_type(host: str, value: str) -> None:
    data = _load()
    data.setdefault(host.lower(), {})["type"] = value
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Read/write the simo-dev forge config.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("get", "set"):
        c = sub.add_parser(name)
        c.add_argument("host")
        c.add_argument("field", choices=FIELDS)
        if name == "set":
            c.add_argument("value")
    args = p.parse_args(argv)
    try:
        if args.cmd == "get":
            sys.stdout.write(forge_type(args.host))
            return 0
        if not _HOSTNAME_RE.fullmatch(args.host):
            print(f"forge_config: {args.host!r} is not a bare hostname (e.g. git.example.com)", file=sys.stderr)
            return 2
        if args.value not in FORGE_TYPES:
            print(f"forge_config: unknown type {args.value!r}, must be one of: {', '.join(FORGE_TYPES)}", file=sys.stderr)
            return 2
        set_type(args.host, args.value)
    except ValueError as e:
        print(f"forge_config: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
