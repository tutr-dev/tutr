"""Journal limits include the eventual LF and count UTF-8 bytes."""

import json
from pathlib import Path

import pytest

from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_RC1, CourseError, install_course

FIXTURE = (
    Path(__file__).parent / "fixtures/contracts/host-attested-rc1/examples/minimal"
)


def started_course(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(FIXTURE, workspace=workspace, context=HOST_ATTESTED_RC1)
    CourseStore.open(workspace, "minimal").start(
        expected_revision=0, request_key="start"
    )
    expected = {
        "spec": "1.0",
        "course": "minimal",
        "version": "1.0.0",
        "snapshot": installed.course.identity,
        "profile": "host-attested",
        "contract_revision": "host-attested-rc1",
        "generation": 1,
        "history": [],
        "project": None,
        "position": None,
        "lessons": {},
        "calls": [],
        "objectives": [],
        "consent": [],
        "declined": [],
    }
    return workspace, expected


def lesson_body(snapshot, byte_count, character):
    prefix = (
        '{"kind":"lesson-started","at":"2026-10-30T12:00:00Z",'
        f'"lesson":"finish","snapshot":"{snapshot}",'
        '"generation":1,"ignored":"'
    ).encode()
    suffix = b'"}'
    remaining = byte_count - len(prefix) - len(suffix)
    repetitions, padding = divmod(remaining, len(character))
    body = prefix + character * repetitions + b"x" * padding + suffix
    assert len(body) == byte_count
    if len(character) > 1:
        assert len(body.decode("utf-8")) < byte_count
    return body


@pytest.mark.parametrize("character", [b"x", "é".encode()], ids=["ascii", "utf8"])
@pytest.mark.parametrize("byte_count", [4095, 4096])
@pytest.mark.parametrize("terminated", [False, True], ids=["no-lf", "lf"])
def test_external_event_boundary_survives_append_reopen_and_retry(
    tmp_path, character, byte_count, terminated
):
    workspace, expected = started_course(tmp_path)
    directory = workspace / ".agents/records/minimal"
    events = directory / "events.jsonl"
    control = directory / "control.json"
    committed = events.read_bytes()
    original_control = control.read_bytes()
    body = lesson_body(expected["snapshot"], byte_count, character)
    # No private revision or control advance: this models a fresh external append.
    events.write_bytes(committed + body + (b"\n" if terminated else b""))
    assert control.read_bytes() == original_control
    partial = directory / "events.partial"
    previous_partial = b"prior interrupted bytes:\x00\xc3\xa9"
    if byte_count == 4096 and not terminated:
        partial.write_bytes(previous_partial)

    store = CourseStore.open(workspace, "minimal")
    view = store.read()
    accepted = byte_count == 4095
    if accepted:
        expected["position"] = {"lesson": "finish", "step": "goal"}
        expected["lessons"] = {"finish": {"status": "started"}}
    revision = 2 if accepted or terminated else 1
    assert view.record == expected
    assert view.revision == revision
    codes = [item.code for item in view.findings]
    assert codes.count("invalid-event") == int(not accepted and terminated)
    assert codes.count("interrupted-write") == int(not accepted and not terminated)
    assert json.loads(control.read_bytes()) == {
        "revision": revision,
        "line_count": revision,
    }
    if not accepted and not terminated:
        assert events.read_bytes() == committed
        assert partial.read_bytes() == previous_partial + body
    else:
        assert events.read_bytes() == committed + body + (b"\n" if terminated else b"")
        assert not partial.exists()

    action = (
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"}
        if accepted
        else {"kind": "lesson-started", "lesson": "finish"}
    )
    appended = store.append(
        action, expected_revision=revision, request_key="after-boundary"
    )
    expected["position"] = {
        "lesson": "finish",
        "step": "explain-back" if accepted else "goal",
    }
    expected["lessons"] = {"finish": {"status": "started"}}
    assert appended.record == expected
    assert appended.revision == revision + 1
    prefix = committed + (body + b"\n" if accepted or terminated else b"")
    final_bytes = events.read_bytes()
    assert final_bytes.startswith(prefix)
    assert len(final_bytes.splitlines()) == revision + 1
    assert json.loads(control.read_bytes()) == {
        "revision": revision + 1,
        "line_count": revision + 1,
    }

    for _ in range(2):
        reopened = CourseStore.open(workspace, "minimal")
        resumed = reopened.read()
        assert resumed.record == expected
        assert resumed.revision == revision + 1
        codes = [item.code for item in resumed.findings]
        assert codes.count("invalid-event") == int(not accepted and terminated)
        assert "interrupted-write" not in codes
        retried = reopened.append(
            action, expected_revision=revision, request_key="after-boundary"
        )
        assert retried.event == appended.event
        assert retried.record == expected
        assert retried.revision == revision + 1
        assert events.read_bytes() == final_bytes
        if not accepted and not terminated:
            assert partial.read_bytes() == previous_partial + body


def test_committed_maximum_line_without_lf_keeps_its_lesson_after_next_append(tmp_path):
    workspace, expected = started_course(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    directory = workspace / ".agents/records/minimal"
    events = directory / "events.jsonl"
    lines = events.read_bytes().splitlines(keepends=True)
    body = lines[-1].removesuffix(b"\n")
    body += b" " * (4095 - len(body))
    events.write_bytes(lines[0] + body)
    expected["position"] = {"lesson": "finish", "step": "goal"}
    expected["lessons"] = {"finish": {"status": "started"}}
    store = CourseStore.open(workspace, "minimal")
    assert store.read().record == expected
    assert store.read().revision == 2
    appended = store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=2,
        request_key="step",
    )
    expected["position"] = {"lesson": "finish", "step": "explain-back"}
    assert appended.record == expected
    assert events.read_bytes().startswith(lines[0] + body + b"\n")
    assert len(events.read_bytes().splitlines(keepends=True)[1]) == 4096
    resumed = CourseStore.open(workspace, "minimal").read()
    assert resumed.record == expected
    assert resumed.revision == 3
    assert "invalid-event" not in [item.code for item in resumed.findings]
    assert not (directory / "events.partial").exists()


def test_oversize_unterminated_committed_line_refuses_to_reset_history(tmp_path):
    workspace, _ = started_course(tmp_path)
    CourseStore.open(workspace, "minimal").append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    directory = workspace / ".agents/records/minimal"
    events = directory / "events.jsonl"
    lines = events.read_bytes().splitlines(keepends=True)
    body = lines[-1].removesuffix(b"\n")
    body += b" " * (4096 - len(body))
    events.write_bytes(lines[0] + body)
    projection = (directory / "record.json").read_bytes()
    control = (directory / "control.json").read_bytes()
    assert json.loads(control) == {"revision": 2, "line_count": 2}

    for _ in range(2):
        with pytest.raises(CourseError) as refusal:
            CourseStore.open(workspace, "minimal")
        assert refusal.value.code == "recovery_required"
        assert [item.code for item in refusal.value.findings] == ["req-record-store"]
        assert events.read_bytes() == lines[0]
        assert (directory / "events.partial").read_bytes() == body
        assert (directory / "record.json").read_bytes() == projection
        assert (directory / "control.json").read_bytes() == control
