"""Published 0.1 expectations judge the public adapter independently."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

PINNED = Path(__file__).parent / "fixtures/contracts/0.1"
CASES = sorted((PINNED / "conformance/cases").iterdir())

# Agent Courses reasons mapped to Tutr's stable codes in docs/validation-codes.md.
NEGATIVE_RULES = {
    "20-refuse-missing-goal": ("missing-goal", "req-lesson-headings"),
    "21-refuse-unsupported-spec": ("unsupported-spec", "unsupported-spec"),
    "22-refuse-lesson-outside-phase": ("lesson-outside-phase", "req-lesson-list"),
    "23-refuse-duplicate-lesson-id": ("duplicate-lesson", "req-lesson-id-and-stage"),
    "24-refuse-explain-back-without-rubric": ("missing-rubric", "req-rubric"),
    "25-refuse-unpinned-git-project": ("bad-project", "schema-course"),
    "26-refuse-name-mismatch": ("name-mismatch", "req-course-name"),
    "27-refuse-objective-without-evidence": (
        "unknown-evidence",
        "req-objective-reference",
    ),
    "28-refuse-link-to-tutor": ("tutor-link", "req-course-links"),
}


def assert_expected(actual, expected):
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        for key, value in expected.items():
            assert key in actual
            assert_expected(actual[key], value)
    elif isinstance(expected, list):
        assert isinstance(actual, list)
        assert len(actual) == len(expected)
        for got, want in zip(actual, expected, strict=True):
            assert_expected(got, want)
    else:
        assert type(actual) is type(expected)
        assert actual == expected


def test_published_fixture_bytes_have_pinned_provenance():
    provenance = json.loads((PINNED / "PROVENANCE.json").read_text())
    assert provenance["commit"] == "f61ac6b037b2e9537986aef12763184c3776f4c1"
    actual = {
        p.relative_to(PINNED).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for name in ("examples", "schemas", "conformance")
        for p in (PINNED / name).rglob("*")
        if p.is_file()
    }
    assert actual == provenance["files"]
    assert len(list((PINNED / "examples").iterdir())) == 3
    assert len(CASES) == 17
    assert len(list((PINNED / "schemas").glob("*.json"))) == 5


@pytest.mark.parametrize("case", CASES, ids=lambda path: path.name)
def test_public_adapter_matches_published_expectation(case):
    courses = [p.parent for p in case.glob("*/COURSE.md")]
    assert len(courses) == 1
    result = subprocess.run(
        [sys.executable, "-m", "tutr", "describe", str(courses[0])],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    expected = json.loads((case / "expected.json").read_text())
    assert expected.pop("course") == courses[0].name
    actual = json.loads(result.stdout)
    assert_expected(actual, expected)
    if expected["valid"] is False:
        reference_rule, tutr_code = NEGATIVE_RULES[case.name]
        assert actual["errors"] == [tutr_code], reference_rule


@pytest.mark.parametrize(("actual", "expected"), [(True, 1), (0, False)])
def test_adapter_matcher_does_not_confuse_boolean_and_integer(actual, expected):
    with pytest.raises(AssertionError):
        assert_expected({"field": [actual]}, {"field": [expected]})
