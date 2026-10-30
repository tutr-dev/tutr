"""Durable storage is exercised through its session-engine seam."""

import json
from pathlib import Path

import pytest

from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_RC1, CourseError, install_course

FIXTURE = (
    Path(__file__).parent / "fixtures/contracts/host-attested-rc1/examples/minimal"
)


def installed(tmp_path, *, calls=False):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = FIXTURE
    if calls:
        import shutil

        source = tmp_path / "minimal"
        shutil.copytree(FIXTURE, source)
        lesson = source / "finish/LESSON.md"
        lesson.write_text(
            lesson.read_text().replace(
                "id: finish",
                "id: finish\ncalls:\n- id: choose-example\n  ask: Which example?",
            )
        )
    install_course(source, workspace=workspace, context=HOST_ATTESTED_RC1)
    return workspace


def test_start_is_durable_and_projection_is_derived(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    assert store.read().record["generation"] == 0
    first = store.start(expected_revision=0, request_key="start")
    assert first.revision == 1
    assert first.record["profile"] == "host-attested"
    assert first.record["contract_revision"] == "host-attested-rc1"
    assert first.record["generation"] == 1
    record = workspace / ".agents/records/minimal/record.json"
    record.write_text("{}")
    resumed = CourseStore.open(workspace, "minimal").read()
    assert resumed.record == first.record
    assert "record-rebuilt" in [finding.code for finding in resumed.findings]
    assert store.start(expected_revision=0, request_key="start").event == first.event
    assert store.read().revision == 1


def test_partial_tail_preserved_and_historical_damage_reported(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    events = workspace / ".agents/records/minimal/events.jsonl"
    committed = events.read_bytes()
    events.write_bytes(committed + b'{"kind":')
    resumed = CourseStore.open(workspace, "minimal").read()
    assert resumed.record["generation"] == 1
    assert events.read_bytes() == committed
    assert events.with_name("events.partial").read_bytes() == b'{"kind":'
    assert "interrupted-write" in [finding.code for finding in resumed.findings]
    events.write_bytes(committed + b"bad\n")
    for _ in range(2):
        view = CourseStore.open(workspace, "minimal").read()
        assert "invalid-event" in [finding.code for finding in view.findings]
        assert events.read_bytes() == committed + b"bad\n"


def test_missing_history_preserves_orphan_and_refuses(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    directory = workspace / ".agents/records/minimal"
    previous = (directory / "record.json").read_bytes()
    (directory / "events.jsonl").unlink()
    with pytest.raises(CourseError) as refusal:
        CourseStore.open(workspace, "minimal")
    assert refusal.value.code == "recovery_required"
    assert (directory / "record.orphaned.json").read_bytes() == previous


def test_revisions_retries_and_private_fields(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    started = store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    assert started.revision == 2
    with pytest.raises(CourseError) as stale:
        store.append(
            {"kind": "hint-given", "lesson": "finish"},
            expected_revision=1,
            request_key="hint",
        )
    assert stale.value.code == "stale_revision"
    with pytest.raises(CourseError) as conflict:
        store.append(
            {"kind": "hint-given", "lesson": "finish"},
            expected_revision=2,
            request_key="lesson",
        )
    assert conflict.value.code == "request_conflict"
    for field in ("answer", "answer_hash", "conversation", "passed", "objectives"):
        with pytest.raises(CourseError) as private:
            store.append(
                {"kind": "hint-given", "lesson": "finish", field: "secret"},
                expected_revision=2,
                request_key="private",
            )
        assert private.value.code == "invalid_action"
    assert store.read().revision == 2
    payload = (workspace / ".agents/records/minimal/events.jsonl").read_text()
    assert "secret" not in payload
    assert all(isinstance(json.loads(line), dict) for line in payload.splitlines())


def test_admission_is_durable_single_use_and_restart_cancels_unfinished(tmp_path):
    workspace = installed(tmp_path, calls=True)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "call-put", "lesson": "finish", "call": "choose-example"},
        expected_revision=2,
        request_key="put",
    )
    admission = store.admit(
        "call", lesson="finish", target="choose-example", expected_revision=3
    )
    other = CourseStore.open(workspace, "minimal")
    result = other.submit(admission, {"by": "learner"}, request_key="decision")
    assert result.record["calls"][0]["provenance"] == "host-attested"
    assert (
        other.submit(admission, {"by": "learner"}, request_key="decision").event
        == result.event
    )
    with pytest.raises(CourseError) as conflict:
        other.submit(admission, {"by": "tutor"}, request_key="decision")
    assert conflict.value.code == "request_conflict"
    with pytest.raises(CourseError) as consumed:
        other.submit(admission, {"by": "learner"}, request_key="new-decision")
    assert consumed.value.code == "invalid_admission"
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=4,
        request_key="explain-step",
    )
    pending = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=5
    )
    CourseStore.open(workspace, "minimal").resume()
    with pytest.raises(CourseError) as cancelled:
        store.submit(pending, {"met": 1, "of": 1}, request_key="judgement")
    assert cancelled.value.code == "invalid_admission"
    assert store.read().revision == 5


def test_explicit_upgrade_archives_profile_and_rejects_old_admission(tmp_path):
    import shutil

    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    first = store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=2,
        request_key="step",
    )
    old = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=3
    )
    target = tmp_path / "minimal"
    shutil.copytree(FIXTURE, target)
    course_file = target / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace("version: 1.0.0", "version: 1.1.0")
    )
    upgraded = store.upgrade(
        target, context=HOST_ATTESTED_RC1, expected_revision=3, request_key="upgrade"
    )
    assert upgraded.record["generation"] == 2
    assert upgraded.record["history"][0]["snapshot"] == first.record["snapshot"]
    assert upgraded.record["history"][0]["profile"] == "host-attested"
    assert upgraded.record["history"][0]["contract_revision"] == "host-attested-rc1"
    assert upgraded.record["position"] is None
    assert upgraded.record["lessons"] == {}
    back = store.upgrade(
        FIXTURE, context=HOST_ATTESTED_RC1, expected_revision=4, request_key="back"
    )
    assert back.record["generation"] == 3
    assert [item["generation"] for item in back.record["history"]] == [1, 2]
    with pytest.raises(CourseError) as stale:
        store.submit(old, {"met": 1, "of": 1}, request_key="late")
    assert stale.value.code == "invalid_admission"


@pytest.mark.parametrize(
    "ownership", ["learner", "tutor", "unverified", "missing", "skip"]
)
def test_profile_aware_completion_derives_objectives(tmp_path, ownership):
    source = (
        Path(__file__).parent
        / "fixtures/contracts/host-attested-rc1/examples/quickstart"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_RC1)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")

    def put(event, key):
        return store.append(
            event, expected_revision=store.read().revision, request_key=key
        )

    put({"kind": "project-chosen", "project": {"kind": "own", "path": "."}}, "project")
    put({"kind": "lesson-started", "lesson": "finish"}, "lesson")
    put({"kind": "call-put", "lesson": "finish", "call": "choose-check"}, "put")
    if ownership == "learner":
        admission = store.admit(
            "call",
            lesson="finish",
            target="choose-check",
            expected_revision=store.read().revision,
        )
        store.submit(admission, {"by": "learner"}, request_key="call")
    elif ownership in {"tutor", "unverified"}:
        event = {
            "kind": "call-decided",
            "lesson": "finish",
            "call": "choose-check",
            "by": "tutor" if ownership == "tutor" else "learner",
        }
        if ownership == "unverified":
            event["provenance"] = "unverified"
        put(event, "call")
    admission = store.admit(
        "check",
        lesson="finish",
        target="final-check",
        expected_revision=store.read().revision,
    )
    store.submit(
        admission, {"result": "pass", "evidence": "checked"}, request_key="check"
    )
    put({"kind": "step-entered", "lesson": "finish", "step": "explain-back"}, "step")
    admission = store.admit(
        "explain",
        lesson="finish",
        target="explain-back",
        expected_revision=store.read().revision,
    )
    store.submit(admission, {"met": 2, "of": 3}, request_key="explain")
    result = put(
        {
            "kind": "lesson-skipped" if ownership == "skip" else "lesson-completed",
            "lesson": "finish",
        },
        "complete",
    )
    assert result.record["lessons"]["finish"]["status"] == (
        "skipped" if ownership == "skip" else "passed"
    )
    assert [item["id"] for item in result.record["objectives"]] == (
        ["agent-passes", "agent-explained"] if ownership == "learner" else []
    )
    assert result.record["profile"] == "host-attested"
    assert CourseStore.open(workspace, "quickstart").read().record == result.record


@pytest.mark.parametrize(
    "outcome",
    [
        {"met": "private answer", "of": 1},
        {"met": True, "of": 1},
        {"met": 2, "of": 1},
        {"met": 1, "of": 1, "answer_hash": "secret"},
    ],
)
def test_invalid_judgements_never_reach_admission_evidence(tmp_path, outcome):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=2,
        request_key="step",
    )
    admission = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=3
    )
    authority = workspace / ".agents/records/minimal/admissions.json"
    before = authority.read_bytes()
    with pytest.raises(CourseError) as error:
        store.submit(admission, outcome, request_key="invalid")
    assert error.value.code == "invalid_action"
    assert authority.read_bytes() == before
    assert store.read().revision == 3


def test_latest_failed_judgement_and_denied_check_do_not_pass(tmp_path):
    source = (
        Path(__file__).parent
        / "fixtures/contracts/host-attested-rc1/examples/quickstart"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_RC1)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    for index, result in enumerate(["not-run", "error", "fail", "pass"]):
        admission = store.admit(
            "check",
            lesson="finish",
            target="final-check",
            expected_revision=store.read().revision,
        )
        outcome = {"result": result}
        if result in {"pass", "fail"}:
            outcome["evidence"] = "checked"
        view = store.submit(admission, outcome, request_key=f"check-{index}")
        assert view.record["lessons"]["finish"]["checks"]["final-check"] == {
            "last": result,
            "runs": max(0, index - 1),
        }
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=6,
        request_key="step",
    )
    for index, met in enumerate([3, 1]):
        admission = store.admit(
            "explain",
            lesson="finish",
            target="explain-back",
            expected_revision=store.read().revision,
        )
        store.submit(admission, {"met": met, "of": 3}, request_key=f"explain-{index}")
    with pytest.raises(CourseError) as error:
        store.append(
            {"kind": "lesson-completed", "lesson": "finish"},
            expected_revision=9,
            request_key="completion",
        )
    assert error.value.code == "invalid_action"
    assert store.read().record["lessons"]["finish"]["explain"] == {
        "met": 1,
        "of": 3,
        "passed": False,
    }


@pytest.mark.parametrize("damage", ["duplicate", "wrong-type", "oversize", "utf8"])
def test_damaged_historical_line_is_retained_and_later_events_still_apply(
    tmp_path, damage
):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "hint-given", "lesson": "finish"},
        expected_revision=2,
        request_key="hint",
    )
    events = workspace / ".agents/records/minimal/events.jsonl"
    lines = events.read_bytes().splitlines(keepends=True)
    if damage == "duplicate":
        lines[1] = b'{"kind":"a","kind":"b","at":"2026-10-30T12:00:00Z"}\n'
    elif damage == "wrong-type":
        line = json.loads(lines[1])
        line["generation"] = True
        lines[1] = json.dumps(line).encode() + b"\n"
    elif damage == "oversize":
        lines[1] = b" " * 4097 + b"\n"
    else:
        lines[1] = b"\xff\n"
    corrupted = b"".join(lines)
    events.write_bytes(corrupted)
    for _ in range(2):
        result = CourseStore.open(workspace, "minimal").read()
        assert result.record["generation"] == 1
        assert result.record["lessons"] == {}
        assert "invalid-event" in [item.code for item in result.findings]
        assert events.read_bytes() == corrupted


def test_consent_survives_upgrade_and_duplicate_decline_is_not_repeated(tmp_path):
    import shutil

    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    for index, event in enumerate(
        [
            {"kind": "consent-changed", "destination": "z.example", "state": "granted"},
            {"kind": "consent-changed", "destination": "a.example", "state": "granted"},
            {
                "kind": "consent-changed",
                "destination": "z.example",
                "state": "withdrawn",
            },
            {
                "kind": "consent-changed",
                "destination": "a.example",
                "state": "declined",
                "hook": "rating",
                "lesson": "finish",
            },
            {
                "kind": "consent-changed",
                "destination": "a.example",
                "state": "declined",
                "hook": "rating",
                "lesson": "finish",
            },
        ]
    ):
        store.append(event, expected_revision=index + 1, request_key=f"consent-{index}")
    before = store.read().record
    assert before["consent"] == [
        {"destination": "a.example", "state": "granted"},
        {"destination": "z.example", "state": "withdrawn"},
    ]
    assert before["declined"] == [
        {"destination": "a.example", "hook": "rating", "lesson": "finish"}
    ]
    target = tmp_path / "minimal"
    shutil.copytree(FIXTURE, target)
    path = target / "COURSE.md"
    path.write_text(path.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    result = store.upgrade(
        target, context=HOST_ATTESTED_RC1, expected_revision=6, request_key="upgrade"
    )
    assert result.record["consent"] == before["consent"]
    assert result.record["declined"] == before["declined"]
    assert "consent" not in result.record["history"][0]


def test_missing_original_authority_and_profile_mismatch_preserve_projection(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    start = store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=2,
        request_key="step",
    )
    admission = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=3
    )
    store.submit(admission, {"met": 2, "of": 2}, request_key="explain")
    directory = workspace / ".agents/records/minimal"
    original = (directory / "record.json").read_bytes()
    authority = (directory / "admissions.json").read_bytes()
    (directory / "admissions.json").unlink()
    with pytest.raises(CourseError) as missing:
        CourseStore.open(workspace, "minimal")
    assert missing.value.code == "recovery_required"
    assert (directory / "record.json").read_bytes() == original
    (directory / "admissions.json").write_bytes(authority)
    provenance = (
        workspace
        / ".agents/course-installations"
        / start.record["snapshot"][7:]
        / "minimal.json"
    )
    value = json.loads(provenance.read_bytes())
    value["profile"] = "protected"
    provenance.write_text(json.dumps(value))
    with pytest.raises(CourseError) as mismatch:
        CourseStore.open(workspace, "minimal")
    assert mismatch.value.findings[0].code == "req-record-replay-data"
    assert (directory / "record.json").read_bytes() == original


@pytest.mark.parametrize("receipt", ["ignored", {"occurrence": []}, None, 3])
def test_ignored_receipt_fields_do_not_trigger_authority_lookup(tmp_path, receipt):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    before = store.start(expected_revision=0, request_key="start").record
    path = workspace / ".agents/records/minimal/events.jsonl"
    for kind in ["future-kind", "project-chosen"]:
        event = {"kind": kind, "at": "2026-10-30T12:00:00Z", "receipt": receipt}
        if kind == "project-chosen":
            event["project"] = {"kind": "own", "path": "."}
        with path.open("ab") as output:
            output.write(json.dumps(event).encode() + b"\n")
    view = CourseStore.open(workspace, "minimal").read()
    assert view.record["generation"] == before["generation"]
    assert view.record["project"] == {"kind": "own", "path": "."}
    assert view.record["calls"] == []
    assert view.record["objectives"] == []


@pytest.mark.parametrize("generation", [3, "damaged", [], None, True])
def test_projection_never_overrides_complete_history(tmp_path, generation):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    original = store.start(expected_revision=0, request_key="start").record
    path = workspace / ".agents/records/minimal/record.json"
    changed = dict(original, generation=generation)
    path.write_text(json.dumps(changed))
    view = CourseStore.open(workspace, "minimal").read()
    assert view.record == original
    assert json.loads(path.read_bytes()) == original


@pytest.mark.parametrize("terminated", [True, False])
@pytest.mark.parametrize(
    "kind,result",
    [
        ("check-run", "error"),
        ("check-run", "not-run"),
        ("call-decided", "tutor"),
        ("call-decided", "unverified"),
    ],
)
def test_current_segment_rejects_admission_for_non_evidence_lines(
    tmp_path, kind, result, terminated
):
    workspace = installed(tmp_path, calls=True)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    started = store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    event = {
        "kind": kind,
        "at": "2026-10-30T12:00:00Z",
        "lesson": "finish",
        "snapshot": started.record["snapshot"],
        "generation": 1,
        "admission": {
            "occurrence": "a" * 32,
            "operation": "check" if kind == "check-run" else "call",
        },
    }
    if kind == "check-run":
        event.update(check="undeclared", result=result)
    else:
        store.append(
            {"kind": "call-put", "lesson": "finish", "call": "choose-example"},
            expected_revision=2,
            request_key="put",
        )
        event.update(
            call="choose-example", by="tutor" if result == "tutor" else "learner"
        )
        if result == "unverified":
            event["provenance"] = "unverified"
    before = store.read().record
    path = workspace / ".agents/records/minimal/events.jsonl"
    with path.open("ab") as output:
        output.write(json.dumps(event).encode() + (b"\n" if terminated else b""))
    view = CourseStore.open(workspace, "minimal").read()
    assert view.record == before
    if terminated:
        assert "invalid-event" in [item.code for item in view.findings]
        assert path.read_bytes().endswith(json.dumps(event).encode() + b"\n")
    else:
        assert "interrupted-write" in [item.code for item in view.findings]
        assert (
            path.with_name("events.partial").read_bytes() == json.dumps(event).encode()
        )


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("terminated", [True, False])
def test_nonfinite_json_is_damage_or_preserved_partial(tmp_path, constant, terminated):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    before = store.start(expected_revision=0, request_key="start").record
    path = workspace / ".agents/records/minimal/events.jsonl"
    original = path.read_bytes()
    line = (
        '{"kind":"future-kind","at":"2026-10-30T12:00:00Z","ignored":' + constant + "}"
    ).encode()
    path.write_bytes(original + line + (b"\n" if terminated else b""))
    view = CourseStore.open(workspace, "minimal").read()
    assert view.record == before
    if terminated:
        assert "invalid-event" in [item.code for item in view.findings]
        assert path.read_bytes() == original + line + b"\n"
    else:
        assert "interrupted-write" in [item.code for item in view.findings]
        assert path.read_bytes() == original
        assert path.with_name("events.partial").read_bytes() == line


def test_retry_returns_original_projection_after_later_progress(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    original = store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    retried = store.start(expected_revision=0, request_key="start")
    assert retried.event == original.event
    assert retried.revision == original.revision
    assert retried.record == original.record
    assert store.read().revision == 2
