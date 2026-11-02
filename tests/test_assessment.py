"""Public assessment contracts and native observation behaviour."""

import shutil
from pathlib import Path

import pytest
import test_assessment_behaviour as assessment
import test_session_lifecycle as lifecycle

from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import (
    AssessmentModeReport,
    GateReport,
    HostServices,
    ObservationCapabilities,
    ObservationResult,
)
from tutr.session import Advance, ChooseProject, Revise, RunCheck, Session, Skip, Start

lifecycle_setup = lifecycle.setup
native_assessment = assessment.native


def test_public_session_dispatches_saved_work(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = tmp_path / "quickstart"
    shutil.copytree(Path(__file__).parent / "fixtures/tutr/quickstart", source)
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    (workspace / "agent.py").write_text("agent = object()")
    reads = []

    class Host:
        capabilities = ObservationCapabilities(True, True)

        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

        def observe(self, request):
            reads.extend(request.targets)
            content = Path(request.targets[0]).read_text()
            return ObservationResult(
                request, "pass" if "agent =" in content else "fail"
            )

    host = Host()
    session = Session.open(
        workspace, "quickstart", HostServices(learner_input=host, observations=host)
    )

    def act(action):
        revision = session.view().revision
        return session.apply(
            action, expected_revision=revision, request_key=f"step-{revision}"
        )

    act(Start())
    act(ChooseProject("own"))
    act(Advance())
    act(Skip())
    act(Advance())
    act(Advance())
    act(Advance())
    result = act(RunCheck("agent-runs"))
    assert reads == [str(workspace / "agent.py")]
    assert result.checks[0].result == "pass"
    assert result.checks[0].evidence == "observed"


def test_stale_entry_releases_controls_after_confirmed_inactive_transition(
    lifecycle_setup,
):
    workspace, host, journey = lifecycle_setup
    journey.finish_review()
    modes = []

    def control(request):
        modes.append(request.mode)
        if request.mode == "enter":
            other = Session.open(workspace, "quickstart", host.services())
            revision = other.view().revision
            other.apply(
                Revise(), expected_revision=revision, request_key="concurrent-revise"
            )
        return AssessmentModeReport(request, request.mode != "leave", True)

    host.assessment_mode = control
    with pytest.raises(CourseError) as stale:
        journey.do(Advance())
    assert stale.value.code == "stale_revision"
    assert journey.session.view().position.step == "build"
    assert modes == ["enter", "leave"]


def test_uncertain_departure_can_release_on_explicit_retry_after_reopen(
    lifecycle_setup, monkeypatch
):
    workspace, host, journey = lifecycle_setup
    journey.finish_review()
    journey.do(Advance())
    revision = journey.session.view().revision
    original = journey.session._store.append
    modes = []

    def control(request):
        modes.append(request.mode)
        return AssessmentModeReport(request, request.mode != "leave", True)

    host.assessment_mode = control

    def uncertain(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("publication outcome uncertain")

    monkeypatch.setattr(journey.session._store, "append", uncertain)
    with pytest.raises(OSError):
        journey.session.apply(
            Revise(), expected_revision=revision, request_key="uncertain-revise"
        )
    assert "leave" not in modes
    resumed = Session.open(workspace, "quickstart", host.services())
    result = resumed.apply(
        Revise(), expected_revision=revision, request_key="uncertain-revise"
    )
    assert result.position.step == "build"
    assert modes[-1] == "leave"


def test_uncertain_entry_keeps_controls_for_authoritatively_committed_assessment(
    lifecycle_setup, monkeypatch
):
    _, host, journey = lifecycle_setup
    journey.finish_review()
    original = journey.session._store.append
    modes = []

    def control(request):
        modes.append(request.mode)
        return AssessmentModeReport(request, request.mode != "leave", True)

    host.assessment_mode = control

    def uncertain(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("publication outcome uncertain")

    monkeypatch.setattr(journey.session._store, "append", uncertain)
    with pytest.raises(OSError):
        journey.do(Advance())
    assert journey.session.view().position.step == "explain-back"
    assert "leave" not in modes


def test_native_revision_fence_keeps_concurrent_reentry_disabled(lifecycle_setup):
    workspace, host, journey = lifecycle_setup
    state = {"disabled": False, "entry_revision": -1, "reenter": True}

    def control(request):
        if request.mode == "enter":
            state["disabled"] = True
            state["entry_revision"] = request.binding.revision
        if request.mode == "leave":
            if state["reenter"]:
                state["reenter"] = False
                concurrent = Session.open(workspace, "quickstart", host.services())
                for index in range(4):
                    concurrent.apply(
                        Advance(),
                        expected_revision=concurrent.view().revision,
                        request_key=f"concurrent-entry-{index}",
                    )
            # The native provider serialises this update against newer entries.
            if request.binding.revision >= state["entry_revision"]:
                state["disabled"] = False
        return AssessmentModeReport(request, state["disabled"], True)

    def runner_write(path, value):
        if state["disabled"]:
            raise PermissionError("Native runner editing remains disabled")
        path.write_text(value)

    host.assessment_mode = control
    journey.finish_review()
    journey.do(Advance())
    with pytest.raises(CourseError) as stale_leave:
        journey.do(Revise())
    assert stale_leave.value.code in {"host_error", "stale_revision"}
    assert journey.session.view().position.step == "explain-back"
    with pytest.raises(PermissionError):
        runner_write(workspace / "blocked.py", "runner edit")
    assert not (workspace / "blocked.py").exists()


@pytest.mark.parametrize("change", ["cancel", "project", "scope", "source"])
def test_capability_callback_changes_refuse_before_native_observation(
    native_assessment, change
):
    workspace, _, installed, project, host, journey = native_assessment
    assessment.reach_check(journey)
    before = journey.session.view()
    saved_events = lifecycle.events(workspace)
    dispatches, reads = [], []

    class ChangingObserver:
        def __init__(self):
            self.capability_reads = 0

        @property
        def capabilities(self):
            self.capability_reads += 1
            if self.capability_reads == 2:
                if change == "cancel":
                    Session.open(workspace, "quickstart", host.services())
                elif change == "project":
                    moved = project.with_name("moved project")
                    project.rename(moved)
                    project.symlink_to(moved, target_is_directory=True)
                elif change == "scope":
                    target = project / "agent.py"
                    target.rename(project / "original.py")
                    target.symlink_to(project / "original.py")
                else:
                    lesson = installed.snapshot / "learn/finish/LESSON.md"
                    lesson.write_text(
                        lesson.read_text() + "\nChanged retained source.\n"
                    )
            return ObservationCapabilities(True, True)

        def observe(self, request):
            dispatches.append(request)
            reads.append(Path(request.targets[0]).read_text())
            return ObservationResult(request, "pass")

    observer = ChangingObserver()
    journey.session = Session.open(
        workspace, "quickstart", host.services(observations=observer)
    )
    with pytest.raises(CourseError) as refused:
        journey.session.apply(
            RunCheck("agent-readable"),
            expected_revision=before.revision,
            request_key="changed-before-observation",
        )
    assert dispatches == []
    assert reads == []
    assert lifecycle.events(workspace) == saved_events
    assert observer.capability_reads == 2
    assert refused.value.code == (
        "recovery_required" if change in {"project", "source"} else "invalid_admission"
    )
