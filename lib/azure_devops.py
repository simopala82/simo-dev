#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Azure Repos pull requests over the Azure DevOps REST API: what `gh pr` is to lib/forges/github.py.

    azure_devops.py pr view <branch|number> [--repo SLUG]
    azure_devops.py pr list <branch> [--repo SLUG]                the active ones
    azure_devops.py pr create --title T --body-file F --source B --target B [--draft] [--repo SLUG]
    azure_devops.py pr draft <branch|number> [--repo SLUG]        mark as draft
    azure_devops.py pr merge-info <number> [--repo SLUG]          merges nothing
    azure_devops.py pr merge <number> --match-head-commit SHA --strategy S [--repo SLUG]

SLUG is `organization/project/repo`; without it, the repo of the current directory's `origin`.
Prints JSON. A branch with several PRs gives its active one, else the newest. PRs from a fork are refused.

Sign-in, first match: $AZURE_DEVOPS_EXT_PAT (the variable the official CLI reads), the macOS keychain entry
`azure-devops-pat`, the token of `az login`. A PAT needs the scopes Code (read & write) and Build (read).
`request` also serves the Azure Boards scripts (lib/trackers/azure/), which need the scope Work items (read & write).
The token goes to https://dev.azure.com and nowhere else: redirects are not followed.
Azure DevOps answers a missing or bad sign-in with a redirect to a login page, or with that page at HTTP 203,
so anything but JSON is an error here, never an empty answer. On a public project a bad token can still read.

`merge-info`: `head` is the tip of the source branch, read from the branch itself (the PR's own field is the tip at
its last merge attempt); the two must agree. `pipeline` sums up the latest build of each pipeline on this head, from the
PR's build validation and from pushes to the branch; `unverified` = there are builds and none can be tied to this head.
`notes`: the pipelines that did not run on this head, and the blocking branch policies that are not met; checks that other
services post on the PR show up only there, when a policy requires them.
`merge` reads the PR again, stops when its head is not SHA, sends SHA along, then waits for the outcome, since the server
completes a PR in the background; from there on a lost answer is read again, not taken as a failure. It never bypasses a
policy and deletes the source branch.

Exit codes: 0 done; 1 refused, not found or no answer (reason on stderr); 2 bad arguments.
"""
from __future__ import annotations

import argparse
import base64
import functools
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detect_remote  # noqa: E402
import keychain  # noqa: E402
from forges import azure  # noqa: E402

API = "https://dev.azure.com"
API_VERSION = "7.1"
PAT_ENV, PAT_SERVICE = "AZURE_DEVOPS_EXT_PAT", "azure-devops-pat"
AZ_TOKEN = ("az", "account", "get-access-token", "--resource", "499b84ac-1321-427f-aa17-267ca6975798",
            "--query", "accessToken", "-o", "tsv")  # the id of Azure DevOps, the same for everyone
TIMEOUT_S = 30
MERGE_WAIT_S, MERGE_POLL_S = 90, 2
DESCRIPTION_MAX = 4000
NOT_ON_HEAD = "the latest build of these pipelines is not on this commit: "
MERGE_FAILED = ("conflicts", "failure", "rejectedByPolicy")
STRATEGIES = ("squash", "noFastForward", "rebase", "rebaseMerge")
NO_DIAGRAM = f"_(diagram left out: Azure DevOps takes {DESCRIPTION_MAX} characters)_"
CUT = f"_(cut: Azure DevOps takes {DESCRIPTION_MAX} characters)_"
_DIAGRAM_RE = re.compile(r"^```mermaid\n.*?^```$", re.MULTILINE | re.DOTALL)


class AzureError(Exception):
    """No answer the caller can use; str() says what happened."""


class NotFound(AzureError):
    """Azure DevOps answered that there is no such pull request, or commit."""


class NoAnswer(AzureError):
    """The request may have been sent and its outcome is not known."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


@functools.cache
def authorization() -> tuple[str, bool]:
    """(header value, whether asking again can give a newer one)."""
    pat, _ = keychain.get_token(PAT_SERVICE, PAT_ENV)
    if pat:
        return "Basic " + base64.b64encode(f":{pat}".encode()).decode(), False
    try:
        res = subprocess.run(AZ_TOKEN, capture_output=True, text=True)
        token = res.stdout.strip() if res.returncode == 0 else ""
    except OSError:
        token = ""
    if not token:
        raise AzureError(f"not signed in to Azure DevOps: set {PAT_ENV} to a personal access token, "
                         f"store it in the macOS keychain as `{PAT_SERVICE}`, or run `az login`")
    if not re.fullmatch(r"[!-~]+", token):  # anything else would end up in an error of the HTTP library, token included
        raise AzureError(f"`{' '.join(AZ_TOKEN[:3])}` printed something that is not a token")
    return f"Bearer {token}", True


def _send(method: str, url: str, body: dict | list | None) -> tuple[int, str, bytes]:
    headers = {"Authorization": authorization()[0], "Accept": "application/json"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json-patch+json" if isinstance(body, list) else "application/json"
    try:
        with _OPENER.open(urllib.request.Request(url, data=data, method=method, headers=headers), timeout=TIMEOUT_S) as res:
            return res.status, res.headers.get_content_type(), res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), e.read()


def request(method: str, slug: str, path: str, query: dict | None = None, body: dict | list | None = None,
            version: str = API_VERSION) -> dict:
    """The JSON object Azure DevOps answers with. A slug without a project, `organization//`, asks the organization;
    a list as the body goes as a JSON Patch."""
    org, project, _ = slug.split("/")
    what = f"{method} {path}"
    url = f"{API}/{quote(org)}/{quote(project) + '/' if project else ''}_apis/{path}?" + urlencode({**(query or {}), "api-version": version}, quote_via=quote)
    for last in (False, True):
        try:
            status, kind, raw = _send(method, url, body)
        except (OSError, http.client.HTTPException) as e:
            raise NoAnswer(f"{what}: {type(e).__name__}: {e}") from None
        if not (status in (203, 401) or 300 <= status < 400):
            break
        if last or not authorization()[1]:
            raise AzureError(f"{what}: Azure DevOps did not accept the sign-in (HTTP {status}): the token is expired, "
                             f"lacks a scope, or has no access to `{org}`")
        authorization.cache_clear()  # the token of `az login` lasts about an hour
    try:
        data = json.loads(raw) if kind == "application/json" else None
    except ValueError:
        data = None
    if not 200 <= status < 300:
        data = data if isinstance(data, dict) else {}
        missing = data.get("typeKey") in ("GitPullRequestNotFoundException", "GitCommitDoesNotExistException")
        error = NotFound if missing else NoAnswer if status >= 500 else AzureError
        raise error(f"{what}: HTTP {status}: {data.get('message') or 'no message'}")
    if not isinstance(data, dict):
        raise NoAnswer(f"{what}: HTTP {status} without a JSON object")
    return data


def repo_path(slug: str) -> str:
    return "git/repositories/" + quote(slug.split("/")[2])


def _branch(ref: str | None) -> str:
    return (ref or "").removeprefix("refs/heads/")


def _commit(pr: dict, key: str) -> str:
    return (pr.get(key) or {}).get("commitId") or ""


def _prs(slug: str, branch: str, status: str) -> list[dict]:
    query = {"searchCriteria.sourceRefName": f"refs/heads/{branch}", "searchCriteria.status": status, "$top": 100}
    prs = request("GET", slug, f"{repo_path(slug)}/pullrequests", query).get("value")
    if not isinstance(prs, list):
        raise AzureError(f"the list of pull requests of {branch} has no `value`")
    return [pr for pr in prs if not pr.get("forkSource")]  # a fork can have a branch of the same name


def get_pr(slug: str, ref: str) -> dict:
    """The PR as the API gives it. `ref`: a number, or a source branch."""
    if ref.isdigit():
        try:
            pr = request("GET", slug, f"{repo_path(slug)}/pullrequests/{ref}")
        except NotFound:
            raise NotFound(f"no Azure Repos pull request found: number {ref} in {slug}") from None
        if pr.get("forkSource"):
            raise AzureError(f"pull request {ref} comes from a fork: not supported")
        return pr
    prs = _prs(slug, ref, "all")
    if not prs:
        raise NotFound(f"no Azure Repos pull request found: source branch {ref} in {slug}")
    return max(prs, key=lambda pr: (pr["status"] == "active", pr["pullRequestId"]))


def summary(slug: str, pr: dict) -> dict:
    done = pr["status"] == "completed"
    return {"number": pr["pullRequestId"], "state": pr["status"], "draft": pr.get("isDraft") is True,
            "source": _branch(pr.get("sourceRefName")), "base": _branch(pr.get("targetRefName")),
            "url": f"{azure.web_url(slug)}/pullrequest/{pr['pullRequestId']}", "head": _commit(pr, "lastMergeSourceCommit"),
            # Seven decimals, one more than Python 3.10 reads.
            "merged_at": re.sub(r"\.\d+", "", pr.get("closedDate") or "") if done else "",
            "merge_sha": _commit(pr, "lastMergeCommit") if done else ""}


def branch_head(slug: str, branch: str) -> str:
    """The commit the branch is at on the server, "" when it is gone."""
    refs = request("GET", slug, f"{repo_path(slug)}/refs", {"filter": f"heads/{branch}"}).get("value")
    # The filter is a prefix.
    return next((ref["objectId"] for ref in refs or [] if ref["name"] == f"refs/heads/{branch}"), "")


def builds_of(slug: str, pr: dict, sha: str) -> tuple[list[dict], list[str]]:
    """(the latest builds that ran on `sha`; the names of the pipelines whose latest build did not). A build validation
    runs on the PR's merge commit, which has `sha` as a parent; a pipeline triggered by the push runs on `sha` itself. One
    pipeline can do both: a validation on `sha` makes up for an old push build, not the other way round."""
    found, elsewhere = [], {}
    for ref, merges in ((f"refs/pull/{pr['pullRequestId']}/merge", True), (pr["sourceRefName"], False)):
        query = {"repositoryId": pr["repository"]["id"], "repositoryType": "TfsGit", "branchName": ref,
                 "queryOrder": "queueTimeDescending", "$top": 100}
        builds = request("GET", slug, "build/builds", query).get("value")
        if not isinstance(builds, list):
            raise AzureError(f"the list of builds of {ref} has no `value`")
        latest = {build["definition"]["id"]: build for build in sorted(builds, key=lambda b: b["id"])}
        for build in latest.values():
            at = build.get("sourceVersion") or ""
            # A queued build may not know its commit yet: it counts as running.
            if at == sha or merges and at and sha in _parents(slug, at) or not at and build["status"] != "completed":
                found.append(build)
            elif merges or build["definition"]["id"] not in {b["definition"]["id"] for b in found}:
                elsewhere[build["definition"]["id"]] = str(build["definition"].get("name"))
    return found, list(elsewhere.values())


@functools.cache
def _parents(slug: str, commit: str) -> tuple[str, ...]:
    try:
        return tuple(request("GET", slug, f"{repo_path(slug)}/commits/{commit}").get("parents") or ())
    except NotFound:  # the merge commit of an older head can be gone
        return ()


def verdict(builds: list[dict], elsewhere: list[str]) -> str:
    """none | unverified | pending | failed | partially succeeded | success"""
    if not builds:
        return "unverified" if elsewhere else "none"
    if any(b["status"] == "completed" and b.get("result") not in ("succeeded", "partiallySucceeded") for b in builds):
        return "failed"
    if any(b["status"] != "completed" for b in builds):
        return "pending"
    if any(b["result"] == "partiallySucceeded" for b in builds):
        return "partially succeeded"
    return "success"


def _policy_notes(slug: str, pr: dict) -> list[str]:
    artifact = f"vstfs:///CodeReview/CodeReviewId/{pr['repository']['project']['id']}/{pr['pullRequestId']}"
    try:
        records = request("GET", slug, "policy/evaluations", {"artifactId": artifact}, version="7.1-preview.1").get("value") or []
    except AzureError as e:
        return [f"branch policies not read, the server still applies them: {e}"]
    notes = []
    for record in records:
        config = record.get("configuration") or {}
        if config.get("isBlocking") and record.get("status") not in ("approved", "notApplicable"):
            notes.append(f"blocking policy not met: {(config.get('type') or {}).get('displayName')} ({record.get('status')})")
    return notes


def merge_info(slug: str, number: str) -> dict:
    pr = get_pr(slug, number)
    info = summary(slug, pr)
    if info["state"] != "active":
        return info
    head = branch_head(slug, info["source"])
    if not head or head != info["head"]:
        raise AzureError(f"the pull request is at {info['head'][:12] or 'no commit'} and its branch at {head[:12] or 'none'}: "
                         "ask again in a few seconds")
    notes = ["it is a draft: publish it before the merge"] if info["draft"] else []
    if pr.get("mergeStatus") in MERGE_FAILED:
        notes.append(f"the server cannot merge it as it is: {pr['mergeStatus']}")
    builds, elsewhere = builds_of(slug, pr, head)
    if elsewhere:
        notes.append(NOT_ON_HEAD + ", ".join(elsewhere))
    return {**info, "pipeline": verdict(builds, elsewhere), "notes": notes + _policy_notes(slug, pr),
            "strategy": (pr.get("completionOptions") or {}).get("mergeStrategy") or "squash"}


def merge(slug: str, number: str, sha: str, strategy: str) -> dict:
    pr = get_pr(slug, number)
    info = summary(slug, pr)
    if info["state"] != "active":
        raise AzureError(f"pull request {number} is {info['state']}, not active: nothing done")
    if info["draft"]:
        raise AzureError(f"pull request {number} is a draft: nothing done")
    if {info["head"], branch_head(slug, info["source"])} != {sha}:
        raise AzureError(f"the head of pull request {number} is not {sha} any more: nothing done")
    options = {"mergeStrategy": strategy, "deleteSourceBranch": True, "bypassPolicy": False, "transitionWorkItems": False}
    path = f"{repo_path(slug)}/pullrequests/{number}"
    lost = ""
    try:
        pr = request("PATCH", slug, path, body={"status": "completed", "lastMergeSourceCommit": {"commitId": sha}, "completionOptions": options})
    except NoAnswer as e:
        lost = str(e)
    end = time.monotonic() + MERGE_WAIT_S
    while pr["status"] == "active":
        time.sleep(MERGE_POLL_S)
        unread = ""
        try:
            pr = get_pr(slug, number)  # the answer to the PATCH can still carry the `mergeStatus` of an earlier try
        except AzureError as e:
            unread = str(e)
        if pr["status"] != "active":
            break
        refused = pr["mergeStatus"] if not unread and pr.get("mergeStatus") in MERGE_FAILED else ""
        if refused and not lost:
            raise AzureError(f"not merged: {refused}: {pr.get('mergeFailureMessage') or 'no message'}")
        if time.monotonic() >= end:
            why = "; ".join(filter(None, (lost, unread, refused))) or "the PR is still active"
            raise AzureError(f"the merge may have been sent and is not seen done after {MERGE_WAIT_S}s, read the state again before anything else: {why}")
    info = summary(slug, pr)
    if info["state"] != "completed" or info["head"] != sha:
        raise AzureError(f"pull request {number} is now {info['state']} at {info['head']}, not merged at {sha}: look at it")
    return info


def _length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2  # how .NET counts


def fit(text: str) -> str:
    """`text` in DESCRIPTION_MAX characters: without its diagrams, then cut before its last line, which can be the
    one that links the ticket."""
    if _length(text) <= DESCRIPTION_MAX:
        return text
    text = _DIAGRAM_RE.sub(NO_DIAGRAM, text)
    if _length(text) <= DESCRIPTION_MAX:
        return text
    *lines, last = text.rstrip("\n").split("\n")
    tail = f"\n\n{CUT}\n" + (f"\n{last}\n" if last != "```" and _length(last) < 200 else "")
    room = DESCRIPTION_MAX - _length(tail) - len("\n```")
    kept, used = [], 0
    for line in lines:
        used += _length(line) + 1
        if used > room:
            break
        kept.append(line)
    fence = "\n```" if sum(line.startswith("```") for line in kept) % 2 else ""
    return "\n".join(kept) + fence + tail


def create(slug: str, title: str, text: str, source: str, target: str, draft: bool) -> dict:
    description = fit(text)
    if description != text:
        print(f"azure_devops: the description was over {DESCRIPTION_MAX} characters and was shortened", file=sys.stderr)
    body = {"sourceRefName": f"refs/heads/{source}", "targetRefName": f"refs/heads/{target}", "title": title,
            "description": description, "isDraft": draft}
    return summary(slug, request("POST", slug, f"{repo_path(slug)}/pullrequests", body=body))


def draft(slug: str, ref: str) -> dict:
    number = get_pr(slug, ref)["pullRequestId"]
    return summary(slug, request("PATCH", slug, f"{repo_path(slug)}/pullrequests/{number}", body={"isDraft": True}))


def slug_of(repo: str) -> str:
    """The slug of the checkout `repo`. AzureError when its origin is not on Azure Repos."""
    found = detect_remote.detect(repo)
    if not found or found[0] != azure.NAME:
        raise AzureError(f"the origin of {repo} is not an Azure Repos address")
    return found[1]


def _slug_arg(value: str) -> str:
    if len(parts := value.split("/")) != 3 or not all(parts):
        raise argparse.ArgumentTypeError("wants organization/project/repo")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    pr = parser.add_subparsers(dest="group", required=True).add_parser("pr").add_subparsers(dest="cmd", required=True)
    for name in ("view", "list", "create", "draft", "merge-info", "merge"):
        p = pr.add_parser(name)
        p.add_argument("--repo", type=_slug_arg)
        if name == "create":
            for flag in ("--title", "--body-file", "--source", "--target"):
                p.add_argument(flag, required=True)
            p.add_argument("--draft", action="store_true")
        else:
            p.add_argument("ref")
        if name == "merge":
            p.add_argument("--match-head-commit", required=True)
            p.add_argument("--strategy", required=True, choices=STRATEGIES)
    args = parser.parse_args(argv)
    if args.cmd in ("merge-info", "merge") and not args.ref.isdigit():
        parser.error("wants the number of the pull request")
    try:
        slug = args.repo or slug_of(os.getcwd())
        if args.cmd == "view":
            out = summary(slug, get_pr(slug, args.ref))
        elif args.cmd == "list":
            out = [summary(slug, p) for p in _prs(slug, args.ref, "active")]
        elif args.cmd == "create":
            out = create(slug, args.title, Path(args.body_file).read_text(encoding="utf-8"), args.source, args.target, args.draft)
        elif args.cmd == "draft":
            out = draft(slug, args.ref)
        elif args.cmd == "merge-info":
            out = merge_info(slug, args.ref)
        else:
            out = merge(slug, args.ref, args.match_head_commit, args.strategy)
    except AzureError as e:
        print(f"azure_devops: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.stderr.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
