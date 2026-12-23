"""GitHub and GitHub Enterprise, through `gh`. The interface: lib/forges/__init__.py."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .base import ForgeError, ask_json, slug_from_url  # noqa: F401

NAME, CLI = "github", "gh"
NOUN, MARK, NUMBER_KEY = "PR", "#", "pr"
OPEN_STATE = "OPEN"
STATE_FROM_GUARD = False
SELF_HOSTED = True
CREATE_HINT = "gh pr create"
NOT_FOUND_MARKERS = ("no pull requests found",)

_HOSTS = ("github.com", "ssh.github.com")
_URL_RE = re.compile(r"^https://[^/]+/[^/]+/[^/]+/pull/\d+(?:[/?#].*)?$")
_STATES = {"OPEN": "open", "MERGED": "merged", "CLOSED": "closed"}
_MERGE_METHODS = (("squashMergeAllowed", "--squash"), ("mergeCommitAllowed", "--merge"), ("rebaseMergeAllowed", "--rebase"))


def api_host(name: str, loose: bool = False) -> str:
    if loose:  # a name that only contains github.com, e.g. github.company.com
        return name if "github.com" in name else ""
    return "github.com" if name.lower() in _HOSTS else ""


def view_argv(ref: str) -> list[str]:
    return ["gh", "pr", "view", ref, "--json", "number,state,isDraft,baseRefName,headRefName,url"]


def view_fields(data: dict) -> dict:
    return {"source": data.get("headRefName"), "draft": data.get("isDraft"), "url": data.get("url"),
            "base": data.get("baseRefName"), "number": data.get("number"), "state": data.get("state")}


def state_argv(ref: str, slug: str | None) -> list[str]:
    return ["gh", "pr", "view", ref, "--json", "state", *(["--repo", slug] if slug else [])]


def create_argv(call, title: str, body_file: Path, source: str, target: str, draft: bool) -> list[str]:
    return ["gh", "pr", "create", "--title", title, "--body-file", str(body_file), "--base", target,
            "--head", source, "--assignee", "@me", *(["--draft"] if draft else [])]


def draft_argv(branch: str) -> list[str]:
    return ["gh", "pr", "ready", branch, "--undo"]


def open_list_argv(branch: str) -> list[str]:
    return ["gh", "pr", "list", "--head", branch, "--state", "open", "--json", "number,url,isCrossRepository"]


def open_list(data: list) -> list[tuple]:
    # A fork can have a branch of the same name: its PR is not this branch's.
    return [(pr.get("number"), pr.get("url")) for pr in data
            if isinstance(pr, dict) and pr.get("isCrossRepository") is not True]


def url_argv(url: str) -> list[str] | None:
    return ["gh", "pr", "view", url, "--json", "state,mergedAt,headRefName"] if _URL_RE.match(url) else None


def url_state(data: dict) -> tuple:
    return _STATES.get(data.get("state"), ""), data.get("mergedAt"), data.get("headRefName")


def pipeline_argv(repo: str, branch: str, number: str) -> list[str]:
    return ["pipeline_poll_github.py", number, repo]


def comments_argv(slug: str, number: str, host: str) -> list[str]:
    return ["fetch_pr_threads.py", slug, number, host]


def merge_info(call, slug: str, number: str, host: str) -> dict:
    where = f"{host}/{slug}"
    pr = ask_json(call, "gh", "pr", "view", number, "-R", where, "--json",
                  "state,headRefOid,headRefName,url,statusCheckRollup,mergeCommit")
    state, sha = _STATES.get(pr.get("state"), str(pr.get("state"))), str(pr.get("headRefOid") or "")
    pipeline, run, notes = "", [], []
    if state == "open" and sha:
        pipeline = _checks(call, where, number) if pr.get("statusCheckRollup") else "none"
        allowed = ask_json(call, "gh", "repo", "view", where, "--json", ",".join(key for key, _ in _MERGE_METHODS))
        method = next((flag for key, flag in _MERGE_METHODS if allowed.get(key) is True), "")
        if not method:
            raise ForgeError(f"{where} allows no merge method this account can see")
        # -R: with it gh deletes the remote branch and leaves the local checkout alone.
        run = ["gh", "pr", "merge", number, "-R", where, "--match-head-commit", sha, "--delete-branch", method]
        notes = ["a merge queue refuses --delete-branch: rerun without it"]
    return {"source": pr.get("headRefName"), "url": pr.get("url"), "state": state, "sha": sha, "pipeline": pipeline,
            "merge_sha": (pr.get("mergeCommit") or {}).get("oid") or "", "run": run, "notes": notes}


def _checks(call, where: str, number: str) -> str:
    """pending | failed | success, from the source pipeline_poll_github.py reads. statusCheckRollup also lists the
    runs that a newer run of the same check replaced, so a green PR can look failed there."""
    res = call("gh", "pr", "checks", number, "-R", where, "--json", "bucket")
    try:
        checks = json.loads(res.stdout) if res is not None else None  # the rc is not used: it can report the checks' result
    except ValueError:
        checks = None
    if not isinstance(checks, list) or not checks:
        cause = " ".join((res.stderr or "").split()) if res is not None else ""
        raise ForgeError(f"gh pr checks gave no answer: {cause or 'no JSON list'}")
    buckets = {check.get("bucket") for check in checks}
    if buckets - {"pass", "skipping", "pending"}:
        return "failed"
    return "pending" if "pending" in buckets else "success"
