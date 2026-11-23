"""Step-scoped assessment material through the public audience view."""

import json
from dataclasses import asdict

import pytest
from test_session_lifecycle import PRIVATE_ATTEMPT, events
from test_session_lifecycle import setup as setup

from tutr.session import Advance, ExplainBack, RunCheck

CHECKS = {
    "check-final-check": "agent.py defines an agent",
    "check-agent-readable": "agent.py has readable names",
}
CRITERIA = (
    "**Names the output type** and says why a typed result is safer than prose",
    "**Describes the tool call**: what triggers it and what it returns",
    "**Names one failure mode** and how the checks would catch it",
)


def assessment_content(view):
    return {
        key: value
        for key, value in view.content.items()
        if key.startswith("check-") or key == "rubric"
    }


def test_check_view_names_every_current_check_only_to_tutor_at_check(setup):
    workspace, _, journey = setup
    journey.finish_goal()
    for step in ("goal", "build", "calls"):
        journey.step("finish", step)
        for audience in ("tutor", "learner"):
            assert assessment_content(journey.session.view(audience=audience)) == {}
        journey.do(Advance())
    journey.step("finish", "check")
    before = events(workspace)
    original = journey.session.view()
    tutor = journey.session.view(audience="tutor")
    learner = journey.session.view(audience="learner")
    assert assessment_content(tutor) == CHECKS
    assert assessment_content(learner) == {}
    for sentence in CHECKS.values():
        assert sentence not in json.dumps(asdict(learner))
    assert tutor.revision == learner.revision == original.revision
    assert tutor.progress == learner.progress == original.progress
    assert tutor.progress.objectives == ()
    assert tutor.progress.passed == ()
    assert events(workspace) == before

    journey.do(RunCheck("final-check"))
    assert assessment_content(journey.session.view(audience="tutor")) == CHECKS
    journey.do(Advance())
    journey.step("finish", "review")
    for audience in ("tutor", "learner"):
        assert assessment_content(journey.session.view(audience=audience)) == {}


@pytest.mark.parametrize(("met", "passed"), [(1, False), (2, True)])
def test_explain_back_rubric_is_private_and_matches_judgement_contract(
    setup, met, passed
):
    workspace, host, journey = setup
    journey.finish_review()
    assert assessment_content(journey.session.view(audience="tutor")) == {}
    journey.do(Advance())
    journey.step("finish", "explain-back")
    before = events(workspace)
    original = journey.session.view()
    tutor = journey.session.view(audience="tutor")
    learner = journey.session.view(audience="learner")
    assert assessment_content(tutor) == {
        "rubric": "pass: 2 of 3\n\n" + "".join("- " + item + "\n" for item in CRITERIA)
    }
    assert assessment_content(learner) == {}
    for criterion in CRITERIA:
        assert criterion not in json.dumps(asdict(learner))
    assert tutor.revision == learner.revision == original.revision
    assert tutor.progress == learner.progress == original.progress
    assert tutor.judgements == learner.judgements == ()
    assert events(workspace) == before

    host.met = met
    judged = journey.do(ExplainBack(PRIVATE_ATTEMPT))
    assert host.judgements[-1].rubric.criteria == CRITERIA
    assert host.judgements[-1].rubric.threshold == 2
    assert judged.judgements[-1].of == 3
    assert judged.judgements[-1].passed is passed
