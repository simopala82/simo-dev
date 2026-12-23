"""Azure Boards end to end: the scripts of lib/trackers/azure/, run as the flow does against the fake dev.azure.com of
test_azure_devops.py. The states of User Story and Bug are those the API gave for public Agile projects, Epic is a customized
one of theirs; "Reviewed" and "Shuffled" are made up; those of the other processes are from Microsoft's "workflow and state categories" page."""
import itertools
import json
import runpy
from pathlib import Path

import pytest
from test_azure_devops import Machine, Server, World, create
from test_github_transition_call_site_flags import call_site_flags

TRANSITION = Path(__file__).resolve().parents[1] / "trackers/azure/azure_boards_transition.py"
URL = "https://dev.azure.com/acme/My%20Shop"
ME = "me@example.com"
REPRO = "Microsoft.VSTS.TCM.ReproSteps"
P, I, R, C, X = "Proposed", "InProgress", "Resolved", "Completed", "Removed"
STATES = {
    "Issue": [("To Do", P), ("Doing", I), ("Done", C)],
    "User Story": [("New", P), ("Active", I), ("Resolved", I), ("Closed", C), ("Removed", X)],
    "Bug": [("New", P), ("Active", I), ("Resolved", R), ("Closed", C)],
    "Product Backlog Item": [("New", P), ("Approved", P), ("Committed", I), ("Done", C), ("Removed", X)],
    "Task": [("To Do", P), ("In Progress", I), ("Done", C), ("Removed", X)],
    "Requirement": [("Proposed", P), ("Active", I), ("Resolved", I), ("Closed", C)],
    "Epic": [("New", P), ("Active", I), ("Resolved", I), ("In Progress", I), ("Done", C), ("Removed", X)],
    "Custom": [("New", P), ("Analysis", I), ("In Progress", I), ("Code Review", I), ("Ready for Testing", R), ("Closed", C)],
    "Reviewed": [("New", P), ("Active", I), ("Resolved", I), ("Code Review", I), ("Closed", C)],
    "Shuffled": [("New", P), ("Resolved", I), ("Active", I), ("Closed", C)],
    "Request": [("Requested", P), ("Closed", C)],
}


class Boards(Server):
    def __init__(self):
        super().__init__()
        self.items, self.comments, self.me = {}, {}, {"properties": {"Account": {"$value": ME}}}
        self.before_patch = lambda: None

    def item(self, number=12, kind="Issue", state="To Do", formats=None, relations=(), **fields):
        self.items[number] = {"id": number, "rev": 3, "multilineFieldsFormat": formats or {}, "relations": list(relations), "fields": {
            "System.TeamProject": "My Shop", "System.WorkItemType": kind, "System.State": state, "System.Title": "Fix the cart", **fields}}
        return self.items[number]

    def answer(self, call):
        if call.path == "/acme/_apis/connectionData":
            return 200, {"authenticatedUser": self.me}
        path = call.path.removeprefix("/acme/My Shop/_apis/wit/")
        if path == call.path:
            return super().answer(call)
        what, _, rest = path.partition("/")
        if what == "workItems":
            assert rest.endswith("/comments") and call.query["api-version"] == "7.1-preview.4"
            number = int(rest.split("/")[0])
            if call.method == "POST":
                assert call.query["format"] == "markdown"
                return 200, {"id": 1, **call.body}
            comments = self.comments.get(number, [])
            assert call.query["order"] == "desc"
            return 200, {"totalCount": len(comments), "comments": comments[::-1][:int(call.query["$top"])]}
        assert call.query["api-version"] == "7.1"
        if what == "workitemtypes" and not rest:
            return 200, {"value": [{"name": n, "isDisabled": n == "Request", "fields": [{"referenceName": "System.Description"}] + [{"referenceName": REPRO}] * (n == "Bug")}
                                   for n in STATES]}
        if what == "workitemtypes":
            return 200, {"value": [{"name": n, "category": c} for n, c in STATES.get(rest.removesuffix("/states"), [])]}
        if what == "workitemtypecategories":
            return 200, {"defaultWorkItemType": {"name": {"Microsoft.RequirementCategory": "User Story", "Microsoft.TaskCategory": "Task"}[rest]}}
        assert what == "workitems", call
        if call.method == "POST":
            assert call.media == "application/json-patch+json" and rest.startswith("$")
            return 200, {"id": 13, "rev": 1}
        item = self.items.get(int(rest))
        if item is None:
            return 404, {"typeKey": "WorkItemUnauthorizedAccessException", "message": f"TF401232: Work item {rest} does not exist, or you do not have permissions to read it."}
        if call.method == "PATCH":
            assert call.media == "application/json-patch+json"
            self.before_patch()
            for op in call.body:
                if op["op"] == "test" and item["rev"] != op["value"]:
                    return 412, {"message": "TF26071: This work item has been changed by someone else"}
                if op["op"] == "add":
                    item["fields"][op["path"].removeprefix("/fields/")] = op["value"]
            item["rev"] += 1
        return 200, item

    def writes(self):
        return [r for r in self.requests if r.method != "GET"]


@pytest.fixture
def b(tmp_path):
    machine = Machine(tmp_path, Boards())
    del machine.env["DEV_FLOW_NO_TRACKER"]
    machine.config = lambda **entry: (tmp_path / "tracker.json").write_text(json.dumps({"ACME": {"type": "azure-boards", "url": URL, **entry}}))
    machine.config()
    machine.field = lambda name, *args: machine.run("tracker_config.py", "run", "ACME", name, *args, cwd=tmp_path)
    machine.fetch = lambda key="ACME-12", n="10": machine.field("scope_fetch_cmd", key, n)
    machine.move = lambda state, *flags: machine.field("transition_cmd", "ACME-12", state, *flags)
    machine.create = lambda *args: machine.run("trackers/azure/azure_boards_create.py", "ACME", *args, cwd=tmp_path)
    yield machine
    machine.stop()


def body(b, text):
    path = b.tmp / "body.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


# --- the project of a prefix, and access --------------------------------------------------------

@pytest.mark.parametrize("url", [URL, URL + "/", "https://acme@dev.azure.com/acme/My%20Shop", "https://acme.visualstudio.com/My%20Shop",
                                 "https://acme.visualstudio.com/DefaultCollection/My%20Shop"])
def test_every_address_of_the_project_works(b, url):
    b.config(url=url)
    b.az.item()
    res = b.fetch()
    assert res.returncode == 0 and f"URL: {URL}/_workitems/edit/12\n" in res.stdout


@pytest.mark.parametrize("url", ["", "https://dev.azure.com/acme", "http://dev.azure.com/acme/shop", "https://evil.example/acme/shop",
                                 "https://dev.azure.com.evil.example/acme/shop", "https://dev.azure.com/acme/shop/_workitems/edit/12",
                                 "https://me:hunter2@evil.example/acme/shop", "git@host:v3/acme",
                                 "https://dev.azure.com/acme/6ce954b1-ce1f-45d1-b94d-e6bf2464ba2c"])
def test_another_address_is_refused_before_any_request(b, url):
    b.config(url=url)
    for res in (b.fetch(), b.field("assign_cmd", "ACME-12"), b.move("In Progress"), b.field("comment_cmd", "ACME-12", body(b, "x")), b.create("--title", "t", "--body-file", body(b, "x"))):
        assert res.returncode == 1 and "set ACME url https://dev.azure.com/" in res.stderr and "hunter2" not in res.stderr
    assert b.az.requests == []


@pytest.mark.parametrize("key", ["ACME-", "acme-12", "ACME-12x", "12", "ACME-1/../2"])
def test_a_bad_key_asks_nothing(b, key):
    for name, *args in (("scope_fetch_cmd", "10"), ("assign_cmd",), ("transition_cmd", "Done"), ("comment_cmd", body(b, "x"))):
        assert b.field(name, key, *args).returncode == 1
    assert b.az.requests == []


REFUSED = [(302, "<html>sign in"), (203, "<html>sign in"), (401, "<html>no"), (200, "<html>?"), (200, {}), (500, {"message": "boom"})]


@pytest.mark.parametrize("answer", REFUSED, ids=[f"{s}-{type(a).__name__}" for s, a in REFUSED])
def test_an_access_error_is_never_an_empty_answer(b, answer):
    b.az.item()
    b.az.answers["/_apis/"] = answer
    for res in (b.fetch(), b.field("assign_cmd", "ACME-12"), b.move("In Progress"), b.field("comment_cmd", "ACME-12", body(b, "x")), b.create("--title", "t", "--body-file", body(b, "x"))):
        assert res.returncode == 3 and res.stdout == "" and res.stderr.startswith("azure_boards_")
    assert b.az.writes() == []


def test_a_missing_item_is_an_error_with_the_server_s_words(b):
    for res in (b.fetch("ACME-99"), b.field("assign_cmd", "ACME-99"), b.field("transition_cmd", "ACME-99", "Done"), b.field("comment_cmd", "ACME-99", body(b, "x"))):
        assert res.returncode == 3 and "TF401232" in res.stderr and res.stdout == ""
    assert b.az.writes() == []


def test_an_item_of_another_project_is_not_touched(b):
    b.az.item(**{"System.TeamProject": "Payroll"})
    for res in (b.fetch(), b.field("assign_cmd", "ACME-12"), b.move("Done"), b.field("comment_cmd", "ACME-12", body(b, "x"))):
        assert res.returncode == 3 and "Payroll" in res.stderr and res.stdout == ""
    assert b.az.writes() == []


# --- read ---------------------------------------------------------------------------------------

def test_fetch_prints_the_item_and_its_last_comments_oldest_first(b):
    html = ('<p>First &amp; second -&nbsp;</p><div><br></div><ul><li>one</li><li><p>two <a href="https://x.example/a">link</a></p><ul><li>deep</li><li></li></ul></li></ul>'
            '<style>p{}</style><pre>a\n  b</pre>')
    b.az.item(kind="Bug", state="Active", formats={REPRO: "markdown"}, relations=[
        {"rel": "System.LinkTypes.Hierarchy-Reverse", "url": "https://dev.azure.com/acme/_apis/wit/workItems/3"},
        {"rel": "System.LinkTypes.Hierarchy-Forward", "url": "https://dev.azure.com/acme/_apis/wit/workItems/14"},
        {"rel": "System.LinkTypes.Hierarchy-Forward", "url": "https://dev.azure.com/acme/_apis/wit/workItems/15"}, {"rel": "Hyperlink", "url": "https://x.example"}],
        **{"System.Description": html, REPRO: "- open `List&lt;T&gt;`\n- **boom**", "Microsoft.VSTS.Common.AcceptanceCriteria": "<p>It works è ✓</p>",
           "System.AssignedTo": {"displayName": "Ann", "uniqueName": "ann@example.com"}, "System.Tags": "cart; ui"})
    b.az.comments[12] = [{"text": f"<div>note {n}</div>", "format": "html", "createdBy": {"displayName": "Bob"}, "createdDate": f"2026-01-0{n}T00:00:00Z"} for n in (1, 2, 3)]
    b.az.comments[12][2].update(format="markdown", text="- *note* 3")
    res = b.fetch(n="2")
    assert res.returncode == 0, res.stderr
    assert res.stdout == f"""ACME-12: Fix the cart
Type: Bug
Status: Active
Assigned to: Ann
Tags: cart; ui
Parent: ACME-3
Children: ACME-14, ACME-15
URL: {URL}/_workitems/edit/12

First & second -

- one
- two link (https://x.example/a)
  - deep
  -
a
  b

--- Repro steps ---
- open `List<T>`
- **boom**

--- Acceptance criteria ---
It works è ✓

--- last 2 of 3 comments ---

Bob, 2026-01-02T00:00:00Z:
note 2

Bob, 2026-01-03T00:00:00Z:
- *note* 3
"""


def test_fetch_of_a_bare_item_without_comments(b):
    b.az.item()
    res = b.fetch(n="0")
    assert res.stdout == f"ACME-12: Fix the cart\nType: Issue\nStatus: To Do\nURL: {URL}/_workitems/edit/12\n\n(no description)\n"
    assert not any("comments" in r.path for r in b.az.requests)


def test_fetch_prints_any_character_on_a_windows_pipe(b):
    b.env["PYTHONIOENCODING"] = "cp1252"
    b.az.item(**{"System.Title": "naïve → 購入"})
    assert "naïve → 購入" in b.fetch().stdout


def test_comments_that_cannot_be_read_are_an_error(b):
    b.az.item()
    b.az.answers["/comments"] = (403, {"message": "no"})
    res = b.fetch()
    assert res.returncode == 3 and res.stdout == ""


# --- assign -------------------------------------------------------------------------------------

@pytest.mark.parametrize("now", [None, {"displayName": "Ann", "uniqueName": "ann@example.com"}, {"displayName": "x", "uniqueName": None}])
def test_assign_to_the_user_of_the_token(b, now):
    b.az.item(**({"System.AssignedTo": now} if now else {}))
    assert b.field("assign_cmd", "ACME-12").returncode == 0
    assert [r.body for r in b.az.writes()] == [[{"op": "test", "path": "/rev", "value": 3}, {"op": "add", "path": "/fields/System.AssignedTo", "value": ME}]]


def test_assign_twice_writes_once(b):
    b.az.item(**{"System.AssignedTo": {"uniqueName": ME.upper()}})
    res = b.field("assign_cmd", "ACME-12")
    assert res.returncode == 0 and "already" in res.stderr and b.az.writes() == []


@pytest.mark.parametrize("me", [{}, {"descriptor": "System:PublicAccess;x", "properties": {"Account": {"$value": "Anonymous"}}}])
def test_assign_needs_to_know_who_you_are(b, me):
    b.az.item()
    b.az.me = me
    assert b.field("assign_cmd", "ACME-12").returncode == 3 and b.az.writes() == []


# --- move ---------------------------------------------------------------------------------------

STAY = None
MOVES = [  # type, state now, target, state after
    ("Issue", "To Do", "In Progress", "Doing"), ("Issue", "Doing", "Resolved", "Done"), ("Issue", "Doing", "Closed", "Done"),
    ("User Story", "New", "In Progress", "Active"), ("User Story", "Active", "Resolved", "Resolved"), ("User Story", "Resolved", "Done", "Closed"),
    ("Bug", "Active", "Resolved", "Resolved"), ("Bug", "Active", "Completed", "Closed"),
    ("Product Backlog Item", "Approved", "In Progress", "Committed"), ("Product Backlog Item", "Committed", "Resolved", "Done"),
    ("Task", "To Do", "In Progress", "In Progress"), ("Task", "In Progress", "Resolved", "Done"),
    ("Requirement", "Proposed", "In Progress", "Active"), ("Requirement", "Active", "Resolved", "Resolved"),
    ("Epic", "New", "In Progress", "In Progress"), ("Epic", "Active", "Resolved", "Resolved"), ("Epic", "In Progress", "Resolved", "Resolved"), ("Custom", "In Progress", "Resolved", "Ready for Testing"),
    ("Custom", "New", "In Progress", "In Progress"), ("Custom", "In Progress", "CodeReview", "Code Review"),
    ("Custom", "Code Review", "ready for testing", "Ready for Testing"), ("Custom", "New", "CodeReview", "Code Review"),
    # never back, never sideways, never out of Removed or Completed
    ("Issue", "Doing", "In Progress", STAY), ("Issue", "Done", "In Progress", STAY), ("Issue", "Done", "Resolved", STAY),
    ("Issue", "Doing", "To Do", STAY), ("Issue", "Doing", "CodeReview", STAY), ("Issue", "Doing", "Ready for Testing", STAY),
    ("User Story", "Removed", "In Progress", STAY), ("User Story", "Active", "Removed", STAY), ("User Story", "Closed", "Resolved", STAY),
    ("User Story", "Resolved", "Resolved", STAY), ("Bug", "Resolved", "Resolved", STAY), ("Epic", "Resolved", "In Progress", STAY),
    ("Requirement", "Resolved", "In Progress", STAY), ("Custom", "Code Review", "In Progress", STAY), ("Custom", "Code Review", "Analysis", STAY),
    ("Custom", "Ready for Testing", "CodeReview", STAY), ("Request", "Requested", "In Progress", STAY),
]


@pytest.mark.parametrize("kind, now, target, after", MOVES)
def test_a_move_goes_forward_by_category(b, kind, now, target, after):
    b.az.item(kind=kind, state=now)
    res = b.move(target)
    assert res.returncode == 0 and res.stderr.strip(), res.stderr
    assert b.az.items[12]["fields"]["System.State"] == (after or now)
    want = [[{"op": "test", "path": "/rev", "value": 3}, {"op": "add", "path": "/fields/System.State", "value": after}]] if after else []
    assert [r.body for r in b.az.writes()] == want


@pytest.mark.parametrize("kind, path", [
    ("Issue", ["Doing", "Doing", "Done"]), ("User Story", ["Active", "Active", "Resolved"]), ("Bug", ["Active", "Active", "Resolved"]),
    ("Epic", ["In Progress", "In Progress", "Resolved"]), ("Product Backlog Item", ["Committed", "Committed", "Done"]),
    ("Task", ["In Progress", "In Progress", "Done"]), ("Requirement", ["Active", "Active", "Resolved"]),
    ("Custom", ["In Progress", "Code Review", "Ready for Testing"]),
    ("Reviewed", ["Active", "Code Review", "Resolved"]), ("Shuffled", ["Active", "Active", "Resolved"])])
def test_the_moves_of_a_whole_task(b, kind, path):
    b.az.item(kind=kind, state=STATES[kind][0][0])
    seen = []
    for target in ("In Progress", "CodeReview", "Resolved"):
        assert b.move(target).returncode == 0
        seen.append(b.az.items[12]["fields"]["System.State"])
    assert seen == path


def test_a_whole_task_ends_in_resolved_however_the_states_are_listed(monkeypatch):
    monkeypatch.syspath_prepend(str(TRANSITION.parent))
    destination = runpy.run_path(str(TRANSITION))["destination"]
    others = ["In Progress", "Active", "Code Review", "Testing"]
    listed = [order for n in range(1, 5) for group in itertools.combinations(others, n) for order in itertools.permutations([*group, "Resolved"])]
    for order, category in itertools.product(listed, (I, R)):
        states = [("New", P), *((name, category if name in ("Resolved", "Code Review") else I) for name in order), ("Closed", C)]
        now, seen = "New", []
        for target in ("In Progress", "CodeReview", "Resolved"):
            now = destination(states, now, target)[0] or now
            seen.append(now)
        if [name for name, cat in states if cat == I and name != "Resolved"]:
            assert seen[0] != "Resolved", states
        assert ("Code Review" not in order or seen[1] == "Code Review") and seen[2] == "Resolved", (states, seen)


def test_the_default_state_after_the_merge(b):
    assert b.run("tracker_config.py", "get", "ACME", "post_merge_state", cwd=b.tmp).stdout == "Resolved"


@pytest.mark.parametrize("site, flags", call_site_flags(), ids=[s for s, _ in call_site_flags()])
def test_every_flag_the_flow_passes_is_accepted(b, site, flags):
    b.az.item()
    assert b.move("In Progress", *flags).returncode == 0 and len(b.az.writes()) == 1


def test_a_change_made_meanwhile_is_not_overwritten(b):
    item = b.az.item()
    b.az.before_patch = lambda: item.update(rev=4)
    res = b.move("In Progress")
    assert res.returncode == 3 and "TF26071" in res.stderr and item["fields"]["System.State"] == "To Do"


def test_a_rule_that_refuses_the_state_is_reported(b):
    b.az.item()
    b.az.answers["workitems/12"] = lambda call: (400, {"message": "TF401320: Rule Error for field Reason"}) if call.method == "PATCH" else (200, b.az.items[12])
    res = b.move("In Progress")
    assert res.returncode == 3 and "TF401320" in res.stderr


def test_a_state_the_server_did_not_take_is_an_error(b):
    item = b.az.item()
    b.az.answers["workitems/12"] = lambda call: (200, item)
    res = b.move("In Progress")
    assert res.returncode == 3 and "To Do" in res.stderr


def test_a_state_unknown_to_the_type_is_an_error(b):
    b.az.item(state="Lost")
    assert b.move("In Progress").returncode == 3 and b.az.writes() == []


def test_the_opt_out_asks_nothing(b):
    b.env["DEV_FLOW_NO_TRACKER"] = "1"
    for res in (b.move("In Progress"), b.field("assign_cmd", "ACME-12"), b.field("comment_cmd", "ACME-12", body(b, "x"))):
        assert res.returncode == 0
    assert b.az.requests == []


# --- comment ------------------------------------------------------------------------------------

def test_a_gate_comment_is_markdown_and_keeps_its_angle_brackets(b):
    b.az.item()
    res = b.run("post_tracker_comment.py", "--cwd", str(b.tmp), "ACME-12", body(b, "Plan\n\n* `List<T>` & co è\n"), cwd=b.tmp)
    assert res.stdout == "posted: ACME-12\n"
    [post] = b.az.writes()
    assert (post.path, post.body) == ("/acme/My Shop/_apis/wit/workItems/12/comments", {"text": "Plan\n\n* `List&lt;T&gt;` &amp; co è\n"})


def test_a_comment_from_a_missing_or_empty_file_is_not_sent(b):
    b.az.item()
    for path in (str(b.tmp / "nope.md"), body(b, " \n")):
        assert b.field("comment_cmd", "ACME-12", path).returncode == 1
    assert b.az.writes() == []


@pytest.mark.parametrize("answer", [(503, "<html>busy"), (200, "<html>?")])
def test_a_lost_answer_says_to_look_before_a_retry(b, answer):
    b.az.item()
    b.az.answers["/comments"] = answer
    b.az.answers["workitems/$"] = answer
    for res in (b.field("comment_cmd", "ACME-12", body(b, "x")), b.create("--title", "t", "--body-file", body(b, "x"))):
        assert res.returncode == 3 and "may have gone through" in res.stderr
    assert len(b.az.writes()) == 2


# --- create -------------------------------------------------------------------------------------

def patch(title, text, field="System.Description", parent=None):
    link = {"rel": "System.LinkTypes.Hierarchy-Reverse", "url": f"https://dev.azure.com/acme/_apis/wit/workItems/{parent}"}
    return [{"op": "add", "path": "/fields/System.Title", "value": title}, {"op": "add", "path": f"/fields/{field}", "value": text},
            {"op": "add", "path": f"/multilineFieldsFormat/{field}", "value": "Markdown"}] + ([{"op": "add", "path": "/relations/-", "value": link}] if parent else [])


@pytest.mark.parametrize("args, kind, want", [
    ((), "User Story", patch("New cart", "## Why\n`a&lt;b&gt;` & c\n")),
    (("--type", "bug"), "Bug", patch("New cart", "## Why\n`a&lt;b&gt;` & c\n", REPRO)),
    (("--parent", "ACME-12"), "Task", patch("New cart", "## Why\n`a&lt;b&gt;` & c\n", parent=12)),
    (("--parent", "ACME-12", "--type", "User Story"), "User Story", patch("New cart", "## Why\n`a&lt;b&gt;` & c\n", parent=12))])
def test_create(b, args, kind, want):
    b.az.item()
    res = b.create("--title", "New cart", "--body-file", body(b, "## Why\n`a<b>` & c\n"), *args)
    assert (res.returncode, res.stdout) == (0, f"ACME-13\n{URL}/_workitems/edit/13\n"), res.stderr
    [post] = b.az.writes()
    assert (post.path, post.body) == (f"/acme/My Shop/_apis/wit/workitems/${kind}", want)


def test_a_dry_run_says_where_and_what_and_writes_nothing(b):
    b.az.item()
    res = b.create("--title", "New cart", "--body-file", body(b, "x"), "--parent", "ACME-12", "--dry-run")
    assert res.returncode == 0 and all(s in res.stdout for s in ("dry run", "acme/My Shop", "Task", "New cart", "ACME-12"))
    assert b.az.writes() == []


def test_a_lowercase_prefix_gives_a_key_the_flow_reads(b):
    res = b.run("trackers/azure/azure_boards_create.py", "acme", "--title", "t", "--body-file", body(b, "x"), cwd=b.tmp)
    assert res.stdout.startswith("ACME-13\n")


@pytest.mark.parametrize("args, says", [(("--type", "Story"), "User Story"), (("--type", "Request"), "User Story"), (("--parent", "OTHER-1"), "ACME"), (("--title", " "), "title")])
def test_create_refuses_what_it_can_not_make(b, args, says):
    res = b.create("--title", "t", "--body-file", body(b, "x"), *args)
    assert res.returncode == 1 and says in res.stderr and b.az.writes() == []


def test_create_under_a_missing_parent_creates_nothing(b):
    assert b.create("--title", "t", "--body-file", body(b, "x"), "--parent", "ACME-99").returncode == 3 and b.az.writes() == []


# --- the flow around it -------------------------------------------------------------------------

def test_the_pr_description_ends_with_the_work_item(tmp_path):
    w = World(tmp_path)
    (tmp_path / "tracker.json").write_text(json.dumps({"ACME": {"type": "azure-boards", "url": URL}}))
    line = w.run("tracker_config.py", "ticket-line", "ACME-12").stdout
    assert line == "\n#12\n"
    assert create(w, "the body\n" + "x" * 5000 + line).returncode == 0
    [post] = w.az.sent("POST")
    w.stop()
    assert post.body["description"].endswith("\n#12\n") and len(post.body["description"]) <= 4000


def test_the_page_of_a_ticket(b):
    assert b.run("tracker_config.py", "get", "ACME", "browse_url", cwd=b.tmp).stdout == URL + "/_workitems/edit/{number}"
    b.config(url="")
    assert b.run("tracker_config.py", "get", "ACME", "browse_url", cwd=b.tmp).stdout == ""
