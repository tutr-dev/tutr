"""Shipped example courses read cleanly and teach through the evidence they name."""

from pathlib import Path

import pytest

from tutr.course import open_course

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(scope="module")
def reusable_prompt():
    return open_course(EXAMPLES / "reusable-prompt")


def test_reusable_prompt_reads_cleanly_in_teaching_order(reusable_prompt):
    heading = next(line for line in reusable_prompt.body.splitlines() if line.strip())
    assert reusable_prompt.warnings == ()
    assert reusable_prompt.summary["name"] == "reusable-prompt"
    assert reusable_prompt.summary["spec"] == "0.1"
    assert heading == "# Write a prompt you can reuse"
    assert [lesson.id for lesson in reusable_prompt.lessons] == [
        "choose",
        "write",
        "explain",
    ]


def test_reusable_prompt_lessons_each_carry_one_evidence_kind(reusable_prompt):
    choose, write, explain = reusable_prompt.lessons

    assert len(choose.calls) == 1
    assert (choose.checks, choose.objectives, choose.rubric) == ((), (), None)

    [check] = write.checks
    assert (check.kind, check.scope, check.run) == ("observe", ("prompt.md",), None)
    assert [objective.by for objective in write.objectives] == [check.id]
    assert write.starter == ("prompt.md",)
    assert (write.calls, write.rubric) == ((), None)

    assert [objective.by for objective in explain.objectives] == ["explain-back"]
    assert explain.rubric is not None
    assert explain.rubric.path == "explain/tutor/rubric.md"
    assert (explain.calls, explain.checks) == ((), ())

    # Only observation remains, so no lesson asks the learner to run code.
    lessons = reusable_prompt.lessons
    kinds = {check.kind for lesson in lessons for check in lesson.checks}
    assert kinds == {"observe"}
