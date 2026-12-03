"""task-intake's plan file: the example in lib/plan-file.md keeps the shape the plan scripts read
(plan_summary.py, check_base_freshness.py --plan-files, resume_point.py's docs/plans/ lookup), and the
skill body reaches it through one pointer."""
import re
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIB))

from check_base_freshness import files_from_plan  # noqa: E402
from flow_telemetry import FIELDS  # noqa: E402
from plan_summary import summarize  # noqa: E402

INTAKE = LIB.parent / "skills" / "task-intake"
PLAN_FILE = INTAKE / "lib" / "plan-file.md"


def _example() -> str:
    m = re.search(r"^```markdown\n(.*?)^```$", PLAN_FILE.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    assert m, "lib/plan-file.md has no ```markdown example"
    return m.group(1)


def test_example_reads_as_a_plan():
    out = summarize(_example())
    assert not out[0].endswith("(no Goal line)")
    tasks = int(next(line for line in out if line.startswith("Tasks: ")).split()[1])
    files = int(next(line for line in out if line.startswith("Files touched: ")).split()[2])
    assert tasks >= 2 and files >= 2, out


def test_example_files_are_literal_paths():
    assert files_from_plan(_example())


def test_example_has_unticked_and_ticked_steps():
    text = _example()
    assert "- [ ] " in text and "- [x] " in text


def test_body_points_to_the_plan_file_once():
    skill = (INTAKE / "SKILL.md").read_text(encoding="utf-8")
    assert skill.count("lib/plan-file.md") == 1


def test_plan_file_never_sends_to_the_full_flow():
    text = PLAN_FILE.read_text(encoding="utf-8")
    assert not re.search(r"plan-write|plan-execute|simo-dev:(commit|review-loop|mr-followup|afk)\b", text)


def test_gate_fields_named_in_the_plan_file_are_accepted():
    for key in re.findall(r"--field (\w+)=", PLAN_FILE.read_text(encoding="utf-8")):
        assert key in FIELDS["gate"], key
