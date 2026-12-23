"""Every trailing flag a `transition_cmd "` call site passes (and `lib/mr_create.py`'s `CODEREVIEW_FLAGS`,
commit step 9's CodeReview call) must be accepted by the GitHub
script (`lib/trackers/github/github_issue_transition.py`, `trailing_flags`).

Same class as the old "--sync-parent alone" bug: a flag added to a skill call site but not to
`trailing_flags` turns every GitHub-tracked transition into a usage error (rc 1), swallowed by
the call site's own `|| echo WARNING`. Flags are derived from the call sites, not listed here,
so a new flag fails this test until the binding accepts it.
"""
import importlib.util
import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
BINDING = PLUGIN_ROOT / "lib" / "trackers" / "github" / "github_issue_transition.py"
CALL = 'transition_cmd "'


def call_site_flags():
    sites = []
    for path in sorted((PLUGIN_ROOT / "skills").rglob("*.md")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if CALL in line:
                args = re.split(r"\|\||;", line.split(CALL, 1)[1])[0]
                sites.append((f"{path.relative_to(PLUGIN_ROOT).as_posix()}:{n}", re.findall(r"--[a-z][a-z-]*", args)))
    spec = importlib.util.spec_from_file_location("mr_create", PLUGIN_ROOT / "lib" / "mr_create.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sites.append(("lib/mr_create.py:CODEREVIEW_FLAGS", list(module.CODEREVIEW_FLAGS)))
    return sites


@pytest.fixture(scope="module")
def binding():
    assert BINDING.is_file(), f"GitHub binding not found at {BINDING} (moved?)"
    spec = importlib.util.spec_from_file_location("github_issue_transition", BINDING)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_call_site_passes_flags():
    sites = call_site_flags()
    assert sites
    assert all(flags for _, flags in sites), sites


@pytest.mark.parametrize("site,flags", call_site_flags(), ids=[s for s, _ in call_site_flags()])
def test_binding_accepts_call_site_flags(site, flags, binding, monkeypatch, capsys):
    monkeypatch.delenv("DEV_FLOW_NO_TRACKER", raising=False)
    assert binding.main(["UP-5", "In Review", *flags]) == 0, site
    assert "no-op" in capsys.readouterr().err
