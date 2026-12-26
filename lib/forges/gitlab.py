"""GitLab, through `glab`. The interface: lib/forges/__init__.py."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

from .base import ForgeError, ask_json, slug_from_url  # noqa: F401

NAME, CLI = "gitlab", "glab"
NOUN, MARK, NUMBER_KEY = "MR", "!", "iid"
OPEN_STATE = "opened"
STATE_FROM_GUARD = True
SELF_HOSTED = True
CREATE_HINT = "glab mr create"
NOT_FOUND_MARKERS = ("no open merge request available for",)

_HOST_RE = re.compile(r"^gitlab\.")
_URL_RE = re.compile(r"^https://([^/]+)/(.+?)/-/merge_requests/(\d+)(?:[/?#].*)?$")
_STATES = {"opened": "open", "merged": "merged", "closed": "closed"}


def api_host(name: str, loose: bool = False) -> str:
    return name if not loose and _HOST_RE.match(name) else ""


def view_argv(ref: str) -> list[str]:
    return ["glab", "mr", "view", ref, "-F", "json"]


def view_fields(data: dict) -> dict:
    return {"source": data.get("source_branch"), "draft": data.get("draft") or data.get("work_in_progress"),
            "url": data.get("web_url"), "base": data.get("target_branch"), "number": data.get("iid"),
            "state": data.get("state")}


def state_argv(ref: str, slug: str | None) -> list[str]:
    # No -R, so the slug is not used: a bare `owner/repo` pins the path but not the host, so glab
    # resolves it against `glab config get host` and 404s on a self-hosted origin (measured 2026-08-15,
    # glab 1.110.0). The cwd is what glab actually resolves its project from.
    return view_argv(ref)


def _username(call) -> str:
    for _ in range(3):
        res = call("glab", "api", "user")
        if res is None:
            continue
        if res.returncode != 0:
            sys.stderr.write(res.stderr or "")
            continue
        try:
            name = json.loads(res.stdout).get("username")
        except (json.JSONDecodeError, AttributeError):
            name = None
        if isinstance(name, str) and name:
            return name
    raise ForgeError("could not resolve the GitLab username after 3 tries (glab api user failed or returned no "
                     "username) — MR not created; re-run create")


def create_argv(call, title: str, body_file: Path, source: str, target: str, draft: bool) -> list[str]:
    return ["glab", "mr", "create", "--title", title,
            "--description", body_file.read_text(encoding="utf-8").rstrip("\n"),
            "--assignee", _username(call), "--source-branch", source, "--squash-before-merge",
            "--remove-source-branch", "--target-branch", target, *(["--draft"] if draft else []), "--yes"]


def draft_argv(branch: str) -> list[str]:
    return ["glab", "mr", "update", branch, "--draft"]


def open_list_argv(branch: str) -> None:
    return None


def open_list(data: list) -> list[tuple]:
    return []


def url_argv(url: str) -> list[str] | None:
    m = _URL_RE.match(url)
    return ["glab", "api", "--hostname", m[1], _endpoint(m[2], m[3])] if m else None


def url_state(data: dict) -> tuple:
    return _STATES.get(data.get("state"), ""), data.get("merged_at"), data.get("source_branch")


def pipeline_argv(repo: str, branch: str, number: str) -> list[str]:
    return ["pipeline_poll_gitlab.py", repo, branch, number]


def comments_argv(slug: str, number: str, host: str) -> list[str]:
    return ["fetch_discussions.py", slug, number, host]


def merge_info(call, slug: str, number: str, host: str) -> dict:
    api = ["glab", "api", "--hostname", host]
    mr = ask_json(call, *api, _endpoint(slug, number))
    state, sha = _STATES.get(mr.get("state"), str(mr.get("state"))), str(mr.get("sha") or "")
    merge_sha = ""
    if state == "merged":  # a fast-forward merge makes no commit: the head is what landed
        merge_sha = mr.get("merge_commit_sha") or mr.get("squash_commit_sha") or sha
    run = []
    if state == "open" and sha:
        # Never `glab mr merge`: when the MR's pipeline field is null it merges at once, whatever was asked.
        run = [*api, "-X", "PUT", _endpoint(slug, number) + "/merge", "-f", f"sha={sha}"]
        if mr.get("squash") is True:
            run += ["-F", "squash=true"]
        if mr.get("force_remove_source_branch") is True:
            run += ["-F", "should_remove_source_branch=true"]
    return {"source": mr.get("source_branch"), "url": mr.get("web_url"), "state": state, "sha": sha,
            "pipeline": (mr.get("head_pipeline") or {}).get("status") or "none", "merge_sha": merge_sha, "run": run, "notes": []}


def _endpoint(slug: str, number: str) -> str:
    return f"projects/{quote(slug, safe='')}/merge_requests/{number}"
