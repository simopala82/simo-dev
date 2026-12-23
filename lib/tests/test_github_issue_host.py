"""The github-issues tracker talks to the server of the repo, also with gh logged in to github.com too.

The fake `gh` picks the server as gh 2.108 was measured to do (both hosts logged in, no request sent): from the
checkout for the commands that read the repo there, else from the host in --repo or --hostname, else from GH_HOST,
else github.com.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN_ROOT / "lib" / "trackers" / "github"
ENTERPRISE = "ghe.example.com"

FAKE_GH = '''#!{python}
import json, os, sys
args, checkout = sys.argv[1:], os.environ["FAKE_CHECKOUT_HOST"]
value = lambda flag: args[args.index(flag) + 1] if flag in args else ""
default = os.environ.get("GH_HOST") or "github.com"
if args[0] in ("api", "project"):
    server = value("--hostname") or default
elif "--repo" in args:
    server = value("--repo").split("/")[0] if value("--repo").count("/") == 2 else default
else:
    server = checkout
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps([server, args]) + "\\n")
pr = {{"number": 7, "merged": True, "mergedAt": "2026-01-02T00:00:00Z",
      "closingIssuesReferences": {{"nodes": [{{"number": 5, "repository": {{"nameWithOwner": "team/app"}}}}]}}}}
project = {{"id": "PVT_1", "number": 2, "owner": {{"login": "team"}}}}
issue = {{"state": "OPEN", "timelineItems": {{"nodes": [{{"isCrossRepository": False, "source": pr}}]}},
         "projectItems": {{"nodes": [{{"id": "PVTI_1", "project": project}}]}}}}
if args[:2] == ["repo", "view"]:
    print({{".nameWithOwner": "team/app", ".url": f"https://{{checkout}}/team/app"}}[value("-q")])
elif args[:2] == ["issue", "view"]:
    print(json.dumps({{"title": "t", "state": "OPEN", "url": "u", "labels": [], "body": "", "comments": []}}))
elif args[:2] == ["api", "graphql"]:
    print(json.dumps({{"data": {{"repository": {{"issue": issue, "pullRequests": {{"nodes": []}}}}}}}}))
elif args[:2] == ["project", "field-list"]:
    options = [{{"id": "o1", "name": "In Progress"}}, {{"id": "o2", "name": "Done"}}]
    print(json.dumps({{"fields": [{{"id": "f", "name": "Status", "type": "ProjectV2SingleSelectField", "options": options}}]}}))
'''

CASES = {
    "fetch": ("github_issue_fetch.py", ["UP-5", "1"], ["issue view"]),
    "comment": ("github_issue_comment.py", ["UP-5", "/dev/null"], ["issue comment"]),
    "in-progress": ("github_issue_transition.py", ["UP-5", "In Progress"],
                    ["label create", "issue edit", "api graphql", "project field-list", "project item-edit"]),
    # "issue close" also proves that the merged PR's closing reference still matches a repo name without host.
    "closed": ("github_issue_transition.py", ["UP-5", "Closed"],
               ["api graphql", "issue close", "issue edit", "api graphql", "project field-list", "project item-edit"]),
}


def _run(tmp_path, host, script, args):
    gh, log = tmp_path / "gh", tmp_path / "log"
    gh.write_text(FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("GH_HOST", "GH_REPO", "DEV_FLOW_NO_TRACKER")}
    env |= {"PATH": f"{tmp_path}{os.pathsep}{env['PATH']}", "FAKE_CHECKOUT_HOST": host, "FAKE_LOG": str(log)}
    result = subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    return [json.loads(line) for line in log.read_text().splitlines()], result.stderr


@pytest.mark.parametrize("host", [ENTERPRISE, "github.com"])
@pytest.mark.parametrize("case", CASES)
def test_every_call_goes_to_the_server_of_the_repo(tmp_path, case, host):
    script, args, expected = CASES[case]
    calls, _ = _run(tmp_path, host, script, args)
    assert [" ".join(a[:2]) for _, a in calls] == ["repo view", *expected]
    assert {" ".join(a[:2]): server for server, a in calls if server != host} == {}


@pytest.mark.parametrize("host,shown", [(ENTERPRISE, f" {ENTERPRISE}/team/app#5 (gh's default repo for the cwd)"),
                                        ("github.com", " team/app#5 (gh's default repo for the cwd)")])
@pytest.mark.parametrize("case", CASES)
def test_the_printed_repo_names_a_server_other_than_github_com(tmp_path, case, host, shown):
    script, args, _ = CASES[case]
    assert shown in _run(tmp_path, host, script, args)[1]


def test_the_skill_names_the_server_in_every_command_that_needs_it():
    text = (PLUGIN_ROOT / "skills" / "github-issues" / "SKILL.md").read_text()
    api = re.findall(r"gh api [^\n]*", text)
    repo = re.findall(r'--repo "([^"]*)"', text)
    assert api and all('--hostname "<host>"' in line for line in api), api
    assert repo and all(value == "<host>/<owner/repo>" for value in repo), repo
