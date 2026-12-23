"""task-intake's phase 8 report names the test that failed before the code, or why there is none."""
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent.parent / "skills" / "task-intake" / "SKILL.md"


def test_phase_8_report_names_the_red_test():
    text = SKILL.read_text(encoding="utf-8")
    phase = text[text.index("\n## 8. "):text.index("\n## 9. ")]
    report = next(line for line in phase.splitlines() if line.startswith("Report: "))
    assert "red tests (command → failure, or `none: <why>`)" in report
