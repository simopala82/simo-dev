"""Azure Repos end to end: lib/azure_devops.py, pipeline_poll_azure.py, fetch_azure_threads.py and the shared scripts
that reach them, run as the skill does against a fake dev.azure.com.

The scripts have no setting for another server, since that would be a way to send the token elsewhere: a sitecustomize.py
on the test's PYTHONPATH takes every https connection to the fake, which records the host it was meant for.
"""
import base64
import json
import os
import shlex
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))
import azure_devops as az  # noqa: E402

SLUG = "acme/My Shop/web"
ORIGIN = "https://acme@dev.azure.com/acme/My%20Shop/_git/web"
PAGE = "https://dev.azure.com/acme/My%20Shop/_git/web/pullrequest/7"
PAT = "pat-s3cret"
OLD, MERGE, BASE = "0" * 40, "e" * 40, "b" * 40
REDIRECT_HTTPS = '''import http.client, os, time, urllib.request


class Fake(http.client.HTTPConnection):
    def __init__(self, host, timeout=10, **kwargs):
        super().__init__("127.0.0.1", int(os.environ["FAKE_AZURE_PORT"]), timeout=timeout)


def https_open(self, req):
    req.add_unredirected_header("X-Real-Host", req.host)
    return self.do_open(Fake, req)


urllib.request.HTTPSHandler.https_open = https_open
sleep = time.sleep
time.sleep = lambda seconds: sleep(min(seconds, 0.05))
'''


def not_found(kind):
    return 404, {"typeKey": kind, "message": f"TF401180: {kind}"}


class Server:
    """`answers`: path fragment -> (status, body) that replaces the normal answer; str body = an HTML page."""

    def __init__(self):
        self.prs, self.refs, self.builds, self.commits, self.threads, self.policies = {}, {}, [], {}, [], []
        self.requests, self.answers, self.completes = [], {}, ["completed"]
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                url = urlsplit(self.path)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                call = SimpleNamespace(method=self.command, path=unquote(url.path), query=query, host=self.headers["X-Real-Host"],
                                       auth=self.headers["Authorization"], media=self.headers["Content-Type"], body=json.loads(raw) if raw else None)
                outer.requests.append(call)
                fixed = next((a for part, a in outer.answers.items() if part in call.path), None)
                status, body = (fixed(call) if callable(fixed) else fixed) if fixed else outer.answer(call)
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html" if isinstance(body, str) else "application/json; charset=utf-8")
                if 300 <= status < 400:
                    self.send_header("Location", "https://evil.example/signin")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = do_PATCH = handle_any

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def answer(self, call):
        prefix = "/acme/My Shop/_apis/"
        assert call.path.startswith(prefix) and call.query["api-version"].startswith("7.1"), call
        path = call.path.removeprefix(prefix)
        if path == "build/builds":
            return 200, {"value": [b for b in self.builds if b["branch"] == call.query["branchName"]]}
        if path == "policy/evaluations":
            assert call.query["artifactId"] == "vstfs:///CodeReview/CodeReviewId/project-id/7"
            return 200, {"value": self.policies}
        assert path.startswith("git/repositories/web/"), call
        kind, _, rest = path.removeprefix("git/repositories/web/").partition("/")
        if kind == "refs":
            return 200, {"value": [{"name": n, "objectId": s} for n, s in self.refs.items() if n.startswith("refs/" + call.query["filter"])]}
        if kind == "commits":
            return (200, {"parents": self.commits[rest]}) if rest in self.commits else not_found("GitCommitDoesNotExistException")
        if rest.endswith("/threads"):
            return 200, {"value": self.threads}
        if call.method == "POST":
            pr = self.add_pr(**call.body)
            return 201, pr
        if not rest:
            source, status = call.query["searchCriteria.sourceRefName"], call.query["searchCriteria.status"]
            return 200, {"value": [p for p in self.prs.values() if p["sourceRefName"] == source and status in ("all", p["status"])]}
        pr = self.prs.get(int(rest))
        if pr is None:
            return not_found("GitPullRequestNotFoundException")
        if call.method == "PATCH" and call.body.get("status") == "completed":
            pr["asked"] = True
            pr["mergeStatus"] = "rejectedByPolicy"  # a leftover of an earlier try
        elif call.method == "PATCH":
            pr.update(call.body)
        if pr.get("asked") and (call.method == "GET" or self.completes == ["completed"]):
            step = self.completes.pop(0) if len(self.completes) > 1 else self.completes[0]
            if step == "completed":
                pr.update(status="completed", closedDate="2026-01-02T03:04:05.1234567Z", lastMergeCommit={"commitId": MERGE})
            pr["mergeStatus"] = step if step != "completed" else "succeeded"
        return 200, pr

    def add_pr(self, number=7, status="active", **fields):
        source = fields["sourceRefName"]
        self.prs[number] = {"pullRequestId": number, "status": status, "isDraft": False, "targetRefName": "refs/heads/master",
                            "mergeStatus": "succeeded", "lastMergeSourceCommit": {"commitId": self.refs.get(source, OLD)},
                            "repository": {"id": "repo-id", "project": {"id": "project-id"}}, **fields}
        return self.prs[number]

    def build(self, commit, branch="refs/pull/7/merge", definition=1, status="completed", result="succeeded"):
        self.builds.append({"id": len(self.builds) + 1, "definition": {"id": definition, "name": f"ci-{definition}"}, "branch": branch,
                            "sourceVersion": commit, "status": status, "result": result})

    def sent(self, method):
        return [r for r in self.requests if r.method == method]


class Machine:
    """The environment a script runs in: the fake server, no real keychain or login, its own config files."""

    def __init__(self, tmp, server):
        self.tmp, self.az = tmp, server
        bindir = tmp / "bin"
        bindir.mkdir()
        for name in ("security", "az", "glab", "gh"):  # never the real keychain or logins
            self.exe(name, "exit 1")
        (tmp / "site").mkdir()
        (tmp / "site" / "sitecustomize.py").write_text(REDIRECT_HTTPS)
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SIMO_DEV_", "DEV_FLOW_", "DETECT_REMOTE", "CLAUDE_", "AZURE_", "POLL_"))}
        self.env = {**keep, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": str(tmp), "PATH": f"{bindir}:{os.environ['PATH']}",
                    "PYTHONPATH": str(tmp / "site"), "FAKE_AZURE_PORT": str(self.az.http.server_port), "AZURE_DEVOPS_EXT_PAT": PAT,
                    "SIMO_DEV_TRACKER_CONFIG": str(tmp / "tracker.json"), "SIMO_DEV_FORGE_CONFIG": str(tmp / "forge.json"),
                    "SIMO_DEV_TELEMETRY_DIR": str(tmp / "telemetry"), "DEV_FLOW_NO_TRACKER": "1", "DETECT_REMOTE_URL": ORIGIN,
                    "POLL_INTERVAL": "1", "POLL_NOPIPE_MAX_WAIT": "0", "POLL_MAX_WAIT": "0"}

    def exe(self, name, body):
        path = self.tmp / "bin" / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def run(self, script, *args, cwd):
        res = subprocess.run([sys.executable, str(LIB / script), *args], cwd=cwd, capture_output=True, encoding="utf-8", env=self.env, timeout=60)
        assert PAT not in res.stdout + res.stderr and "Traceback" not in res.stderr, res.stderr
        return res

    def stop(self):
        assert {r.host for r in self.az.requests} <= {"dev.azure.com"}
        self.az.http.shutdown()
        self.az.http.server_close()


class World(Machine):
    def __init__(self, tmp):
        super().__init__(tmp, Server())
        self.origin, self.work = tmp / "origin.git", tmp / "work"
        self.git("init", "-q", "--bare", "-b", "master", str(self.origin))
        self.git("clone", "-q", str(self.origin), str(self.work))
        self.wgit("switch", "-q", "-c", "master")
        self.wgit("commit", "-q", "--allow-empty", "-m", "init")
        self.wgit("push", "-q", "origin", "master")
        self.branch = f"feat/azure-{uuid.uuid4().hex[:12]}"
        self.wgit("switch", "-q", "-c", self.branch)
        self.wgit("commit", "-q", "--allow-empty", "-m", "feat: x")
        self.head = self.wgit("rev-parse", "HEAD")
        self.ref = f"refs/heads/{self.branch}"
        self.az.refs = {self.ref: self.head, self.ref + "-2": OLD}
        self.az.commits = {MERGE: [BASE, self.head], "f" * 40: [BASE, OLD]}

    def git(self, *args):
        return subprocess.run(["git", "-c", "protocol.file.allow=always", *args], check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def wgit(self, *args):
        return self.git("-C", str(self.work), *args)

    def run(self, script, *args, cwd=None):
        return super().run(script, *args, cwd=cwd or self.work)

    def pr(self, *args, cwd=None):
        return self.run("azure_devops.py", "pr", *args, cwd=cwd)

    def followup(self, cmd, *args):
        return self.run("mr_followup.py", cmd, "--repo", str(self.work), *args, cwd=self.tmp)


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    yield world
    world.stop()


def keys(res):
    return dict(line.split(": ", 1) for line in res.stdout.splitlines())


# --- sign-in ------------------------------------------------------------------------------------

def test_a_pat_is_basic_with_an_empty_user(w):
    w.az.add_pr(sourceRefName=w.ref)
    assert w.pr("view", w.branch).returncode == 0
    assert w.az.requests[0].auth == "Basic " + base64.b64encode(f":{PAT}".encode()).decode()


def test_a_pat_from_the_keychain(w):
    del w.env["AZURE_DEVOPS_EXT_PAT"]
    w.exe("security", 'case "$*" in *azure-devops-pat*) echo from-keychain;; *) exit 1;; esac')
    w.az.add_pr(sourceRefName=w.ref)
    assert w.pr("view", w.branch).returncode == 0
    assert w.az.requests[0].auth == "Basic " + base64.b64encode(b":from-keychain").decode()


def test_the_az_login_token_is_bearer_and_asked_again_once_when_refused(w):
    del w.env["AZURE_DEVOPS_EXT_PAT"]
    w.exe("az", f'echo x >> "{w.tmp}/az.log"; echo "token-$(wc -l < "{w.tmp}/az.log" | tr -d " ")"')
    pr = w.az.add_pr(sourceRefName=w.ref)
    w.az.answers["pullrequests"] = lambda call: (200, {"value": [pr]}) if call.auth == "Bearer token-2" else (401, "no")
    assert w.pr("view", w.branch).returncode == 0
    assert [r.auth for r in w.az.requests] == ["Bearer token-1", "Bearer token-2"]


def test_without_a_sign_in_nothing_is_asked(w):
    del w.env["AZURE_DEVOPS_EXT_PAT"]
    res = w.pr("view", w.branch)
    assert res.returncode == 1 and "az login" in res.stderr and w.az.requests == []


@pytest.mark.parametrize("printed", ["WARNING: old\\ntok-s3cret", "tok-s3cret\\001", "tok-s3cr\\303\\251t"])
def test_an_odd_az_answer_is_refused_and_never_shown(w, printed):
    del w.env["AZURE_DEVOPS_EXT_PAT"]
    w.exe("az", f"printf '{printed}\\n'")
    res = w.pr("view", w.branch)
    assert res.returncode == 1 and "az account get-access-token" in res.stderr and "tok-s3cr" not in res.stderr and w.az.requests == []


# A missing sign-in is a login page, with or without a redirect; it is never "no pull request".
REFUSED = [(302, "<html>sign in"), (203, "<html>sign in"), (401, "<html>no"), (200, "<html>?"), (500, {"message": "boom"}),
           (404, {"typeKey": "GitRepositoryNotFoundException", "message": "TF401019"}), (200, [])]


@pytest.mark.parametrize("answer", REFUSED, ids=[f"{s}-{type(b).__name__}" for s, b in REFUSED])
def test_an_access_error_is_never_an_empty_answer(w, answer):
    w.az.answers["/_apis/"] = answer
    view = w.pr("view", w.branch)
    by_number = w.pr("view", "7")
    for res in (view, by_number):
        assert res.returncode == 1 and "no azure repos pull request found" not in res.stderr.lower()
    assert ("did not accept the sign-in" in view.stderr) == (answer[0] in (203, 302, 401))
    guard = w.run("check_mr_state.py", w.branch, "--cwd", str(w.work), "--forge", "azure-devops")
    assert (guard.returncode, guard.stdout) == (2, "unverifiable\n")
    comments = w.followup("comments", "--number", "7")
    assert comments.returncode == 2 and "UNAVAILABLE" in comments.stdout and "No open" not in comments.stdout
    assert w.followup("pipeline", "--number", "7").returncode == 5
    merge = w.followup("merge-info", "--number", "7")
    assert merge.returncode == 1 and "STOP: " in merge.stdout and "run:" not in merge.stdout


# --- find and create ----------------------------------------------------------------------------

def test_no_pr_is_told_apart_from_no_answer(w):
    for ref in (w.branch, "99"):
        assert "no azure repos pull request found" in w.pr("view", ref).stderr.lower()
        assert w.run("check_mr_state.py", ref, "--cwd", str(w.work), "--forge", "azure-devops").returncode == 3
    detect = w.followup("detect")
    assert detect.returncode == 4 and "No PR for branch" in detect.stdout


def test_the_active_pr_of_a_branch_wins_then_the_newest(w):
    w.az.add_pr(5, sourceRefName=w.ref)
    w.az.add_pr(6, "completed", sourceRefName=w.ref)
    w.az.add_pr(8, "abandoned", sourceRefName=w.ref)
    assert json.loads(w.pr("view", w.branch).stdout)["number"] == 5
    w.az.prs[5]["status"] = "abandoned"
    assert json.loads(w.pr("view", w.branch).stdout)["number"] == 8


def test_a_fork_pr_is_not_the_branch_s(w):
    w.az.add_pr(sourceRefName=w.ref, forkSource={"name": "x"})
    assert "no azure repos pull request found" in w.pr("view", w.branch).stderr.lower()
    by_number = w.pr("view", "7")
    assert by_number.returncode == 1 and "fork" in by_number.stderr


def create(w, body, draft=False):
    common = Path(w.wgit("rev-parse", "--path-format=absolute", "--git-common-dir"))
    tmp = Path(f"/tmp/claude_mr_{common.parent.name}_{w.branch.replace('/', '-')}")
    tmp.mkdir()
    try:
        (tmp / "mr_pres.json").write_text(json.dumps({"title": "feat: x"}))
        (tmp / "mr_ctx.json").write_text(json.dumps({"branch_meta": {"target": "master"}}))
        (tmp / "mr_body.md").write_text(body)
        if draft:
            (tmp / "mr_draft").write_text("1")
        return w.run("mr_create.py", "create", "--repo", str(w.work), cwd=w.tmp)
    finally:
        for path in tmp.iterdir():
            path.unlink()
        tmp.rmdir()


@pytest.mark.parametrize("draft", [False, True])
def test_create_through_the_flow(w, draft):
    res = create(w, "the body\n", draft)
    assert res.returncode == 0, res.stdout + res.stderr
    assert keys(res)["url"] == PAGE and keys(res)["forge"] == "azure-devops"
    assert [r.body for r in w.az.sent("POST")] == [{"sourceRefName": w.ref, "targetRefName": "refs/heads/master", "title": "feat: x",
                                                   "description": "the body\n", "isDraft": draft}]


def test_a_draft_the_server_ignored_is_marked_once(w):
    w.az.add_pr(sourceRefName=w.ref)
    assert json.loads(w.pr("draft", w.branch).stdout)["draft"] is True
    assert [r.body for r in w.az.sent("PATCH")] == [{"isDraft": True}]


DIAGRAM = "```mermaid\nflowchart LR\n" + "  A-->B\n" * 300 + "```\n"


def test_a_long_description_loses_its_diagram_first_and_says_so(w):
    res = create(w, f"### Impact\n{'x' * 1500}\n\n{DIAGRAM}\n### Files\n- `a.py`\n" + "y" * 1000 + "\n")
    sent = w.az.sent("POST")[0].body["description"]
    assert res.returncode == 0 and "shortened" in res.stderr
    assert len(sent) <= 4000 and "mermaid" not in sent and az.NO_DIAGRAM in sent and "### Files\n- `a.py`" in sent and az.CUT not in sent


def test_a_description_that_fits_is_untouched():
    text = "x" * 3990 + "\n"
    assert az.fit(text) == text


@pytest.mark.parametrize("line", ["a line of text", "🙂" * 20])  # an emoji counts as two characters there
def test_a_description_still_too_long_is_cut_before_its_last_line(line):
    text = az.fit(f"{line}\n" * 400 + "```python\n" + "code\n" * 2000 + "```\n\nCloses the ticket ACME-1")
    assert len(text.encode("utf-16-le")) // 2 <= 4000
    assert text.count("```") % 2 == 0 and text.rstrip().endswith("Closes the ticket ACME-1") and az.CUT in text


def test_one_endless_line_is_cut_too():
    assert len(az.fit("x" * 9000)) <= 4000


# --- follow up ----------------------------------------------------------------------------------

def test_detect_and_push(w):
    w.az.add_pr(sourceRefName=w.ref)
    out = keys(w.followup("detect"))
    assert (out["pr"], out["url"], out["base"], out["open"]) == ("7", PAGE, "master", "yes")
    assert keys(w.followup("push", "--forge", "azure-devops", "--iteration", "1"))["pushed"] == w.branch


@pytest.mark.parametrize("status", ["completed", "abandoned"])
def test_a_pr_that_is_over_stops_the_push(w, status):
    w.az.add_pr(status=status, sourceRefName=w.ref)
    assert keys(w.followup("detect"))["open"] == "no"
    assert w.followup("push", "--forge", "azure-devops", "--iteration", "1").returncode == 1


def test_two_active_prs_are_a_question(w):
    w.az.add_pr(7, sourceRefName=w.ref)
    w.az.add_pr(8, sourceRefName=w.ref, targetRefName="refs/heads/release")
    res = w.followup("detect")
    assert res.returncode == 3 and res.stdout.count("candidate: ") == 2


# (builds as (commit, branch, definition, status, result)), exit code of the poll, `pipeline:` of merge-info
PR_REF, F40 = "refs/pull/7/merge", "f" * 40
BUILDS = {
    "none": ([], 3, "none"),
    "validation": ([(MERGE, PR_REF, 1, "completed", "succeeded")], 0, "success"),
    "failed": ([(MERGE, PR_REF, 1, "completed", "failed")], 0, "failed"),
    "partial": ([(MERGE, PR_REF, 1, "completed", "partiallySucceeded")], 0, "partially succeeded"),
    "push": ([("HEAD", "BRANCH", 1, "completed", "succeeded")], 0, "success"),
    "running": ([(MERGE, PR_REF, 1, "inProgress", None)], 4, "pending"),
    "queued without a commit": ([("", PR_REF, 1, "notStarted", None)], 4, "pending"),
    "one of two running": ([(MERGE, PR_REF, 1, "completed", "succeeded"), (MERGE, PR_REF, 2, "inProgress", None)], 4, "pending"),
    "older head": ([(F40, PR_REF, 1, "completed", "succeeded")], 5, "unverified"),
    "commit gone": ([("9" * 40, PR_REF, 1, "completed", "succeeded")], 5, "unverified"),
    "rerun after a failure": ([(MERGE, PR_REF, 1, "completed", "failed"), (MERGE, PR_REF, 1, "completed", "succeeded")], 0, "success"),
    "push of an older commit": ([(OLD, "BRANCH", 1, "completed", "succeeded")], 5, "unverified"),
}


@pytest.mark.parametrize("builds, rc, word", BUILDS.values(), ids=BUILDS)
def test_builds(w, builds, rc, word):
    w.az.add_pr(sourceRefName=w.ref)
    for commit, branch, *rest in builds:
        w.az.build({"HEAD": w.head}.get(commit, commit), {"BRANCH": w.ref}.get(branch, branch), *rest)
    poll = w.followup("pipeline", "--number", "7")
    assert poll.returncode == rc, poll.stdout
    if rc == 0:
        assert f"All builds concluded: {word}." in poll.stdout
    assert keys(w.followup("merge-info", "--number", "7"))["pipeline"] == word


def test_a_green_poll_names_the_pipelines_it_left_out(w):
    w.az.add_pr(sourceRefName=w.ref)
    w.az.build(MERGE)
    w.az.build(F40, definition=2)
    poll = w.followup("pipeline", "--number", "7")
    assert poll.returncode == 0 and "not on this commit: ci-2" in poll.stdout
    out = w.followup("merge-info", "--number", "7").stdout
    assert "pipeline: success\n" in out and "note: the latest build of these pipelines is not on this commit: ci-2" in out


def test_a_pipeline_that_ran_on_head_is_not_left_out_for_its_older_build(w):
    w.az.add_pr(sourceRefName=w.ref)
    w.az.build(OLD, w.ref)
    w.az.build(MERGE)
    assert "not on this commit" not in w.followup("pipeline", "--number", "7").stdout
    out = w.followup("merge-info", "--number", "7").stdout
    assert "pipeline: success\n" in out and "not on this commit" not in out


def test_a_push_build_does_not_stand_in_for_the_validation_of_the_pr(w):
    w.az.add_pr(sourceRefName=w.ref)
    w.az.build(F40)
    w.az.build(w.head, w.ref)
    assert "note: the latest build of these pipelines is not on this commit: ci-1" in w.followup("merge-info", "--number", "7").stdout


def test_the_poll_waits_for_a_validation_that_has_not_started(w):
    w.env.update(POLL_MAX_WAIT="20", POLL_NOPIPE_MAX_WAIT="20")
    w.az.add_pr(sourceRefName=w.ref)
    w.az.build(F40)
    w.az.build(w.head, w.ref)
    asked = []

    def starts_late(call):
        asked.append(call)
        if len(asked) == 5:  # two reads a round
            w.az.build(MERGE, result="failed")
        return w.az.answer(call)
    w.az.answers["build/builds"] = starts_late
    poll = w.followup("pipeline", "--number", "7")
    assert poll.returncode == 0 and "All builds concluded: failed." in poll.stdout, poll.stdout


def test_a_pipeline_left_out_twice_is_named_once(w):
    w.az.add_pr(sourceRefName=w.ref)
    w.az.build(OLD, w.ref)
    w.az.build(F40)
    assert "not on this commit: ci-1\n" in w.followup("merge-info", "--number", "7").stdout


def test_the_poll_waits_for_the_pr_to_reach_head(w):
    w.az.add_pr(sourceRefName=w.ref, lastMergeSourceCommit={"commitId": OLD})
    w.az.build(F40)
    w.az.build(w.head, w.ref, 2)
    poll = w.followup("pipeline", "--number", "7")
    assert poll.returncode == 3 and "not HEAD" in poll.stdout


def test_a_push_after_the_builds_were_seen_ends_the_poll(w):
    w.env.update(POLL_MAX_WAIT="20", POLL_NOPIPE_MAX_WAIT="20")
    pr = w.az.add_pr(sourceRefName=w.ref)
    w.az.build(MERGE, status="inProgress")

    def moves(call):
        pr["lastMergeSourceCommit"] = {"commitId": OLD}
        return 200, {"value": w.az.builds}
    w.az.answers["build/builds"] = moves
    poll = w.followup("pipeline", "--number", "7")
    assert poll.returncode == 4 and "HEAD MOVED" in poll.stdout


def test_the_poll_refuses_to_start_without_a_sign_in(w):
    del w.env["AZURE_DEVOPS_EXT_PAT"]
    assert w.followup("pipeline", "--number", "7").returncode == 1


def thread(status, *comments, path=None, line=None, **more):
    where = {"filePath": path, "rightFileStart": {"line": line}} if path else None
    return {"status": status, "threadContext": where, **more,
            "comments": [{"author": {"displayName": "Ada"}, "commentType": "text", "content": c} if isinstance(c, str) else c for c in comments]}


def test_open_comments(w):
    w.az.threads = [thread("active", "fix this", "please", path="/src/a.py", line=3), thread("pending", "and this"),
                    *(thread(s, f"done {s}") for s in ("fixed", "wontFix", "closed", "byDesign")),
                    thread("active", "gone", isDeleted=True), thread(None, "no status"),
                    thread(None, {"commentType": "system", "content": "Ada voted 10"}),
                    thread("active", {"commentType": "text", "isDeleted": True, "content": ""})]
    res = w.followup("comments", "--number", "7")
    assert res.returncode == 0
    assert res.stdout == ("## Ada — src/a.py line 3\nfix this\n\n## Ada — src/a.py line 3\nplease\n\n"
                          "## Ada — (general comment) line ?\nand this\n\n## Ada — (general comment) line ?\nno status\n\n")


def test_no_open_comments(w):
    w.az.threads = [thread("fixed", "done")]
    assert w.followup("comments", "--number", "7").stdout == "No open review comments found.\n"


# --- merge --------------------------------------------------------------------------------------

def approve(w):
    info = keys(w.followup("merge-info", "--number", "7"))
    assert info["state"] == "open" and info["sha"] == w.head and w.az.sent("PATCH") == []
    return shlex.split(info["run"])


def run_line(w, argv):
    """From another directory, as the user's shell would."""
    return subprocess.run(argv, cwd=w.tmp, capture_output=True, text=True, env=w.env, timeout=60)


@pytest.mark.parametrize("steps", [["completed"], ["queued", "completed"]], ids=["at once", "in the background"])
def test_merge(w, steps):
    w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    w.az.completes = steps
    res = run_line(w, argv)
    assert res.returncode == 0, res.stderr
    assert [r.body for r in w.az.sent("PATCH")] == [{
        "status": "completed", "lastMergeSourceCommit": {"commitId": w.head},
        "completionOptions": {"mergeStrategy": "squash", "deleteSourceBranch": True, "bypassPolicy": False, "transitionWorkItems": False}}]
    after = keys(w.followup("merge-info", "--number", "7"))
    assert (after["state"], after["merge_sha"]) == ("merged", MERGE) and "run" not in after
    state = json.loads(w.pr("view", "7", "--repo", SLUG, cwd=w.tmp).stdout)
    assert state["merged_at"] == "2026-01-02T03:04:05Z"


@pytest.mark.parametrize("where", ["branch", "pr", "both"])
def test_a_merge_stops_when_the_head_moved_after_the_yes(w, where):
    pr = w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    if where != "pr":
        w.az.refs[w.ref] = OLD
    if where != "branch":
        pr["lastMergeSourceCommit"] = {"commitId": OLD}
    res = run_line(w, argv)
    assert res.returncode == 1 and "nothing done" in res.stderr and w.az.sent("PATCH") == []


@pytest.mark.parametrize("change", [{"status": "abandoned"}, {"status": "completed"}, {"isDraft": True}])
def test_a_merge_stops_when_the_pr_is_not_ready(w, change):
    pr = w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    pr.update(change)
    assert run_line(w, argv).returncode == 1 and w.az.sent("PATCH") == []


def test_a_merge_the_server_refuses_is_not_a_merge(w):
    w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    w.az.completes = ["queued", "conflicts"]
    res = run_line(w, argv)
    assert res.returncode == 1 and "not merged: conflicts" in res.stderr


def test_a_merge_of_another_commit_is_reported(w):
    pr = w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)

    def completes_a_newer_head(call):
        if call.method == "PATCH":
            pr.update(status="completed", lastMergeSourceCommit={"commitId": OLD})
        return 200, pr
    w.az.answers["pullrequests/7"] = completes_a_newer_head
    res = run_line(w, argv)
    assert res.returncode == 1 and f"not merged at {w.head}" in res.stderr


@pytest.mark.parametrize("answer", [(503, "<html>busy"), (200, "<html>?")])
def test_a_merge_whose_answer_is_lost_is_read_again(w, answer):
    pr = w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    lost = []

    def loses(call):
        if call.method == "PATCH":
            pr.update(status="completed", lastMergeCommit={"commitId": MERGE})
        if pr["status"] == "completed" and len(lost) < 2:  # the answer to the merge, then the first read
            lost.append(call.method)
            return answer
        return 200, pr
    w.az.answers["pullrequests/7"] = loses
    res = run_line(w, argv)
    assert res.returncode == 0 and lost == ["PATCH", "GET"], res.stderr


def merging(monkeypatch, patch, *reads):
    """az.merge over canned answers; the last read repeats. An exception is raised."""
    pr = {"pullRequestId": 7, "status": "active", "sourceRefName": "refs/heads/b", "lastMergeSourceCommit": {"commitId": "abc"}}
    queue = [{}, *reads]

    def request(method, slug, path, *args, **kwargs):
        if "/refs" in path:
            return {"value": [{"name": "refs/heads/b", "objectId": "abc"}]}
        answer = patch if method == "PATCH" else queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return {**pr, **answer}
    monkeypatch.setattr(az, "request", request)
    monkeypatch.setattr(az, "MERGE_WAIT_S", 0.2)
    monkeypatch.setattr(az, "MERGE_POLL_S", 0.01)
    return az.merge(SLUG, "7", "abc", "squash")


REJECTED = {"mergeStatus": "rejectedByPolicy"}


def test_an_old_refusal_read_after_a_lost_answer_is_not_the_outcome(monkeypatch):
    assert merging(monkeypatch, az.NoAnswer("HTTP 503"), REJECTED, {"status": "completed"})["state"] == "completed"
    with pytest.raises(az.AzureError, match="may have been sent.*HTTP 503.*rejectedByPolicy"):
        merging(monkeypatch, az.NoAnswer("HTTP 503"), REJECTED)


def test_the_last_message_names_only_what_still_holds(monkeypatch):
    with pytest.raises(az.AzureError, match="read the state again") as e:
        merging(monkeypatch, {}, az.NoAnswer("blip"), {"mergeStatus": "succeeded"})
    assert "blip" not in str(e.value) and "succeeded" not in str(e.value)  # of the trial merge, not of this one
    with pytest.raises(az.AzureError, match="HTTP 503.*blip"):
        merging(monkeypatch, az.NoAnswer("HTTP 503"), az.NoAnswer("blip"))


def test_a_merge_the_server_forbids_fails_at_once(w):
    pr = w.az.add_pr(sourceRefName=w.ref)
    argv = approve(w)
    w.az.answers["pullrequests/7"] = lambda call: (403, {"message": "TF401027: no permission"}) if call.method == "PATCH" else (200, pr)
    before = len(w.az.requests)
    res = run_line(w, argv)
    assert res.returncode == 1 and "TF401027" in res.stderr and w.az.requests[-1].method == "PATCH" and len(w.az.requests) == before + 3


def test_merge_info_stops_while_the_pr_is_behind_its_branch(w):
    w.az.add_pr(sourceRefName=w.ref, lastMergeSourceCommit={"commitId": OLD})
    res = w.followup("merge-info", "--number", "7")
    assert res.returncode == 1 and "ask again" in res.stdout and "run:" not in res.stdout


def policy(status, blocking=True, name="Minimum number of reviewers"):
    return {"status": status, "configuration": {"isBlocking": blocking, "type": {"displayName": name}}}


def test_merge_info_names_what_blocks_the_merge(w):
    w.az.add_pr(sourceRefName=w.ref, isDraft=True, mergeStatus="conflicts", completionOptions={"mergeStrategy": "rebase"})
    w.az.policies = [policy("queued"), policy("approved", name="Build"), policy("rejected", False, "Comments"), policy("notApplicable", name="Status")]
    out = w.followup("merge-info", "--number", "7").stdout
    assert "note: it is a draft" in out and "note: the server cannot merge it as it is: conflicts" in out
    assert out.count("blocking policy") == 1 and "Minimum number of reviewers (queued)" in out
    assert "--strategy rebase" in out


def test_policies_that_cannot_be_read_are_a_note(w):
    w.az.add_pr(sourceRefName=w.ref)
    w.az.answers["policy/evaluations"] = (302, "<html>")
    res = w.followup("merge-info", "--number", "7")
    assert res.returncode == 0 and "branch policies not read" in res.stdout and "run: " in res.stdout


# --- arguments ----------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [["merge", "7", "--strategy", "squash"], ["merge", "7", "--match-head-commit", "abc", "--strategy", "bypass"],
                                  ["merge-info", "some-branch"], ["view", "7", "--repo", "o/r"]])
def test_bad_arguments_ask_nothing(w, args):
    assert w.pr(*args).returncode == 2 and w.az.requests == []


def test_another_forge_s_checkout_is_refused(w):
    w.env["DETECT_REMOTE_URL"] = "https://github.com/o/r"
    res = w.pr("view", "7")
    assert res.returncode == 1 and "not an Azure Repos address" in res.stderr and w.az.requests == []


def test_a_merged_pr_is_seen_by_the_journal(w, monkeypatch):
    from forges import azure
    w.az.add_pr(status="completed", sourceRefName=w.ref, closedDate="2026-01-02T03:04:05.1234567Z", lastMergeCommit={"commitId": MERGE})
    res = run_line(w, azure.url_argv(PAGE))
    assert azure.url_state(json.loads(res.stdout)) == ("merged", "2026-01-02T03:04:05Z", w.branch)
    assert azure.url_argv("https://github.com/o/r/pull/7") is None and azure.url_argv("https://evil.example/acme/x/_git/y/pullrequest/7") is None
