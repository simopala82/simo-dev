"""Pins the sample-value rule on the surfaces that feed it to a model.

Sample data in an MR diagram reads as a measured fact unless it says it is an example: a value a
test invented, shown bare on an edge, looks like what the system produced. The rule is one
formatting instruction, "prefix every sample value with `e.g.`". It does not ask where a sample
value comes from, so one the author made up is covered like one copied from a test. Whether a
value is a sample or something the diff itself sets is still the author's call.

Mechanical assertions, no classification:
  1. every listed surface states the rule;
  2. the request built for each mode carries it, in the prompt and in the schema sent with it;
  3. the two prompt templates keep the sample-data bullet identical;
  4. in a prompt example, each occurrence of a SAMPLE_LITERALS value sits in a quoted label that
     also holds `e.g.`; an occurrence outside any quoted label fails too.

A green run means these held. It does not mean a generated presentation follows the rule: that
takes a generation on a diff whose tests hold invented numbers. Observed limits of the checks, not
a closed list: RULE is a substring match, so a sentence that negates the rule still passes 1 and
2; assertion 4 reads backtick spans that close on their own line and the literals in
SAMPLE_LITERALS only, so an example in prose or with a new literal is not checked, and it takes
an `e.g.` anywhere in the label, also after the value.

SURFACES is hardcoded on purpose, as in test_mermaid_escape_surfaces.py. It holds the files a
search of this plugin for "sample data" found on 2026-12-25; a surface that words the rule
differently is not in it.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"

spec = importlib.util.spec_from_file_location("mr_presentation", LIB / "mr_presentation.py")
mr_presentation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr_presentation)

PROMPTS = (
    LIB / "prompts" / "mr_presentation_create.txt",
    LIB / "prompts" / "mr_presentation_review.txt",
)
SURFACES = PROMPTS + (LIB / "schemas" / "mr_presentation.json",)

# The prompts write the prefix as inline code, the schema description in single quotes.
RULE = re.compile(r"prefix every sample value with [`']e\.g\.[`']")
BULLET_ANCHOR = "Put concrete sample data ONLY"
SAMPLE_LITERALS = ("111,222,333", "4200")


@pytest.mark.parametrize("surface", SURFACES, ids=lambda p: p.name)
def test_surface_states_the_sample_value_rule(surface):
    assert surface.is_file(), f"listed surface is missing: {surface}"
    assert RULE.search(surface.read_text(encoding="utf-8")), (
        f"{surface.name} no longer tells the author to prefix every sample value with 'e.g.'. "
        "If this surface moved, update SURFACES; do not delete the assertion."
    )


@pytest.mark.parametrize("mode", ["create", "review"])
def test_request_carries_the_sample_value_rule(mode):
    diff = (FIXTURES / "simple_diff.txt").read_text(encoding="utf-8")
    context = json.loads((FIXTURES / "simple_ctx.json").read_text(encoding="utf-8"))
    request = mr_presentation.prepare_request(diff, context, mode)
    assert RULE.search(request["prompt"]), f"the {mode} request prompt lost the sample-value rule"
    assert RULE.search(request["schema"]["properties"]["mermaid"]["description"]), (
        f"the schema sent with the {mode} request lost the sample-value rule"
    )


def test_prompt_sample_data_bullets_match():
    bullets = []
    for prompt in PROMPTS:
        lines = [ln for ln in prompt.read_text(encoding="utf-8").splitlines() if BULLET_ANCHOR in ln]
        assert len(lines) == 1, f"{prompt.name}: expected exactly one {BULLET_ANCHOR!r} bullet, found {len(lines)}"
        bullets.append(lines[0])
    assert bullets[0] == bullets[1], "the two prompt templates' sample-data bullet has drifted apart"


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_prompt_examples_mark_their_sample_values(prompt):
    spans = re.findall(r"`([^`\n]*)`", prompt.read_text(encoding="utf-8"))
    shown = [span for span in spans if any(literal in span for literal in SAMPLE_LITERALS)]
    assert shown, f"{prompt.name}: no example shows a literal of SAMPLE_LITERALS any more; update the tuple"
    bare = []
    for span in shown:
        # The marker counts only in the label that holds the value: one on a sibling label marks nothing.
        marked_labels = [label for label in re.findall(r'"([^"]*)"', span) if "e.g." in label]
        if any(span.count(literal) != sum(label.count(literal) for label in marked_labels) for literal in SAMPLE_LITERALS):
            bare.append(span)
    assert not bare, (
        f"{prompt.name} shows a sample value outside a quoted label that holds 'e.g.': {bare}. "
        "A model copies the examples before it follows the rule above them."
    )
