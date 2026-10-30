"""A damaged complete final line remains history; a deleted line is lost history."""

import json
from pathlib import Path

import pytest

from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_RC1, CourseError, install_course

FIXTURE = (
    Path(__file__).parent / "fixtures/contracts/host-attested-rc1/examples/quickstart"
)


def history(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(FIXTURE, workspace=workspace, context=HOST_ATTESTED_RC1)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {
            "kind": "check-run",
            "lesson": "finish",
            "check": "final-check",
            "result": "not-run",
        },
        expected_revision=2,
        request_key="check",
    )
    expected = {
        "spec": "1.0",
        "course": "quickstart",
        "version": "1.0.0",
        "snapshot": installed.course.identity,
        "profile": "host-attested",
        "contract_revision": "host-attested-rc1",
        "generation": 1,
        "history": [],
        "project": None,
        "position": {"lesson": "finish", "step": "goal"},
        "lessons": {"finish": {"status": "started"}},
        "calls": [],
        "objectives": [],
        "consent": [],
        "declined": [],
    }
    return workspace, expected


def damaged_line(original, damage):
    if damage == "invalid-json":
        return b'{"kind":\n'
    if damage == "non-object":
        return b"[]\n"
    if damage == "oversize":
        return original.rstrip(b"\n") + b" " * 4097 + b"\n"
    if damage == "invalid-utf8":
        return b"\xff\n"
    if damage == "duplicate-keys":
        return original.replace(b'"kind":', b'"kind":"hint-given","kind":', 1)
    if damage in {"NaN", "Infinity", "-Infinity"}:
        return original.rstrip(b"\n")[:-1] + b',"ignored":' + damage.encode() + b"}\n"
    event = json.loads(original)
    if damage == "boolean-generation":
        event["generation"] = True
    else:
        # Not-run/error outcomes cannot carry an admission in retained RC1 context.
        event["result"] = damage
        event["admission"] = {"occurrence": "a" * 32, "operation": "check"}
    return json.dumps(event).encode() + b"\n"


@pytest.mark.parametrize(
    "damage",
    [
        "invalid-json",
        "non-object",
        "boolean-generation",
        "duplicate-keys",
        "oversize",
        "invalid-utf8",
        "NaN",
        "Infinity",
        "-Infinity",
        "not-run",
        "error",
    ],
)
def test_corrupted_final_complete_line_is_preserved_and_surviving_history_replayed(
    tmp_path, damage
):
    workspace, expected = history(tmp_path)
    directory = workspace / ".agents/records/quickstart"
    events = directory / "events.jsonl"
    control = directory / "control.json"
    lines = events.read_bytes().splitlines(keepends=True)
    assert len(lines) == 3
    lines[-1] = damaged_line(lines[-1], damage)
    damaged = b"".join(lines)
    assert damaged.endswith(b"\n")
    events.write_bytes(damaged)
    assert json.loads(control.read_bytes())["revision"] == 3

    for _ in range(2):
        view = CourseStore.open(workspace, "quickstart").read()
        assert view.record == expected
        assert view.revision == 3
        assert [item.code for item in view.findings].count("invalid-event") == 1
        assert "interrupted-write" not in [item.code for item in view.findings]
        assert events.read_bytes() == damaged
        assert not (directory / "events.partial").exists()
        assert json.loads(control.read_bytes())["revision"] == 3
        assert json.loads((directory / "record.json").read_bytes()) == expected

    store = CourseStore.open(workspace, "quickstart")
    appended = store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "check"},
        expected_revision=3,
        request_key="after-damage",
    )
    assert appended.revision == 4
    assert appended.event["_tutr"] == {"revision": 4, "request_key": "after-damage"}
    expected["position"] = {"lesson": "finish", "step": "check"}
    assert appended.record == expected
    assert events.read_bytes().startswith(damaged)
    assert len(events.read_bytes().splitlines()) == 4
    reopened = CourseStore.open(workspace, "quickstart")
    view = reopened.read()
    assert view.revision == 4
    assert view.record == expected
    assert json.loads(control.read_bytes())["revision"] == 4
    assert "invalid-event" in [item.code for item in view.findings]
    assert (
        reopened.append(
            {"kind": "step-entered", "lesson": "finish", "step": "check"},
            expected_revision=3,
            request_key="after-damage",
        ).event
        == appended.event
    )
    assert len(events.read_bytes().splitlines()) == 4
    with pytest.raises(CourseError) as stale:
        reopened.append(
            {"kind": "hint-given", "lesson": "finish"},
            expected_revision=3,
            request_key="new-stale-request",
        )
    assert stale.value.code == "stale_revision"


@pytest.mark.parametrize("deleted", [1, 2])
def test_deleting_committed_line_still_refuses_authoritative_resume(tmp_path, deleted):
    workspace, _ = history(tmp_path)
    directory = workspace / ".agents/records/quickstart"
    events = directory / "events.jsonl"
    projection = (directory / "record.json").read_bytes()
    control = (directory / "control.json").read_bytes()
    lines = events.read_bytes().splitlines(keepends=True)
    del lines[deleted]
    remaining = b"".join(lines)
    events.write_bytes(remaining)
    for _ in range(2):
        with pytest.raises(CourseError) as refused:
            CourseStore.open(workspace, "quickstart")
        assert refused.value.code == "recovery_required"
        assert [item.code for item in refused.value.findings] == ["req-record-store"]
        assert events.read_bytes() == remaining
        assert (directory / "record.json").read_bytes() == projection
        assert (directory / "control.json").read_bytes() == control


def test_corrupting_the_only_complete_start_line_rebuilds_the_initial_record(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(FIXTURE, workspace=workspace, context=HOST_ATTESTED_RC1)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="original-start")
    directory = workspace / ".agents/records/quickstart"
    events = directory / "events.jsonl"
    events.write_bytes(b'{"kind":\n')
    expected = {
        "spec": "1.0",
        "course": None,
        "version": None,
        "snapshot": None,
        "profile": None,
        "contract_revision": None,
        "generation": 0,
        "history": [],
        "project": None,
        "position": None,
        "lessons": {},
        "calls": [],
        "objectives": [],
        "consent": [],
        "declined": [],
    }
    for _ in range(2):
        view = CourseStore.open(workspace, "quickstart").read()
        assert view.revision == 1
        assert view.record == expected
        assert "invalid-event" in [item.code for item in view.findings]
        assert events.read_bytes() == b'{"kind":\n'
        assert json.loads((directory / "record.json").read_bytes()) == expected
    restarted = CourseStore.open(workspace, "quickstart").start(
        expected_revision=1, request_key="new-start"
    )
    assert restarted.revision == 2
    assert restarted.record["generation"] == 1
    assert events.read_bytes().startswith(b'{"kind":\n')
    assert len(events.read_bytes().splitlines()) == 2
