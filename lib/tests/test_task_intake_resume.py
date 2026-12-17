"""task-intake's resume path: the body reaches lib/resume.md through one pointer, and every script,
flag and resume_point entry the file names exists, so a contract drift fails here and not at a resume."""
import re
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent
PLUGIN = LIB.parent
INTAKE = PLUGIN / "skills" / "task-intake"
RESUME = INTAKE / "lib" / "resume.md"
CALL = re.compile(r'python3 "\$' + r'R/(lib/[\w/]+\.py)"([^`\n]*)')  # split: a literal root use here trips test_plugin_root_form


def _text() -> str:
    return RESUME.read_text(encoding="utf-8")


def test_body_points_to_the_resume_file_once():
    skill = (INTAKE / "SKILL.md").read_text(encoding="utf-8")
    assert skill.count("lib/resume.md") == 1
    assert skill.index("resume_point.py") < skill.index("flow_telemetry.py\" start")


def test_resume_file_never_sends_to_the_full_flow():
    assert not re.search(r"resume-path|plan-write|plan-execute|review-loop|mr-followup|simo-dev:(commit|afk)\b", _text())


def test_named_scripts_and_flags_exist():
    calls = CALL.findall(_text())
    assert len(calls) >= 5
    for script, rest in calls:
        source = (PLUGIN / script).read_text(encoding="utf-8")
        for flag in re.findall(r"(?<![\w-])--[a-z][a-z-]*", rest.split("$(")[0]):  # a $(…) holds git's flags
            assert f'"{flag}"' in source, (script, flag)


def test_every_resume_entry_is_mapped():
    doc = (LIB / "resume_point.py").read_text(encoding="utf-8").split('"""')[1]
    entries = set(re.findall(r"^    (\w[\w-]+) {2,}", doc, re.MULTILINE)) - {"intake"}
    assert entries == {"stop", "follow-up", "review", "implement"}
    for entry in entries:
        assert f"`{entry}`" in _text(), entry


def test_the_mr_state_guard_call_names_a_real_script_and_flag():
    text = _text()
    assert 'G="$' + 'R/lib/check_mr_state.py"' in text and (PLUGIN / "lib" / "check_mr_state.py").is_file()
    rest = text.split('python3 "$G"', 1)[1].split("\n", 1)[0]
    for flag in re.findall(r"(?<![\w-])--[a-z][a-z-]*", rest):
        assert f'"{flag}"' in (PLUGIN / "lib" / "check_mr_state.py").read_text(encoding="utf-8"), flag


def test_phase_6_mockup_pointer_has_its_definition():
    assert "the approved mockup (`lib/mockup.md`, \"Gate and after\"" in _text()
    gate = (INTAKE / "lib" / "mockup.md").read_text(encoding="utf-8").split("## Gate and after", 1)[1]
    definition = gate.split("- The approved mockup:", 1)[1].split("\n", 1)[0]
    for phrase in ("`<TASK>-mockup.html`", "grill-me design mode", "`docs/specs/…-mockup.html`", "that the task's diff from `origin/<base>` adds", "under `<WT>`", "staged", "Under autorun: park"):
        assert phrase in definition, phrase
