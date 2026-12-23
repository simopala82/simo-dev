#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Read/write the global simo-dev tracker adapter config.

Maps a ticket-key prefix (e.g. "PROJ") to the skills/commands that fetch,
transition and create tickets for it. One file, global per user, not
per-repo — prefixes are stable across every repo a developer touches.

Path: ~/.claude/simo-dev/tracker.json (override for tests only via
SIMO_DEV_TRACKER_CONFIG or the --config flag). Whether that path is
versioned by the user's own dotfiles is outside this script's concern.

Usage:
    tracker_config.py get <PREFIX> <FIELD> [--config PATH]
    tracker_config.py set <PREFIX> <FIELD> <VALUE> [--config PATH]
    tracker_config.py run [--config PATH] [--cwd DIR] <PREFIX> <FIELD> [ARGS...]
    tracker_config.py ticket-line <KEY> [--config PATH]

FIELD is one of: type, fetch_skill, transition_cmd, create_skill,
supports_subtasks, post_merge_state, scope_fetch_cmd, comment_cmd,
link_cmd, assign_cmd, requirements_review_cmd, pr_body_ticket_line, browse_url,
url, states, blocked_field, blocked_reason_fields.

type names a tracker this plugin has scripts for (TRACKER_TYPES: jira,
github-issues, azure-boards) and supplies the other fields' defaults, so one line is enough:

    tracker_config.py set <PREFIX> type github-issues

A field present in the entry wins over the type's default, an empty string or
`false` included (that switches the default off). No type -> no defaults.

url, states, blocked_field and blocked_reason_fields are settings, not
commands. The jira scripts read all four (lib/trackers/jira/jira_auth.py
settings()), the azure-boards ones only url:
  url                    the Jira site, e.g. https://example.atlassian.net.
                         Unset -> the scripts use the `jira` CLI's own server,
                         but the default browse_url then stays empty.
                         azure-boards: the project, required, e.g.
                         https://dev.azure.com/<organization>/<project>.
  states                 JSON array of the workflow's states in forward order,
                         each an array of synonyms, "In Progress" and "Done"
                         included; replaces the built-in order. When every sub-task
                         reaches "Done", the parent is left for the user to close.
  blocked_field          id of a field that is set only while a ticket is
                         blocked and forbids moving it. Unset -> no ticket
                         counts as Blocked.
  blocked_reason_fields  JSON array of the field ids holding the reason.

browse_url is a template, not a command: the web page of one ticket, with
`{key}` (the full key), `{number}` (the digits after its last dash) and
`{repo_url}` (the repo's `origin` as an https web URL, for a tracker backed by
the repo's own issues: "{repo_url}/issues/{number}"). This file only stores
it; the readers are lib/flow_dashboard.py (read-only; a {repo_url} template
gives no link there) and a status-line mod outside this plugin. Unconfigured
-> the ticket gets no link.

pr_body_ticket_line is a template, not a command: `ticket-line <KEY>`
substitutes `{key}` (the full ticket key) and `{number}` (the digits after
its last dash) and prints the result wrapped in a blank line, ready to append
to an MR/PR body. Typical value for a tracker backed by the same repo's
GitHub/GitLab issues: "Closes #{number}", so the forge closes the issue on
merge. The azure-boards default, "#{number}", is for a repo on Azure Repos: on
GitHub it would name an issue, set "AB#{number}" there. Unconfigured, an empty KEY, or a KEY not ending in -<digits> -> prints
nothing. lib/mr_create.py body (task-intake phase 8) is the only caller of ticket-line.

scope_fetch_cmd is invoked as `<CMD> <key> <comments>` and must print plain
text ticket-view output to stdout; its consumers are task-intake phase 2 (through
`run`) and jira_scope.py. A
value of "-" means "explicitly declined" (`run` and jira_scope.py treat it
exactly like unconfigured: no fetch, no error).

comment_cmd is invoked as `<CMD> <key> <body-file>` and must post the
UTF-8 text in <body-file> as one ticket comment, exiting 0 on success.
lib/post_tracker_comment.py is the sole consumer — every gate-output
comment task-intake posts (Direction, Plan, What to test) routes
through it. Body always on a file, never a positional
arg or heredoc: a positional/heredoc body hung the `jira` CLI 15+
minutes with no output (observed 2026-08-25). A script of your own is named by
a stable path or a `{plugin_root}/...` one (see below; same rule for every
command field — see _reject_if_pinned_plugin_cache_path), never a
.claude/plugins/cache/**/<version>/ path; `set` already rejects that pattern.

link_cmd is invoked as `<CMD> <blocked-key> <blocker-key>` and must create a
"<blocked-key> is blocked by <blocker-key>" link between the two issues,
exiting 0 on success (already linked counts as success — idempotent, not an
error). task-intake's lib/split.md is the sole consumer — recording a
dependency between sub-tasks split from the same umbrella (or between a
sub-task and an already-known external blocker), best-effort like
transition_cmd.

assign_cmd is invoked as `<CMD> <key>` (a single ticket key, no other args) and
must assign the ticket to whatever user the configured command itself resolves
as "current", exiting 0 on success (already assigned to that user counts as
success — idempotent, not an error). task-intake phase 3 (and its
lib/resume.md) is the sole consumer, best-effort like transition_cmd.

requirements_review_cmd is invoked as `<CMD> <key> <body-file> [--replace]`; the
configured command must write the UTF-8 requirements/AC draft from <body-file>
into the ticket (mechanism left to that command) and exit 0 on success. When
the ticket already carries a block written by a previous run, the command must
leave it untouched and exit 4, unless --replace is given.
lib/post_requirements_review.py is the sole consumer, reached from
task-intake phase 3 (also for a sub-task lib/split.md picks). The jira type's
script appends a block to the ticket description, never touching the author's text.

A `*_cmd` value may write `{plugin_root}` for the root of the plugin copy that
runs it (this file's parent's parent), resolved at run time by command_argv —
in `run` and in jira_scope.py — never stored resolved. It is the form for an
install with no source tree (a marketplace install), where the scripts exist
only in the versioned cache that `set` refuses to pin:

    tracker_config.py set <PREFIX> transition_cmd "python3 {plugin_root}/lib/trackers/<tracker>/<script>.py"

`get` prints the value (empty string if the prefix/field is not
configured) and always exits 0 on a well-formed config — an absent entry
is a normal outcome, not an error, mirroring derive_ticket_key.py's
no-key convention. `set` creates the config file and its parent
directory if missing, and merges into any existing entry for the prefix
without disturbing its other fields. `run` splits the configured value
with shlex and executes it with ARGS appended, propagating its exit
code — an empty/unconfigured value is a silent no-op (exit 0). Unlike
scope_fetch_cmd's shell-side invocation, `run` does the splitting in
Python so callers never depend on which shell renders the calling
skill body (a bash `$CMD` expansion is not word-split under zsh).
`run`'s ARGS positional is greedy (argparse REMAINDER): `--config`
and `--cwd` MUST come before <PREFIX>, not after — placed later they
are swallowed into ARGS and forwarded to the invoked command instead
of being parsed. The command sees the config file in use as
SIMO_DEV_TRACKER_CONFIG, so a script that reads its settings from it follows --config.

`run --cwd DIR` runs the command with DIR as its working directory;
without it the command inherits the caller's. A binding that resolves
the repo from its cwd (a tracker backed by the repo's own GitHub
issues: `gh repo view`) writes to whatever repo that cwd belongs to,
so task-intake's comment, assign and transition calls and
mr_create.py's CodeReview transition pass their checkout. A DIR that
is empty or not a directory -> rc 1 before running anything (an
unconfigured field stays a no-op, rc 0, without checking DIR).

Exit codes:
    0   success (get: value printed, possibly empty; set: written;
        run: command exited 0, or was a no-op; ticket-line: line printed,
        possibly empty)
    1   usage error, the existing config file is not valid JSON, or
        (run only) the configured command string is malformed, its
        executable was not found, or --cwd names no directory
    2   set: invalid value for a typed field (supports_subtasks wants
        "true"/"false", type a TRACKER_TYPES name, states and
        blocked_reason_fields the JSON described above), or a value that pins a versioned plugin cache
        path (see _reject_if_pinned_plugin_cache_path)
    *   run: any other exit code is the invoked command's own
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT_TOKEN = "{plugin_root}"

_PINNED_PLUGIN_CACHE_RE = re.compile(
    r"\.claude/plugins/cache/[^/\s]+/[^/\s]+/\d+\.\d+\.\d+/"
)

FIELDS = (
    "type",
    "fetch_skill",
    "transition_cmd",
    "create_skill",
    "supports_subtasks",
    "post_merge_state",
    "scope_fetch_cmd",
    "comment_cmd",
    "link_cmd",
    "assign_cmd",
    "requirements_review_cmd",
    "pr_body_ticket_line",
    "browse_url",
    "url",
    "states",
    "blocked_field",
    "blocked_reason_fields",
)

_JIRA = "python3 {plugin_root}/lib/trackers/jira/"
_GITHUB = "python3 {plugin_root}/lib/trackers/github/"
_AZURE = "python3 {plugin_root}/lib/trackers/azure/"
TRACKER_TYPES: dict[str, dict] = {
    "jira": {
        "scope_fetch_cmd": _JIRA + "jira_scope_fetch.py",
        "assign_cmd": _JIRA + "jira_assign.py",
        "transition_cmd": _JIRA + "jira_forward_transition.py",
        "comment_cmd": _JIRA + "jira_comment.py",
        "requirements_review_cmd": _JIRA + "jira_requirements_review.py",
        "link_cmd": _JIRA + "jira_link.py",
        "browse_url": "{url}/browse/{key}",
    },
    "github-issues": {
        "scope_fetch_cmd": _GITHUB + "github_issue_fetch.py",
        "transition_cmd": _GITHUB + "github_issue_transition.py",
        "comment_cmd": _GITHUB + "github_issue_comment.py",
        "create_skill": "simo-dev:github-issues",
        "supports_subtasks": True,
        "post_merge_state": "Closed",
        "pr_body_ticket_line": "Closes #{number}",
        "browse_url": "{repo_url}/issues/{number}",
    },
    "azure-boards": {
        "scope_fetch_cmd": _AZURE + "azure_boards_fetch.py",
        "assign_cmd": _AZURE + "azure_boards_assign.py",
        "transition_cmd": _AZURE + "azure_boards_transition.py",
        "comment_cmd": _AZURE + "azure_boards_comment.py",
        "create_skill": "simo-dev:azure-boards",
        "supports_subtasks": True,
        "post_merge_state": "Resolved",
        "pr_body_ticket_line": "#{number}",
        "browse_url": "{url}/_workitems/edit/{number}",
    },
}


def config_path() -> Path:
    override = os.environ.get("SIMO_DEV_TRACKER_CONFIG")
    if override:
        return Path(override)
    return Path.home() / ".claude" / "simo-dev" / "tracker.json"


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as e:
        print(f"tracker_config: {path} is not valid JSON: {e}", file=sys.stderr)
        sys.exit(1)


def get_entry(prefix: str, path: Path) -> dict:
    """The prefix's entry as written in the config file, {} when it has none. No type defaults."""
    return _load(path).get(prefix.upper(), {})


def _type_default(entry: dict, field: str) -> object:
    tracker_type = entry.get("type")
    if not tracker_type:
        return ""
    if tracker_type not in TRACKER_TYPES:
        print(f"tracker_config: unknown type {tracker_type!r}, must be one of {sorted(TRACKER_TYPES)} — "
              "no default applies", file=sys.stderr)
        return ""
    value = TRACKER_TYPES[tracker_type].get(field, "")
    if isinstance(value, str) and "{url}" in value:
        site = entry.get("url", "").rstrip("/")
        return value.replace("{url}", site) if site else ""
    return value


def get_field(prefix: str, field: str, path: Path) -> str:
    entry = get_entry(prefix, path)
    value = entry[field] if field in entry else _type_default(entry, field)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return json.dumps(value)
    return str(value) if value else ""


def _reject_if_pinned_plugin_cache_path(field: str, value: str) -> None:
    match = _PINNED_PLUGIN_CACHE_RE.search(value)
    if not match:
        return
    print(
        f"tracker_config: refusing to store {field}={value!r} because it contains {match.group(0)!r} — "
        "this pins a versioned plugin cache path. The next plugin release's orphan cleanup deletes that "
        "directory, turning this field into a silent no-op. Write {plugin_root}/... instead (resolved to "
        "the running plugin's folder each time the command runs), or the plugin's source working tree path "
        "(e.g. $HOME/.claude/local-marketplace/<plugin>/...); both stay valid across every release.",
        file=sys.stderr,
    )
    sys.exit(2)


def _refuse(message: str) -> None:
    print(f"tracker_config: {message}", file=sys.stderr)
    sys.exit(2)


def _parse_json_list(field: str, value: str) -> list:
    """The JSON of a list-valued field: `states` is a list of non-empty name lists that includes
    "In Progress" (the flow's first move targets it) and "Done" (where a parent is left to the user),
    the other a list of names."""
    def names(x: object) -> bool:
        return isinstance(x, list) and bool(x) and all(isinstance(i, str) and i for i in x)

    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        parsed = None
    if field == "states":
        if not (isinstance(parsed, list) and parsed and all(names(group) for group in parsed)):
            _refuse(f'states wants a JSON array of arrays of names, e.g. [["To Do"], ["In Progress"], ["Done"]], got {value!r}')
        known = {re.sub(r"[\s/_-]", "", name).lower() for group in parsed for name in group}
        if not {"inprogress", "done"} <= known:
            _refuse('states must include "In Progress" (the flow moves a ticket there when work starts) and "Done" '
                    '(a sub-task there counts as finished): add each as a synonym of the state it stands for')
    elif not names(parsed):
        _refuse(f'{field} wants a JSON array of field ids, e.g. ["customfield_10001"], got {value!r}')
    return parsed


def set_field(prefix: str, field: str, value: str, path: Path) -> None:
    data = _load(path)
    entry = data.setdefault(prefix.upper(), {})
    if field == "supports_subtasks":
        low = value.strip().lower()
        if low not in ("true", "false"):
            _refuse(f"supports_subtasks wants 'true'/'false', got {value!r}")
        entry[field] = low == "true"
    elif value and field in ("states", "blocked_reason_fields"):
        entry[field] = _parse_json_list(field, value)
    elif value and field == "type" and value not in TRACKER_TYPES:
        _refuse(f"unknown type {value!r}, must be one of {sorted(TRACKER_TYPES)}")
    else:
        _reject_if_pinned_plugin_cache_path(field, value)
        entry[field] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def command_argv(cmd: str) -> list[str]:
    """shlex-split a configured command, then replace {plugin_root} in each word with
    the root of the plugin copy running this file. Raises ValueError like shlex.split."""
    return [word.replace(PLUGIN_ROOT_TOKEN, str(PLUGIN_ROOT)) for word in shlex.split(cmd)]


def run_field(prefix: str, field: str, args: list[str], path: Path, cwd: str | None = None) -> int:
    cmd = get_field(prefix, field, path)
    if not cmd or cmd == "-":
        return 0
    try:
        argv = command_argv(cmd)
    except ValueError as e:
        print(f"tracker_config: {field} value {cmd!r} is not a valid shell command: {e}", file=sys.stderr)
        return 1
    if not argv:
        print(f"tracker_config: {field} value {cmd!r} is not a valid shell command: no command word", file=sys.stderr)
        return 1
    argv += args
    if cwd is not None and (not cwd or not Path(cwd).is_dir()):
        print(f"tracker_config: {field}: --cwd {cwd!r} is not a directory", file=sys.stderr)
        return 1
    try:
        proc = subprocess.run(argv, cwd=cwd, env={**os.environ, "SIMO_DEV_TRACKER_CONFIG": str(path.resolve())})
    except FileNotFoundError as e:
        print(f"tracker_config: {field} command {argv[0]!r} not found: {e}", file=sys.stderr)
        return 1
    return proc.returncode


def ticket_line(key: str, path: Path) -> str:
    if not key:
        return ""
    prefix, _, number = key.rpartition("-")
    if not prefix or not number.isdigit():
        return ""
    template = get_field(prefix, "pr_body_ticket_line", path)
    if not template:
        return ""
    return "\n" + template.replace("{key}", key).replace("{number}", number) + "\n"


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Read/write the simo-dev tracker config.")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("get")
    g.add_argument("prefix")
    g.add_argument("field", choices=FIELDS)
    g.add_argument("--config", help="override the config path (tests only)")

    s = sub.add_parser("set")
    s.add_argument("prefix")
    s.add_argument("field", choices=FIELDS)
    s.add_argument("value")
    s.add_argument("--config", help="override the config path (tests only)")

    r = sub.add_parser("run")
    r.add_argument("prefix")
    r.add_argument("field", choices=FIELDS)
    r.add_argument("--config", help="override the config path (tests only)")
    r.add_argument("--cwd", help="working directory of the invoked command (default: inherited)")
    r.add_argument("args", nargs=argparse.REMAINDER)

    t = sub.add_parser("ticket-line")
    t.add_argument("key")
    t.add_argument("--config", help="override the config path (tests only)")

    args = p.parse_args(argv)
    path = Path(args.config) if args.config else config_path()

    if args.cmd == "get":
        sys.stdout.write(get_field(args.prefix, args.field, path))
        return 0

    if args.cmd == "ticket-line":
        sys.stdout.write(ticket_line(args.key, path))
        return 0

    if args.cmd == "run":
        return run_field(args.prefix, args.field, args.args, path, cwd=args.cwd)

    set_field(args.prefix, args.field, args.value, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
