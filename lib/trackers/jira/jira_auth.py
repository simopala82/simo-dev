#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Which Jira the scripts in this folder talk to, and who they authenticate as.

Settings: the ticket prefix's entry in tracker.json (lib/tracker_config.py documents the
fields: url, states, blocked_field, blocked_reason_fields). FALLBACK holds values for fields
an entry lacks; it is empty here, for a caller that wraps these scripts with its own defaults.

Site: `url`, else the `server:` of the `jira` CLI's config ($JIRA_CONFIG_FILE, else
.jira/.config.yml under $XDG_CONFIG_HOME or ~/.config). Neither -> jira_host() exits 2.

User: $JIRA_USER, else the login the `jira` CLI prints for `jira me`. Neither
gives one -> basic_credentials() exits 2, the same code as a missing token. There is no built-in
default user: a wrong email only fails later, as a 401 from Jira. The user is resolved once per
process: every REST call of one run (e.g. the hops of a transition chain) gets the answer of the
first, and `jira me` runs at most once.

Token: $JIRA_API_TOKEN, else the macOS keychain entry `jira-api-token` (lib/keychain.py).
Neither -> token() exits 2.
"""
from __future__ import annotations

import base64
import functools
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import keychain  # noqa: E402
import tracker_config  # noqa: E402

JIRA_ME_TIMEOUT_S = 15
KEYCHAIN_SERVICE = "jira-api-token"

# Ticket prefix ("" = every prefix) -> settings used where the prefix's entry has none.
FALLBACK: dict[str, dict] = {}

_SERVER_RE = re.compile(r"""^server:\s*["']?([^\s"'#]+)""", re.MULTILINE)


def _prefix(issue_key: str) -> str:
    return issue_key.split("-", 1)[0].upper()


def settings(issue_key: str) -> dict:
    prefix = _prefix(issue_key)
    entry = tracker_config.get_entry(prefix, tracker_config.config_path())
    return {**FALLBACK.get("", {}), **FALLBACK.get(prefix, {}), **entry}


def _jira_cli_server() -> str:
    config = os.environ.get("JIRA_CONFIG_FILE")
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = Path(config) if config else base / ".jira" / ".config.yml"
    try:
        match = _SERVER_RE.search(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return match.group(1) if match else ""


def jira_host(issue_key: str) -> str:
    """The Jira site of issue_key's prefix, without a trailing slash."""
    host = settings(issue_key).get("url") or _jira_cli_server()
    if not host:
        prefix = _prefix(issue_key)
        print(f"jira: no Jira site for {prefix} — run `tracker_config.py set {prefix} url https://<site>`, "
              "or `jira init` so the `jira` CLI knows its server", file=sys.stderr)
        sys.exit(2)
    return host.rstrip("/")


@functools.cache
def jira_user() -> str:
    user = os.environ.get("JIRA_USER", "").strip()
    if user:
        return user
    try:
        proc = subprocess.run(["jira", "me"], capture_output=True, text=True, timeout=JIRA_ME_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def token() -> str:
    value, error = keychain.get_token(KEYCHAIN_SERVICE, "JIRA_API_TOKEN")
    if not value:
        print(f"jira: no API token — {error}", file=sys.stderr)
        sys.exit(2)
    return value


def basic_credentials(api_token: str) -> str:
    """base64 of `<user>:<token>` for an `Authorization: Basic` header."""
    user = jira_user()
    if not user:
        print("jira: no Jira user — set JIRA_USER to your Jira email, or log in the `jira` CLI "
              "so `jira me` prints it", file=sys.stderr)
        sys.exit(2)
    return base64.b64encode(f"{user}:{api_token}".encode()).decode()


def auth_headers(api_token: str) -> dict:
    return {"Authorization": f"Basic {basic_credentials(api_token)}", "Accept": "application/json"}
