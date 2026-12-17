"""Every `lib/...` path a plugin markdown file names must exist where a reader resolves it.

A skill loads with its own directory as base (`skills/<name>/`), so a bare `lib/x.md` in a skill
body means `skills/<name>/lib/x.md`. A file anywhere else in the plugin (`docs/`, root `lib/*.md`)
reads paths from the plugin root. Anything else is written rooted, and a rooted path resolves from
the plugin root whatever file names it:

  - the plugin-root placeholder + `/<path>` in a rendered `SKILL.md` (the harness substitutes it);
  - the prelude's `R` + `/<path>` in a file loaded with Read.

A bare `skills/<name>/lib/...` path (the form `docs/` uses for a skill's lib) resolves from the
same base as a bare `lib/...`, so inside a skill it must be rooted as well.

A bare `docs/...` inside a skill usually names the user's repo (`docs/specs/`, `docs/plans/`), so it
is reported only when it names a path that exists in the plugin's own `docs/`: that one must be
rooted. A bare ref to a plugin doc that no longer exists is indistinguishable from a repo path and
passes; a rooted one is caught like any rooted ref.

A path from the author's own setup (`local-marketplace/simo-dev/`, `~/.claude/reference/`) is
forbidden in a skill's markdown outright: it resolves nowhere else, the published plugin included.
The plugin's own state under `~/.claude/` (`simo-dev/tracker.json`, `state/dev-flow/`) exists in
every install and stays allowed.

Both spellings are assembled from parts below: `test_plugin_root_form.py` reads a `.py` file as
one code region, where a literal use without the prelude fails it.

Forbid, not classify: no exception list for "prose that only names a script". A bare plugin-root
path inside a skill reads as that skill's own `lib/` (a design-mode run once took
`lib/mockup-template.md` for missing and built its mockup without it), so it must be rooted too.

Not checked: `CHANGELOG.md` (names deleted files on purpose), a path holding a placeholder (the
match stops before one of `<*{$[-`, as in `lib/<name>.py` or `lib/x-<n>.md`) and `.py`/`.sh` files.
"""
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent
SKIPPED_DIRS = {"__pycache__", ".pytest_cache", "fixtures"}
SKIPPED_FILES = {"CHANGELOG.md"}
PLACEHOLDER_NEXT = set("<*{$[-")

PLACEHOLDER = "${" + "CLAUDE_PLUGIN_ROOT" + "}"
R_FORM = "$" + "R"

BARE = re.compile(r"(?<![\w$/.{}~-])(?P<ref>lib/[\w./-]*\w)")
ROOTED = re.compile("(?:" + re.escape(PLACEHOLDER) + "|" + re.escape(R_FORM) + r")/(?P<ref>[\w./-]*\w)")
SKILL_LIB = re.compile(r"(?<![\w$/.{}~-])(?P<ref>skills/[\w-]+/lib/[\w./-]*\w)")
DOCS = re.compile(r"(?<![\w$/.{}~-])(?P<ref>docs/[\w./-]*\w)")


def _scanned_files(root):
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if SKIPPED_DIRS & set(rel.parts) or path.name in SKIPPED_FILES:
            continue
        yield path


def _base_for(path, root):
    rel = path.relative_to(root)
    if rel.parts[0] == "skills" and len(rel.parts) > 2:
        return root / "skills" / rel.parts[1]
    return root


def _matches(pattern, line):
    for m in pattern.finditer(line):
        if line[m.end():m.end() + 1] not in PLACEHOLDER_NEXT:
            yield m.group("ref")


def dead_refs(root):
    """(file, line, ref, base) for every reference whose target is missing under its base."""
    dead = []
    for path in _scanned_files(root):
        label = path.relative_to(root).as_posix()
        own_base = _base_for(path, root)
        bases = ((BARE, own_base), (SKILL_LIB, own_base), (ROOTED, root))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pattern, ref_base in bases:
                for ref in _matches(pattern, line):
                    if not (ref_base / ref).exists():
                        dead.append((label, n, ref, ref_base.relative_to(root).as_posix()))
            if own_base != root:
                for ref in _matches(DOCS, line):
                    if (root / ref).exists() and not (own_base / ref).exists():
                        dead.append((label, n, ref, own_base.relative_to(root).as_posix()))
    return dead


def test_every_lib_reference_resolves():
    dead = dead_refs(PLUGIN_ROOT)
    assert not dead, (
        f"references that do not resolve; in a skill write a plugin-root path as `{PLACEHOLDER}/...` "
        f"(SKILL.md) or `{R_FORM}/...` (Read-loaded file):\n"
        + "\n".join(f"{f}:{n}: {ref} (from {base}/)" for f, n, ref, base in dead)
    )


def test_no_skill_names_the_author_setup():
    """The prelude's own fallback ends `.../simo-dev"`, with no trailing slash, so it never matches."""
    needles = ("local-marketplace/simo-dev/", "~/.claude/reference/")
    offenders = [
        f"{p.relative_to(PLUGIN_ROOT)}:{n}"
        for p in _scanned_files(PLUGIN_ROOT)
        if p.relative_to(PLUGIN_ROOT).parts[0] == "skills"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if any(needle in line for needle in needles)
    ]
    assert not offenders, (
        f"a path from the author's setup; write `{PLACEHOLDER}/...` for a plugin file, or name what "
        "the user's CLAUDE.md points to:\n" + "\n".join(offenders)
    )


def test_the_scan_reaches_skill_bodies_and_their_refs():
    """Positive control: a regex or base that matches nothing makes the test above vacuous."""
    scanned = {p.relative_to(PLUGIN_ROOT).as_posix() for p in _scanned_files(PLUGIN_ROOT)}
    assert "skills/task-intake/SKILL.md" in scanned
    body = (PLUGIN_ROOT / "skills/task-intake/SKILL.md").read_text(encoding="utf-8")
    assert any(_matches(BARE, body)), "no bare lib/ ref found in task-intake, which has several"
    assert any(_matches(ROOTED, body)), "no rooted ref found in task-intake, which has several"


def test_a_dead_reference_is_reported(tmp_path):
    skill = tmp_path / "skills" / "demo"
    (skill / "lib").mkdir(parents=True)
    (skill / "lib" / "here.md").write_text("x")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "root.md").write_text("x")
    (skill / "SKILL.md").write_text(
        f"ok `lib/here.md`, ok `{PLACEHOLDER}/lib/root.md`, ok `{R_FORM}/lib/<name>.py`\n"
        f"dead `lib/root.md`, dead `{R_FORM}/lib/gone.py`, dead `skills/demo/lib/here.md`\n"
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "flow.md").write_text(
        "ok `skills/demo/lib/here.md`, ok `lib/x-<n>.md`, dead `skills/demo/lib/nope.md`\n"
        "ok `skills/demo/lib/<n>.md`, dead `lib/nodir/<n>.md`\n"
    )
    assert dead_refs(tmp_path) == [
        ("docs/flow.md", 1, "skills/demo/lib/nope.md", "."),
        ("docs/flow.md", 2, "lib/nodir", "."),
        ("skills/demo/SKILL.md", 2, "lib/root.md", "skills/demo"),
        ("skills/demo/SKILL.md", 2, "skills/demo/lib/here.md", "skills/demo"),
        ("skills/demo/SKILL.md", 2, "lib/gone.py", "."),
    ]


def test_a_bare_plugin_doc_in_a_skill_is_reported(tmp_path):
    """A bare `docs/x` in a skill is the user's repo unless it names a plugin doc."""
    skill = tmp_path / "skills" / "demo"
    skill.mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "flow.md").write_text("ok `docs/flow.md` from the plugin root\n")
    (tmp_path / "docs" / "images").mkdir()
    (skill / "SKILL.md").write_text(
        f"dead `docs/flow.md`, ok `{PLACEHOLDER}/docs/flow.md`, ok `docs/specs/x-design.md`, ok `docs/adr/`\n"
        "dead `docs/images`\n"
    )
    assert dead_refs(tmp_path) == [
        ("skills/demo/SKILL.md", 1, "docs/flow.md", "skills/demo"),
        ("skills/demo/SKILL.md", 2, "docs/images", "skills/demo"),
    ]
