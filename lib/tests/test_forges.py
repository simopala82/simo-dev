"""lib/forges: every forge offers the whole interface, and the shared scripts name none of them."""
import ast
import inspect
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))
from forges import FORGES, ForgeError  # noqa: E402
import forges.azure as azure  # noqa: E402
import forges.gitlab as gitlab  # noqa: E402
import forges.github as github  # noqa: E402

CONSTANTS = {"NAME": str, "CLI": str, "NOUN": str, "MARK": str, "NUMBER_KEY": str, "OPEN_STATE": str,
             "STATE_FROM_GUARD": bool, "SELF_HOSTED": bool, "CREATE_HINT": str, "NOT_FOUND_MARKERS": tuple}
FUNCTIONS = {"api_host": ["name", "loose"], "slug_from_url": ["url"], "view_argv": ["ref"], "view_fields": ["data"], "state_argv": ["ref", "slug"],
             "create_argv": ["call", "title", "body_file", "source", "target", "draft"], "draft_argv": ["branch"],
             "open_list_argv": ["branch"], "open_list": ["data"], "url_argv": ["url"], "url_state": ["data"],
             "pipeline_argv": ["repo", "branch", "number"], "comments_argv": ["slug", "number", "host"],
             "merge_info": ["call", "slug", "number", "host"]}
# Scripts that serve one forge by design, and the keychain helper of one of them.
ONE_FORGE = {"pipeline_poll_gitlab.py", "pipeline_poll_github.py", "fetch_discussions.py", "fetch_pr_threads.py", "keychain.py",
             "azure_devops.py", "pipeline_poll_azure.py", "fetch_azure_threads.py"}


@pytest.mark.parametrize("name", FORGES)
def test_a_forge_module_has_the_whole_interface(name):
    f = FORGES[name]
    assert f.NAME == name
    for const, kind in CONSTANTS.items():
        assert isinstance(getattr(f, const), kind), const
    for func, params in FUNCTIONS.items():
        assert list(inspect.signature(getattr(f, func)).parameters) == params, func
    assert all(m == m.lower() for m in f.NOT_FOUND_MARKERS)
    for argv in (f.pipeline_argv("/w", "b", "7"), f.comments_argv("o/r", "7", "h")):
        assert (LIB / argv[0]).is_file(), argv


def test_the_interface_docstring_names_every_member():
    doc = sys.modules["forges"].__doc__
    # A constant opens the text of its line (before two spaces), a function is followed by its "(".
    constants = {w for line in doc.splitlines() if line.startswith("  ") for w in line[2:].split("  ")[0].split() if w.isupper() or "_" in w}
    assert set(CONSTANTS) <= constants
    assert [f for f in FUNCTIONS if not re.search(rf"(?<!\w){f}\(", doc)] == []


@pytest.mark.parametrize("f", FORGES.values(), ids=FORGES)
def test_the_push_guard_knows_the_open_state_of_every_forge(f, monkeypatch, capsys):
    import check_mr_state
    monkeypatch.setattr(check_mr_state, "_run", lambda *a: json.dumps({"state": f.OPEN_STATE}))
    assert check_mr_state.main(["b", "--cwd", "/w", "--forge", f.NAME]) == 0


def literals(path):
    return {n.value for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def test_shared_scripts_never_branch_on_a_forge():
    names = {*FORGES, *(f.CLI for f in FORGES.values())}
    scripts = [p for p in LIB.glob("*.py") if p.name not in ONE_FORGE]
    assert len(scripts) > 10 and literals(LIB / "forges" / "gitlab.py") & names
    assert {p.name: sorted(hit) for p in scripts if (hit := literals(p) & names)} == {}


# --- merge_info ---------------------------------------------------------------------------------

def caller(*answers):
    """`call` answering in order: a dict/list as JSON, an int as that rc, None as "cannot run"."""
    seen, queue = [], list(answers)

    def call(*argv):
        seen.append(list(argv))
        a = queue.pop(0)
        if a is None:
            return None
        if isinstance(a, SimpleNamespace):
            return a
        if isinstance(a, int):
            return SimpleNamespace(returncode=a, stdout="", stderr="HTTP 502:\n  Bad Gateway")
        return SimpleNamespace(returncode=0, stdout=a if isinstance(a, str) else json.dumps(a), stderr="")
    return call, seen


GL = {"state": "opened", "sha": "abc", "source_branch": "b", "web_url": "u", "head_pipeline": {"status": "running"}, "squash": True, "force_remove_source_branch": True}
GL_API = ["glab", "api", "--hostname", "git.example.com"]


def test_gitlab_merge_is_pinned_to_the_sha_it_showed():
    call, seen = caller(GL)
    info = gitlab.merge_info(call, "g/s/r", "7", "git.example.com")
    assert seen == [[*GL_API, "projects/g%2Fs%2Fr/merge_requests/7"]]
    assert (info["state"], info["sha"], info["pipeline"], info["merge_sha"]) == ("open", "abc", "running", "")
    assert info["run"] == [*GL_API, "-X", "PUT", "projects/g%2Fs%2Fr/merge_requests/7/merge", "-f", "sha=abc",
                           "-F", "squash=true", "-F", "should_remove_source_branch=true"]


@pytest.mark.parametrize("field", ["squash", "force_remove_source_branch"])
@pytest.mark.parametrize("off", [False, None])
def test_gitlab_merge_flags_follow_the_mr(field, off):
    call, _ = caller({**GL, field: off})
    run = gitlab.merge_info(call, "g/r", "7", "h")["run"]
    assert run.count("-F") == 1 and field.removeprefix("force_") not in " ".join(run)


def test_gitlab_merged_mr_has_a_merge_sha_and_nothing_to_run():
    call, _ = caller({**GL, "state": "merged", "merge_commit_sha": "m1", "head_pipeline": None})
    info = gitlab.merge_info(call, "g/r", "7", "h")
    assert (info["state"], info["merge_sha"], info["pipeline"], info["run"]) == ("merged", "m1", "none", [])


def test_gitlab_fast_forward_merge_is_the_head_itself():
    call, _ = caller({**GL, "state": "merged", "merge_commit_sha": None, "squash_commit_sha": None})
    assert gitlab.merge_info(call, "g/r", "7", "h")["merge_sha"] == "abc"


AZ = {"state": "active", "head": "abc", "source": "b", "url": "u", "pipeline": "none", "strategy": "squash"}


@pytest.mark.parametrize("f, answers", [(gitlab, [GL]), (github, None), (azure, [AZ])], ids=FORGES)
def test_merge_info_names_the_branch_and_the_page(f, answers):
    call, _ = caller(*(answers or [GH, PASS, ALL]))
    info = f.merge_info(call, "o/r", "7", "h")
    assert (info["source"], info["url"]) == ("b", "u")


def test_gitlab_locked_mr_is_neither_open_nor_mergeable():
    call, _ = caller({**GL, "state": "locked"})
    info = gitlab.merge_info(call, "g/r", "7", "h")
    assert info["state"] == "locked" and info["run"] == []


GH = {"state": "OPEN", "headRefOid": "abc", "headRefName": "b", "url": "u", "statusCheckRollup": [{}], "mergeCommit": None}
PASS = [{"bucket": "pass"}]
METHODS = ["squashMergeAllowed", "mergeCommitAllowed", "rebaseMergeAllowed"]
ALL = dict.fromkeys(METHODS, True)


@pytest.mark.parametrize("off, flag", enumerate(["--squash", "--merge", "--rebase"]))
def test_github_merge_uses_the_first_method_the_repo_allows(off, flag):
    call, seen = caller(GH, PASS, {**ALL, **dict.fromkeys(METHODS[:off], False)})
    info = github.merge_info(call, "o/r", "7", "ghe.example.com")
    assert info["run"] == ["gh", "pr", "merge", "7", "-R", "ghe.example.com/o/r", "--match-head-commit", "abc", "--delete-branch", flag]
    assert all("ghe.example.com/o/r" in argv for argv in seen)
    assert (info["state"], info["pipeline"]) == ("open", "success") and "merge queue" in info["notes"][0]


def test_github_without_a_merge_method_stops():
    call, _ = caller(GH, PASS, dict.fromkeys(ALL, False))
    with pytest.raises(ForgeError, match="no merge method"):
        github.merge_info(call, "o/r", "7", "github.com")


def test_github_merged_pr_has_a_merge_sha_and_nothing_to_run():
    call, seen = caller({**GH, "state": "MERGED", "mergeCommit": {"oid": "m1"}})
    info = github.merge_info(call, "o/r", "7", "github.com")
    assert (info["state"], info["merge_sha"], info["run"], len(seen)) == ("merged", "m1", [], 1)


def buckets(*names):
    return [{"bucket": b} for b in names]


# The rc of gh pr checks can report the checks' result (not seen with --json on gh 2.108.0): it must not matter.
@pytest.mark.parametrize("rc, checks, want", [
    (0, buckets("pass", "skipping"), "success"), (8, buckets("pass", "pending"), "pending"), (1, buckets("pending", "fail"), "failed"),
    (1, buckets("pass", "cancel"), "failed"), (0, buckets("pass", "something-new"), "failed"), (0, [{}], "failed")])
def test_github_checks_come_from_gh_pr_checks(rc, checks, want):
    """Not from statusCheckRollup: it also lists the runs a newer run of the same check replaced."""
    replaced = [{"status": "COMPLETED", "conclusion": "CANCELLED"}, {"status": "COMPLETED", "conclusion": "SUCCESS"}]
    call, seen = caller({**GH, "statusCheckRollup": replaced}, SimpleNamespace(returncode=rc, stdout=json.dumps(checks), stderr=""), ALL)
    assert github.merge_info(call, "o/r", "7", "ghe.example.com")["pipeline"] == want
    assert seen[1] == ["gh", "pr", "checks", "7", "-R", "ghe.example.com/o/r", "--json", "bucket"]


@pytest.mark.parametrize("rollup", [None, []])
def test_github_without_checks_has_no_pipeline(rollup):
    call, seen = caller({**GH, "statusCheckRollup": rollup}, ALL)
    assert github.merge_info(call, "o/r", "7", "github.com")["pipeline"] == "none" and len(seen) == 2


@pytest.mark.parametrize("answer", [None, 1, "junk", {}, []])
def test_github_checks_that_cannot_be_read_stop(answer):
    call, _ = caller(GH, answer, ALL)
    with pytest.raises(ForgeError, match="gh pr checks"):
        github.merge_info(call, "o/r", "7", "github.com")


@pytest.mark.parametrize("f", FORGES.values(), ids=FORGES)
@pytest.mark.parametrize("answer, why", [(None, "could not run"), (1, "rc 1.*HTTP 502: Bad Gateway"), ("junk", "no JSON object"), ([1], "no JSON object")])
def test_merge_info_never_guesses(f, answer, why):
    call, _ = caller(answer)
    with pytest.raises(ForgeError, match=why):
        f.merge_info(call, "o/r", "7", "h")
