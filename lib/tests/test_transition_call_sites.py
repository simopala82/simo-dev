"""Pins the trailing flags on every `transition_cmd "` call site in the skill bodies.

The Jira binding (`jira_forward_transition.py`, not shipped in the published plugin) lifts a
Blocked flag only with `--clear-blocked` and otherwise exits 8. The post-push CodeReview call
lives in `lib/mr_create.py` (pinned by `test_codereview_site_is_the_script` through its
`CODEREVIEW_FLAGS` constant) and `lib/mr_followup.py` reaches it through the same function.
task-intake carries the two md sites: its "In Progress" call (phase 3) keeps a Blocked
ticket Blocked (no `--clear-blocked`, rc 8 named), its post-merge call (phase 11) clears it.

Scans every `*.md` under `skills/` for the literal `transition_cmd "`, so a new call site
spelled that way there changes the count and fails loudly. A call site elsewhere (`agents/`,
`private/skills/`) or spelled differently is not seen. The GitHub binding side of the same
contract is `test_github_transition_call_site_flags.py`, not shipped in the published plugin.
"""
import importlib.util
from collections import Counter
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent
CALL = 'transition_cmd "'
CODEREVIEW_FLAGS = "--leaf-only --sync-parent --clear-blocked ||"
INTAKE = "skills/task-intake/SKILL.md"


def call_sites():
    sites = []
    for path in sorted((PLUGIN_ROOT / "skills").rglob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if CALL in line:
                sites.append((path.relative_to(PLUGIN_ROOT).as_posix(), line))
    return sites


def test_md_call_sites_per_file():
    assert Counter(p for p, _ in call_sites()) == {INTAKE: 2}


def test_lite_in_progress_site_keeps_a_blocked_ticket_blocked():
    [line] = [line for p, line in call_sites() if '"In Progress"' in line]
    assert '"In Progress" --sync-parent`' in line and "--clear-blocked" not in line
    assert "rc 8" in line


def test_lite_post_merge_site_clears_blocked():
    [line] = [line for p, line in call_sites() if '"In Progress"' not in line]
    assert CODEREVIEW_FLAGS in line


REPO_BOUND = ('assign_cmd "', 'transition_cmd "', 'post_tracker_comment.py"')


def repo_bound_sites():
    sites = []
    for path in sorted((PLUGIN_ROOT / "skills").rglob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if any(m in line for m in REPO_BOUND):
                sites.append((path.relative_to(PLUGIN_ROOT).as_posix(), line))
    return sites


def test_repo_bound_md_sites_pass_the_repo_dir():
    """A GitHub-Issues binding resolves the repo from its cwd: every comment/assign/transition call
    site names the checkout with `--cwd`, never the Bash tool's ambient cwd."""
    sites = repo_bound_sites()
    assert Counter(p for p, _ in sites) == {INTAKE: 3}
    for _, line in sites:
        runs = line.count('assign_cmd "') + line.count('transition_cmd "')
        assert line.count('tracker_config.py" run --cwd "<') == runs, line
        assert line.count('post_tracker_comment.py"') == line.count('post_tracker_comment.py" --cwd "<'), line


def test_codereview_site_is_the_script():
    """The post-push CodeReview call lives in lib/mr_create.py, outside the `skills/**/*.md` scan."""
    script = PLUGIN_ROOT / "lib" / "mr_create.py"
    spec = importlib.util.spec_from_file_location("mr_create", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.CODEREVIEW_FLAGS == ("--leaf-only", "--sync-parent", "--clear-blocked")
    assert script.read_text(encoding="utf-8").count('"transition_cmd"') == 1


def test_mr_followup_codereview_site_is_the_shared_function():
    """lib/mr_followup.py's CodeReview call goes through mr_create.codereview, so the flags above
    cover it too."""
    text = (PLUGIN_ROOT / "lib" / "mr_followup.py").read_text(encoding="utf-8")
    assert "mc.codereview(" in text
    assert "transition_cmd" not in text
