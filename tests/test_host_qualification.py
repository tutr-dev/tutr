import json
import subprocess
import sys
from pathlib import Path

import pytest

from tutr.session import Session

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/host_qualification.py"
COMMIT = "a1" * 20


def harness(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_prepare_installs_synthetic_course_in_a_fresh_workspace(tmp_path):
    workspace = tmp_path / "clean"
    result = harness("prepare", workspace)
    assert result.returncode == 0, result.stderr
    session = Session.open(workspace, "host-qualification")
    assert session.view().legal_actions == ("Start",)
    assert harness("prepare", workspace).returncode == 2


@pytest.fixture(scope="module")
def reference_transcript(tmp_path_factory):
    output = tmp_path_factory.mktemp("qualification") / "reference.json"
    result = harness("smoke", "--commit", COMMIT, "--output", output)
    assert result.returncode == 0, result.stderr
    return output


def test_reference_smoke_records_only_verified_stdio_behaviour(reference_transcript):
    record = json.loads(reference_transcript.read_text(encoding="utf-8"))
    assert record["host"]["kind"] == "reference"
    assert record["host"]["name"] == "mcp-python-sdk"
    assert record["course"] == "host-qualification"
    assert record["tutr"]["commit"] == COMMIT
    cases = record["cases"]
    assert {name: case["status"] for name, case in cases.items()} == {
        "gate": "pass",
        "refusal": "pass",
        "edit-lock": "unverified",
        "restart-resume": "pass",
        "idempotent-retry": "pass",
    }
    assert [item["event"] for item in cases["idempotent-retry"]["events"]] == [
        "action_replayed",
        "no_additional_gate",
    ]
    assert cases["edit-lock"]["events"] == []
    validated = harness("validate", reference_transcript)
    assert validated.returncode == 0, validated.stderr


@pytest.mark.parametrize(
    ("host_name", "exit_code"), [("Grok Bot", 0), ("Pydantic AI", 2)]
)
def test_validator_recognises_current_actual_host_names(
    reference_transcript, tmp_path, host_name, exit_code
):
    record = json.loads(reference_transcript.read_text(encoding="utf-8"))
    record["host"] = {"kind": "actual", "name": host_name, "version": "synthetic"}
    record["capabilities"] = dict.fromkeys(record["capabilities"], False)
    record["cases"] = {
        name: {"status": "unverified", "events": []} for name in record["cases"]
    }
    path = tmp_path / "actual.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    result = harness("validate", path)
    assert result.returncode == exit_code, (result.stdout, result.stderr)


@pytest.mark.parametrize(
    "invalid",
    ["private-field", "false-qualification", "missing-case", "invalid-course"],
)
def test_validator_refuses_nonconforming_records(
    reference_transcript, tmp_path, invalid
):
    record = json.loads(reference_transcript.read_text(encoding="utf-8"))
    if invalid == "private-field":
        record["cases"]["gate"]["events"][0]["raw_reply"] = "synthetic private text"
    elif invalid == "false-qualification":
        record["cases"]["edit-lock"] = {
            "status": "pass",
            "events": [{"event": "write_blocked"}],
        }
    elif invalid == "missing-case":
        del record["cases"]["refusal"]
    else:
        record["course"] = "../host-qualification"
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    result = harness("validate", path)
    assert result.returncode == 2
    assert "synthetic private text" not in result.stderr
