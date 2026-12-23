"""Azure Repos on Azure DevOps Services, through lib/azure_devops.py: the official CLI completes a PR at
whatever its head is by then (`update_pull_request` in its pull_request.py), so nothing pins the merge.
The interface: lib/forges/__init__.py. A slug is `organization/project/repo`, decoded."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import quote, unquote

from .base import ask_json

NAME, CLI = "azure-devops", "azure_devops.py"
NOUN, MARK, NUMBER_KEY = "PR", "!", "pr"
OPEN_STATE = "active"
STATE_FROM_GUARD = False
SELF_HOSTED = False
CREATE_HINT = "open a pull request on the Azure DevOps website"
NOT_FOUND_MARKERS = ("no azure repos pull request found",)

HOST = "dev.azure.com"
_SSH_HOSTS = ("ssh.dev.azure.com", "vs-ssh.visualstudio.com")
_OLD_HOST_RE = re.compile(r"([a-z0-9][a-z0-9-]*)\.visualstudio\.com")
_HTTPS_RE = re.compile(r"https://(?:[^/]*@)?([^/@:]+)(?::443)?/([^?#]*)", re.IGNORECASE)
_SSH_RE = re.compile(r"(?:ssh://)?[^/@:]+@([^/@:]+)(?::22/|[:/])v3/([^/]+)/([^/]+)/([^/]+?)/?")
_PR_RE = re.compile(r"(https://.+)/pullrequest/(\d+)(?:[/?#].*)?")
_STATES = {"active": "open", "completed": "merged", "abandoned": "closed"}
_PR = (sys.executable, str(Path(__file__).resolve().parents[1] / CLI), "pr")


def _old_org(host: str) -> str:
    m = _OLD_HOST_RE.fullmatch(host.lower())
    return m[1] if m and host.lower() not in _SSH_HOSTS else ""


def api_host(name: str, loose: bool = False) -> str:
    known = name.lower() in (HOST, *_SSH_HOSTS) or _old_org(name)
    return HOST if known and not loose else ""


def slug_from_url(url: str) -> str | None:
    if m := _SSH_RE.fullmatch(url):  # any host: it can be an SSH alias
        parts = m.groups()[1:]
    elif m := _HTTPS_RE.fullmatch(url):
        path = m[2].strip("/").split("/")
        if org := _old_org(m[1]):
            path = [org, *(path[1:] if path[0].lower() == "defaultcollection" else path)]
        elif m[1].lower() != HOST:
            return None
        if len(path) == 3 and path[1] == "_git":  # a repo named like its project leaves the project out
            path.insert(1, path[2])
        if len(path) != 4 or path[2] != "_git":
            return None
        parts = (path[0], path[1], path[3])
    else:
        return None
    parts = [unquote(part) for part in parts]
    return "/".join(parts) if all(part and "/" not in part for part in parts) else None


def web_url(slug: str) -> str:
    org, project, repo = map(quote, slug.split("/"))
    return f"https://{HOST}/{org}/{project}/_git/{repo}"


def canonical_url(url: str) -> str | None:
    """The one https address of the repo an Azure `origin` names, None for another host."""
    m = _SSH_RE.fullmatch(url) or _HTTPS_RE.fullmatch(url)
    slug = slug_from_url(url) if m and api_host(m[1]) else None
    return web_url(slug) if slug else None


def view_argv(ref: str) -> list[str]:
    return [*_PR, "view", ref]


def view_fields(data: dict) -> dict:
    return {key: data.get(key) for key in ("source", "draft", "url", "base", "number", "state")}


def state_argv(ref: str, slug: str | None) -> list[str]:
    return [*view_argv(ref), *(["--repo", slug] if slug else [])]


def create_argv(call, title: str, body_file: Path, source: str, target: str, draft: bool) -> list[str]:
    return [*_PR, "create", "--title", title, "--body-file", str(body_file), "--source", source, "--target", target,
            *(["--draft"] if draft else [])]


def draft_argv(branch: str) -> list[str]:
    return [*_PR, "draft", branch]


def open_list_argv(branch: str) -> list[str]:
    return [*_PR, "list", branch]


def open_list(data: list) -> list[tuple]:
    return [(pr.get("number"), pr.get("url")) for pr in data if isinstance(pr, dict)]


def url_argv(url: str) -> list[str] | None:
    m = _PR_RE.fullmatch(url)
    slug = slug_from_url(m[1]) if m else None
    return state_argv(m[2], slug) if slug else None


def url_state(data: dict) -> tuple:
    return _STATES.get(data.get("state"), ""), data.get("merged_at"), data.get("source")


def pipeline_argv(repo: str, branch: str, number: str) -> list[str]:
    return ["pipeline_poll_azure.py", number, repo]


def comments_argv(slug: str, number: str, host: str) -> list[str]:
    return ["fetch_azure_threads.py", slug, number]


def merge_info(call, slug: str, number: str, host: str) -> dict:
    pr = ask_json(call, *_PR, "merge-info", number, "--repo", slug)
    state, sha = _STATES.get(pr.get("state"), str(pr.get("state"))), str(pr.get("head") or "")
    run, notes = [], list(pr.get("notes") or [])
    if state == "open" and sha:
        run = [*_PR, "merge", number, "--repo", slug, "--match-head-commit", sha, "--strategy", str(pr.get("strategy"))]
        notes.append("a branch policy can refuse this --strategy: rerun with noFastForward, squash, rebase or rebaseMerge")
    return {"source": pr.get("source"), "url": pr.get("url"), "state": state, "sha": sha,
            "pipeline": pr.get("pipeline") or "", "merge_sha": pr.get("merge_sha") or "", "run": run, "notes": notes}
