"""Published 0.1 expectations judge the public adapter independently."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

PINNED = Path(__file__).parent / "fixtures/contracts/0.1"
CASES = sorted((PINNED / "conformance/cases").iterdir())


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
    assert_expected(json.loads(result.stdout), expected)
