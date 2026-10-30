"""Upgrade acceptance through public sessions preserves exact authored targets."""

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import pytest

import tutr.host as host_api
import tutr.session as session_api
from tutr.course import HOST_ATTESTED_01, ContractContext, CourseError, install_course
from tutr.host import CallReport, CheckReport, GateReport, HostServices, JudgementReport
from tutr.session import (
    Advance,
    AnswerCall,
    ChooseProject,
    ExplainBack,
    PutCall,
    Revise,
    RunCheck,
    Session,
    Start,
)
from tutr.upgrade import AcceptUpgrade, UpgradeBase, UpgradeProject, UpgradeTarget

FIXTURE = Path(__file__).parent / "fixtures/tutr/minimal"
PRIVATE_REPLY = "PRIVATE-UPGRADE-REPLY-403982"
PRIVATE_ATTEMPT = "PRIVATE-UPGRADE-ATTEMPT-501783"
PRIVATE_FILE = b"PRIVATE-LEARNER-FILE-702194\n"
PRIVATE_PROMPT = "PRIVATE-TUTOR-PROMPT-839217"
PRIVATE_RUBRIC = "PRIVATE-RUBRIC-159024"
LESSON = """---
title: Explain your choice
stage: demonstrate
calls:
- id: choose
  ask: Which behaviour matters?
checks:
- id: work-ok
  kind: observe
  verify: The saved artifact records the learner's choice
  scope:
  - artifact.txt
objectives:
- id: work-ready
  text: The saved artifact works
  by: work-ok
---

## Goal

Explain one useful choice.

## Build

Build an artifact in the chosen project.

## Explain back

Explain your own choice and one consequence. PRIVATE-TUTOR-PROMPT-839217
"""


def course_source(root, *, copied=False, version="1.0.0"):
    source = root / "minimal"
    shutil.copytree(FIXTURE, source)
    manifest = source / "COURSE.md"
    text = manifest.read_text().replace("version: 1.0.0\n", "")
    if version is not None:
        text = text.replace("license:", f"version: {version}\nlicense:")
    if copied:
        text = text.replace("- own", "- ./project")
        (source / "project").mkdir()
        (source / "project/artifact.txt").write_bytes(b"authored starter\n")
    manifest.write_text(text)
    (source / "finish/LESSON.md").write_text(LESSON)
    rubric = source / "finish/tutor/rubric.md"
    rubric.write_text(
        rubric.read_text().replace("Describes the choice", PRIVATE_RUBRIC)
    )
    return source


def tree(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def identity(source):
    digest = hashlib.sha256(b"tutr-identity-1\n")
    payloads = {
        path: value for path, value in tree(source).items() if value is not None
    }
    for name in sorted(payloads, key=lambda item: item.encode()):
        encoded = name.encode()
        payload = payloads[name].replace(b"\r\n", b"\n")
        digest.update(b"f" + len(encoded).to_bytes(8, "big") + encoded)
        digest.update(len(payload).to_bytes(8, "big") + payload)
    return "sha256:" + digest.hexdigest()


def events(workspace):
    return [
        json.loads(line)
        for line in (workspace / ".agents/records/minimal/events.jsonl")
        .read_text()
        .splitlines()
    ]


def record(workspace):
    return json.loads((workspace / ".agents/records/minimal/record.json").read_text())


def portable(workspace):
    return (workspace / ".agents/courses/minimal/progress.json").read_bytes()


class Host:
    def __init__(self):
        self.upgrade_by = "learner"
        self.gates = []
        self.modes = []
        self.during_upgrade = None
        self.during_check = None
        self.disabled = False

    def services(self):
        values = {"learner_input": self, "evidence": self, "judgement": self}
        if hasattr(host_api, "AssessmentModeReport"):
            values["assessment_controls"] = self
        return HostServices(**values)

    def confirm_gate(self, request):
        self.gates.append(request)
        if request.gate == "upgrade":
            if self.during_upgrade is not None:
                self.during_upgrade(request)
            return GateReport(request.binding, self.upgrade_by)
        return GateReport(request.binding, "learner")

    def report_call(self, request):
        return CallReport(request.binding, "learner")

    def report_check(self, request):
        if self.during_check is not None:
            self.during_check(request)
        return CheckReport(request.binding, "pass", "observed")

    def judge(self, request):
        return JudgementReport(request.binding, 1, 2)

    def assessment_mode(self, request):
        self.modes.append(request)
        self.disabled = request.mode != "leave"
        return host_api.AssessmentModeReport(request, self.disabled, True)


@dataclass
class Case:
    workspace: Path
    source: Path
    target: Path
    project: Path
    host: Host
    session: Session

    def do(self, action, *, key=None):
        revision = self.session.view().revision
        return self.session.apply(
            action, expected_revision=revision, request_key=key or f"step-{revision}"
        )

    def preview(self, source=None):
        return self.session.preview_upgrade(
            source or self.target, expected_revision=self.session.view().revision
        )

    def accept(self, preview, *, key="upgrade"):
        return self.session.apply(
            AcceptUpgrade(preview.base, preview.target),
            expected_revision=preview.base.revision,
            request_key=key,
        )


def make_case(tmp_path, *, copied=False, version="2.0.0"):
    source = course_source(tmp_path / "source", copied=copied)
    target = course_source(tmp_path / "target", copied=copied, version=version)
    (target / "COURSE.md").write_text(
        (target / "COURSE.md").read_text() + "\nChanged authored target.\n"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    host = Host()
    session = Session.open(workspace, "minimal", host.services())
    case = Case(workspace, source, target, workspace / "my project", host, session)
    case.do(Start())
    if not copied:
        case.project.mkdir()
    case.do(ChooseProject("./project" if copied else "own", destination="my project"))
    (case.project / "artifact.txt").write_bytes(PRIVATE_FILE)
    (case.project / "extra.txt").write_bytes(b"another learner file\n")
    case.do(Advance())
    assert (case.session.view().position.lesson, case.session.view().position.step) == (
        "finish",
        "goal",
    )
    return case


def to_check(case):
    case.do(Advance())
    case.do(Advance())
    case.do(PutCall("choose"))
    case.do(AnswerCall("choose", PRIVATE_REPLY))
    case.do(Advance())
    assert case.session.view().position.step == "check"


def to_assessment(case):
    to_check(case)
    case.do(RunCheck("work-ok"))
    case.do(Advance())
    case.do(Advance())
    assert case.session.view().position.step == "explain-back"


def test_upgrade_action_is_exported_beside_session_actions():
    assert session_api.AcceptUpgrade is AcceptUpgrade


@pytest.mark.parametrize("copied", [False, True])
def test_healthy_preview_and_decline_leave_workspace_byte_for_byte_unchanged(
    tmp_path, copied
):
    case = make_case(tmp_path, copied=copied)
    before = tree(case.workspace)
    preview = case.preview()
    assert tree(case.workspace) == before
    case.host.upgrade_by = "declined"
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_action"
    assert tree(case.workspace) == before
    assert case.host.gates[-1].upgrade == preview


def test_preview_and_gate_disclose_exact_bounded_consequences(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    assert preview.base == UpgradeBase(
        "minimal",
        identity(case.source),
        1,
        "host-attested",
        3,
        UpgradeProject("own", "my project"),
    )
    assert preview.target == UpgradeTarget(
        "minimal", identity(case.target), "2.0.0", "local", None, "host-attested"
    )
    assert preview.next_generation == 2
    assert preview.archives_generation == 1
    assert preview.resets == ("position", "lessons", "calls", "objectives")
    assert (
        preview.preserves_project,
        preview.preserves_history,
        preview.preserves_attribution,
        preview.cancels_pending_evidence,
        preview.can_accept,
    ) == (True, True, True, True, True)
    case.accept(preview)
    gate = case.host.gates[-1]
    assert gate.gate == "upgrade"
    assert gate.upgrade == preview
    assert gate.binding.snapshot == preview.base.snapshot
    assert gate.binding.generation == 1
    assert gate.binding.revision == 3
    disclosure = repr(gate) + json.dumps(asdict(gate), default=str)
    for private in (PRIVATE_REPLY, PRIVATE_ATTEMPT, PRIVATE_PROMPT, PRIVATE_RUBRIC):
        assert private not in disclosure
    assert PRIVATE_FILE.decode().strip() not in disclosure


@pytest.mark.parametrize("change", ["mutate", "delete"])
def test_accept_uses_previewed_bytes_after_original_source_changes(tmp_path, change):
    case = make_case(tmp_path)
    preview = case.preview()
    expected = tree(case.target)
    if change == "mutate":
        (case.target / "COURSE.md").write_text("malformed replacement")
    else:
        shutil.rmtree(case.target)
    accepted = case.accept(preview)
    assert accepted.snapshot == preview.target.snapshot
    assert accepted.generation == 2
    resumed = Session.open(case.workspace, "minimal", case.host.services())
    assert resumed.view().snapshot == preview.target.snapshot
    retained = [
        path.parent
        for path in (case.workspace / ".agents").rglob("COURSE.md")
        if path.read_bytes() == expected["COURSE.md"]
    ]
    assert len(retained) == 1
    assert tree(retained[0]) == expected
    assert (case.project / "artifact.txt").read_bytes() == PRIVATE_FILE


@pytest.mark.parametrize("version", [None, "1.0.0", "0.0.1"])
def test_optional_unchanged_or_older_version_never_decides_identity(tmp_path, version):
    case = make_case(tmp_path, version=version)
    preview = case.preview()
    assert preview.target.version == version
    assert preview.target.snapshot != preview.base.snapshot
    accepted = case.accept(preview)
    assert accepted.generation == 2
    assert record(case.workspace)["version"] == version
    assert record(case.workspace)["history"][0]["version"] == "1.0.0"


@pytest.mark.parametrize("copied", [False, True])
def test_accept_archives_credit_and_preserves_project_bytes_and_identity(
    tmp_path, copied
):
    case = make_case(tmp_path, copied=copied)
    to_assessment(case)
    case.do(ExplainBack(PRIVATE_ATTEMPT))
    case.do(Advance())
    old = record(case.workspace)
    assert [item.id for item in case.session.view().progress.objectives] == [
        "work-ready"
    ]
    preview = case.preview()
    result = case.accept(preview)
    current = record(case.workspace)
    assert result.generation == 2
    assert result.progress.objectives == ()
    assert result.progress.passed == ()
    assert current["profile"] == "host-attested"
    assert current["project"] == old["project"]
    assert current["position"] is None
    assert current["lessons"] == {}
    archive = current["history"][0]
    for name in (
        "snapshot",
        "profile",
        "generation",
        "position",
        "lessons",
        "calls",
        "objectives",
    ):
        assert archive[name] == old[name]
    assert (case.project / "artifact.txt").read_bytes() == PRIVATE_FILE
    assert (case.project / "extra.txt").read_bytes() == b"another learner file\n"
    assert (
        len(
            [
                event
                for event in events(case.workspace)
                if event["kind"] == "course-upgraded"
            ]
        )
        == 1
    )
    for path in (case.workspace / ".agents/records").rglob("*"):
        if path.is_file():
            for secret in (
                PRIVATE_REPLY,
                PRIVATE_ATTEMPT,
                PRIVATE_FILE.decode().strip(),
            ):
                assert secret not in path.read_text()
                assert (
                    hashlib.sha256(secret.encode()).hexdigest() not in path.read_text()
                )


def test_fresh_accept_requires_this_sessions_prepared_preview(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    case.session = Session.open(case.workspace, "minimal", case.host.services())
    before = tree(case.workspace)
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_admission"
    assert tree(case.workspace) == before
    assert not any(gate.gate == "upgrade" for gate in case.host.gates)


@pytest.mark.parametrize(
    "part,field,value",
    [
        ("base", "generation", True),
        ("base", "profile", "protected"),
        ("base", "snapshot", "sha256:" + "a" * 64),
        ("base", "project", UpgradeProject("own", "elsewhere")),
        ("target", "snapshot", "sha256:" + "b" * 64),
        ("target", "version", "7.0.0"),
        ("target", "profile", "protected"),
        ("target", "source", "different-local-source"),
    ],
)
def test_forged_typed_preview_identity_never_reaches_gate(tmp_path, part, field, value):
    case = make_case(tmp_path)
    preview = case.preview()
    changed = replace(getattr(preview, part), **{field: value})
    forged = replace(preview, **{part: changed})
    before = tree(case.workspace)
    with pytest.raises(CourseError) as error:
        case.accept(forged)
    assert error.value.code == "invalid_admission"
    assert tree(case.workspace) == before
    assert not any(gate.gate == "upgrade" for gate in case.host.gates)


def test_stale_revision_refuses_before_source_resolution_or_gate(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    case.do(Advance())
    with pytest.raises(CourseError) as error:
        case.session.preview_upgrade(tmp_path / "missing", expected_revision=3)
    assert error.value.code == "stale_revision"
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "stale_revision"
    assert not any(gate.gate == "upgrade" for gate in case.host.gates)


@pytest.mark.parametrize("revision", [True, 3.0, "3"])
def test_expected_revision_has_exact_integer_type(tmp_path, revision):
    case = make_case(tmp_path)
    preview = case.preview()
    with pytest.raises(CourseError) as error:
        case.session.apply(
            AcceptUpgrade(preview.base, preview.target),
            expected_revision=revision,
            request_key="wrong-revision-type",
        )
    assert error.value.code == "stale_revision"


def test_state_change_during_acceptance_gate_cannot_promote_target(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    old_snapshot = case.session.view().snapshot
    case.host.during_upgrade = lambda request: case.do(Advance(), key="during-gate")
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "stale_revision"
    assert Session.open(case.workspace, "minimal").view().snapshot == old_snapshot
    assert not any(
        event["kind"] == "course-upgraded" for event in events(case.workspace)
    )


@pytest.mark.parametrize("kind", ["same", "protected", "project"])
def test_nonaccepting_preview_never_invents_generation_or_authority(tmp_path, kind):
    case = make_case(tmp_path, copied=kind == "project")
    context = None
    source = case.target
    if kind == "same":
        source = case.source
    elif kind == "protected":
        context = ContractContext(profile="protected")
    else:
        manifest = source / "COURSE.md"
        manifest.write_text(manifest.read_text().replace("- ./project", "- own"))
    preview = case.session.preview_upgrade(source, expected_revision=3, context=context)
    assert preview.can_accept is False
    assert preview.findings
    if kind == "same":
        assert preview.next_generation == 1
        assert preview.resets == ()
    before = tree(case.workspace)
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_action"
    assert tree(case.workspace) == before


def test_decline_can_be_followed_by_fresh_explicit_acceptance(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    case.host.upgrade_by = "declined"
    with pytest.raises(CourseError):
        case.accept(preview, key="decline")
    case.host.upgrade_by = "learner"
    assert case.accept(preview, key="accept-later").generation == 2


def test_committed_retry_survives_restart_missing_source_and_later_progress(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    original = case.accept(preview)
    case.do(Advance())
    latest = portable(case.workspace)
    saved = events(case.workspace)
    shutil.rmtree(case.target)
    case.session = Session.open(case.workspace, "minimal")
    retried = case.accept(preview)
    assert retried == original
    assert portable(case.workspace) == latest
    assert events(case.workspace) == saved
    assert case.session.view().revision == len(saved)
    with pytest.raises(CourseError) as error:
        case.accept(replace(preview, target=replace(preview.target, version="9.0.0")))
    assert error.value.code == "request_conflict"


def test_fresh_acceptance_requires_learner_service(tmp_path):
    case = make_case(tmp_path)
    case.session = Session.open(case.workspace, "minimal")
    preview = case.preview()
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "unsupported_capability"
    assert record(case.workspace)["generation"] == 1


def test_active_assessment_requires_explicit_departure_before_fresh_upgrade(tmp_path):
    case = make_case(tmp_path)
    to_assessment(case)
    preview = case.preview()
    before = portable(case.workspace)
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_action"
    assert portable(case.workspace) == before
    assert case.host.disabled is True
    case.do(Revise())
    assert case.host.disabled is False
    assert case.accept(case.preview(), key="after-departure").generation == 2


@pytest.mark.parametrize("return_to_original", [False, True])
def test_pending_evidence_cannot_commit_after_upgrade_away_and_back(
    tmp_path, return_to_original
):
    case = make_case(tmp_path)
    to_check(case)

    def upgrade_during_check(request):
        case.accept(case.preview(), key="while-check-pending")
        if return_to_original:
            case.accept(case.preview(case.source), key="return-to-original")

    case.host.during_check = upgrade_during_check
    with pytest.raises(CourseError) as error:
        case.do(RunCheck("work-ok"), key="late-check")
    assert error.value.code == "invalid_admission"
    latest = Session.open(case.workspace, "minimal").view()
    assert latest.generation == (3 if return_to_original else 2)
    assert latest.progress.objectives == ()
    assert not any(event["kind"] == "check-run" for event in events(case.workspace))


def test_preview_during_pending_check_does_not_cancel_or_write_admission(tmp_path):
    case = make_case(tmp_path)
    to_check(case)
    previews = []

    def preview_only(request):
        before = tree(case.workspace)
        previews.append(case.preview())
        assert tree(case.workspace) == before

    case.host.during_check = preview_only
    outcome = case.do(RunCheck("work-ok"))
    assert outcome.checks[0].result == "pass"
    assert len(previews) == 1
    with pytest.raises(CourseError) as error:
        case.accept(previews[0])
    assert error.value.code == "stale_revision"


def test_old_preview_cannot_accept_after_upgrade_away_and_back(tmp_path):
    case = make_case(tmp_path)
    old_preview = case.preview()
    case.accept(old_preview, key="first-upgrade")
    case.accept(case.preview(case.source), key="back-to-original")
    assert case.session.view().snapshot == old_preview.base.snapshot
    assert case.session.view().generation == 3
    with pytest.raises(CourseError) as error:
        case.accept(old_preview, key="stale-original-preview")
    assert error.value.code == "stale_revision"
    assert len(record(case.workspace)["history"]) == 2


def test_historical_retry_during_assessment_has_no_new_gate_or_control_call(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    original = case.accept(preview)
    case.do(Advance())
    to_assessment(case)
    mode_count = len(case.host.modes)
    gate_count = len(case.host.gates)
    latest = portable(case.workspace)
    retried = case.accept(preview)
    assert retried == original
    assert len(case.host.modes) == mode_count
    assert len(case.host.gates) == gate_count
    assert case.host.disabled is True
    assert portable(case.workspace) == latest
