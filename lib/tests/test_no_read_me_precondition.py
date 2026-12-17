"""Keeps the visualize `read_me` tool out of the plugin.

The `show_widget` tool description says to call `read_me` before the first `show_widget` call.
The plugin does not need it (it costs ~62k chars of context): mockups come from
`lib/mockup-template.md`. The call sites carry a counter-instruction; this is the mechanical half.
Rationale: the host repo's `.claude/docs/decisions/2026-08-22-no-read-me-before-show-widget.md`
(not shipped in the published plugin).

Four assertions:
  1. the tool's full name appears in no scanned file;
  2. each call site still carries its counter-instruction, so an inversion or a deletion that
     never spells the full name fails;
  3. grill-me's and task-intake's previews still fall back on an error, not only when the tool
     is absent;
  4. the needle can match, against a fixture that keeps the literal on purpose (a needle that
     matches nothing would make 1 pass forever).

Blind spots, not a closed set: a name split across pieces or lines; a canonical-name re-add under
a hashed MCP prefix; an "Always" clause added beside an intact "Never" one; file types outside
`SCANNED_SUFFIXES`. The forbidden literal is assembled from parts so this file does not hold it.
"""
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "read_me_control.txt"

FORBIDDEN = "mcp__visualize__" + "read_me"

REQUIRED_SENTENCES = {
    "skills/grill-me/SKILL.md": (
        "never the visualize `read_me` tool",
        "if it's unavailable or errors, skip the preview silently",
    ),
    "lib/mockup-template.md": ("Never call the visualize `read_me` tool",),
    "skills/task-intake/lib/mockup.md": (
        "never the visualize `read_me` tool",
        "Unavailable, or it errors → skip the preview",
    ),
}

SCANNED_SUFFIXES = {".md", ".sh", ".py", ".txt"}
SKIPPED_DIRS = {"__pycache__", ".pytest_cache"}


def _scanned_files():
    for path in sorted(PLUGIN_ROOT.rglob("*")):
        if path.suffix not in SCANNED_SUFFIXES or SKIPPED_DIRS & set(path.parts) or path == FIXTURE:
            continue
        if path.is_file():
            yield path


def test_no_file_names_the_read_me_tool():
    offenders = []
    for path in _scanned_files():
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if FORBIDDEN in line:
                offenders.append(f"{path.relative_to(PLUGIN_ROOT)}:{lineno}: {line.strip()}")
    assert not offenders, "the visualize read_me precondition is back:\n" + "\n".join(offenders)


def test_every_call_site_still_forbids_it_and_falls_back():
    scanned = {p.relative_to(PLUGIN_ROOT).as_posix() for p in _scanned_files()}
    for site, sentences in REQUIRED_SENTENCES.items():
        assert site in scanned, f"{site} not scanned: the forbid assertion would skip it"
        text = (PLUGIN_ROOT / site).read_text(encoding="utf-8")
        for sentence in sentences:
            assert sentence in text, f"{site} no longer carries {sentence!r}"


def test_the_whole_needle_can_match():
    assert FIXTURE.is_file(), f"positive-control fixture gone: {FIXTURE}; restore it, do not skip"
    assert FORBIDDEN in FIXTURE.read_text(encoding="utf-8"), f"{FORBIDDEN!r} not found in {FIXTURE.name}"
