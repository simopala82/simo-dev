"""The 13,500-character cap keeps the task-intake skill short. Raising it is the
user's decision, made by changing LIMIT here. Body = the text after the closing frontmatter line."""
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent.parent / "skills" / "task-intake" / "SKILL.md"
LIMIT = 13_500


def test_body_stays_under_the_cap():
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    body = text[text.index("\n---\n", 4) + len("\n---\n"):]
    assert len(body) <= LIMIT, f"task-intake body is {len(body)} chars, limit {LIMIT}"
