"""Subclass the applicable test suites and provide a fresh `tutr_host` fixture.

The fixture drives the provider under test, not a second implementation of it.
Its probes must observe the runner's actual write path, command dispatch and
file reads. The suite tests specific behaviours; it does not qualify a live
host or independently verify its infrastructure.
"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Protocol

import pytest

from tutr._engine.checks import same_request
from tutr.course import HOST_ATTESTED_01, install_course
from tutr.host import (
    AssessmentModeRequest,
    Binding,
    HostServices,
    ObservationLimits,
    ObservationRequest,
)
from tutr.session import Advance, ChooseProject, RunCheck, Session, Start


class AssessmentHarness(Protocol):
    @property
    def services(self) -> HostServices: ...

    def try_write(self, path: Path) -> bool:
        """Use the runner's usual edit path; return whether the write happened."""
        ...


class CommandHarness(Protocol):
    @property
    def services(self) -> HostServices: ...

    @property
    def command_runs(self) -> int: ...

    @property
    def fallback_runs(self) -> int: ...

    def set_command_approval(self, approved: bool) -> None: ...


class ObservationHarness(Protocol):
    @property
    def services(self) -> HostServices: ...

    @property
    def reads(self) -> Mapping[Path, int]:
        """Return cumulative content bytes read, keyed by actual resolved path."""
        ...


def _binding(operation: str, *, revision: int, occurrence: str) -> Binding:
    return Binding(
        course="host-conformance",
        snapshot="sha256:" + "1" * 64,
        generation=1,
        lesson="finish",
        operation=operation,
        target="explain-back" if operation == "assessment" else "observe-files",
        revision=revision,
        occurrence=occurrence,
        context=HOST_ATTESTED_01,
    )


class AssessmentControlsTests:
    def test_assessment_locks_writes_and_leave_is_idempotent(
        self, tutr_host: AssessmentHarness, tmp_path: Path
    ) -> None:
        controls = tutr_host.services.assessment_controls
        assert controls is not None, "Select this suite only for assessment providers"
        path = tmp_path / "learner.txt"
        assert tutr_host.try_write(path), (
            "Assessments must start with a writable project"
        )
        path.write_text("learner work", encoding="utf-8")
        enter = AssessmentModeRequest(
            _binding("assessment", revision=1, occurrence="enter"),
            str(tmp_path),
            "enter",
        )
        entered = controls.assessment_mode(enter)
        assert same_request(entered.request, enter), "Assessment request echo differs"
        assert entered.editing_disabled is True
        assertion = replace(
            enter,
            mode="assert",
            binding=replace(enter.binding, revision=2, occurrence="assert"),
        )
        asserted = controls.assessment_mode(assertion)
        assert same_request(asserted.request, assertion), (
            "Assessment request echo differs"
        )
        assert asserted.editing_disabled is True and asserted.continuous is True
        assert not tutr_host.try_write(path)
        assert path.read_text(encoding="utf-8") == "learner work"
        leave = replace(assertion, mode="leave")
        for occurrence in ("first-leave", "second-leave"):
            attempt = replace(
                leave, binding=replace(leave.binding, occurrence=occurrence)
            )
            result = controls.assessment_mode(attempt)
            assert same_request(result.request, attempt), (
                "Assessment request echo differs"
            )
            assert result.editing_disabled is False
            assert tutr_host.try_write(path)

    @pytest.mark.parametrize("other_context", [False, True])
    def test_stale_leave_cannot_unlock_active_assessment(
        self, tutr_host: AssessmentHarness, tmp_path: Path, other_context: bool
    ) -> None:
        controls = tutr_host.services.assessment_controls
        assert controls is not None, "Select this suite only for assessment providers"
        path = tmp_path / "learner.txt"
        path.write_text("learner work", encoding="utf-8")
        old = _binding("assessment", revision=3, occurrence="first-enter")
        new = replace(
            old,
            lesson="other-lesson" if other_context else old.lesson,
            revision=6,
            occurrence="new-enter",
        )
        project = str(tmp_path)
        assert controls.assessment_mode(
            AssessmentModeRequest(old, project, "enter")
        ).editing_disabled
        controls.assessment_mode(
            AssessmentModeRequest(
                replace(old, revision=4, occurrence="first-leave"), project, "leave"
            )
        )
        assert controls.assessment_mode(
            AssessmentModeRequest(new, project, "enter")
        ).editing_disabled
        # The other-context leave is deliberately newer than the active revision.
        stale = replace(
            old, revision=7 if other_context else 5, occurrence="stale-leave"
        )
        controls.assessment_mode(AssessmentModeRequest(stale, project, "leave"))
        assert not tutr_host.try_write(path)
        assert path.read_text(encoding="utf-8") == "learner work"


def _command_session(workspace: Path, host: HostServices) -> Session:
    source = workspace / "source" / "host-conformance"
    lesson = source / "finish"
    (lesson / "tutor").mkdir(parents=True)
    (workspace / "project").mkdir()
    (source / "COURSE.md").write_text(
        '---\nspec: "0.1"\nname: host-conformance\ndescription: Test host checks.\n'
        "version: 1.0.0\nproject: [own]\n---\n\n# Host conformance\n\n"
        "## Outcome\n\nTest host checks.\n\n## Lessons\n\n"
        "1. [Finish](finish/LESSON.md)\n",
        encoding="utf-8",
    )
    (lesson / "LESSON.md").write_text(
        "---\ntitle: Finish\nstage: demonstrate\nchecks:\n- id: test-command\n"
        '  run: "true"\n  verify: The command succeeds.\n  network: false\n'
        "---\n\n## Goal\n\nTest the command provider.\n\n## Explain back\n\n"
        "Explain what the command did.\n",
        encoding="utf-8",
    )
    (lesson / "tutor/rubric.md").write_text(
        "---\npass: 1 of 1\n---\n- Describes the command.\n", encoding="utf-8"
    )
    install_course(source, workspace=workspace)
    session = Session.open(workspace, "host-conformance", host)
    actions = (
        Start(),
        ChooseProject("own", destination="project"),
        Advance(),
        Advance(),
    )
    for index, action in enumerate(actions):
        session.apply(
            action,
            expected_revision=session.view().revision,
            request_key=f"setup-{index}",
        )
    position = session.view().position
    assert position is not None and position.step == "check"
    return session


class CommandProviderTests:
    @pytest.mark.parametrize(
        "case", ["decline", "missing-executor", "missing-permissions"]
    )
    def test_command_refusal_has_no_undisclosed_fallback(
        self, tutr_host: CommandHarness, tmp_path: Path, case: str
    ) -> None:
        host = tutr_host.services
        assert host.commands is not None and host.command_permissions is not None
        assert host.evidence is not None, "Install a traceable fallback reporter"
        tutr_host.set_command_approval(case != "decline")
        if case == "missing-executor":
            host = replace(host, commands=None)
        elif case == "missing-permissions":
            host = replace(host, command_permissions=None)
        session = _command_session(tmp_path, host)
        view = session.apply(
            RunCheck("test-command"),
            expected_revision=session.view().revision,
            request_key="refused",
        )
        assert view.checks[-1].result == "not-run" and view.checks[-1].evidence is None
        assert tutr_host.command_runs == 0 and tutr_host.fallback_runs == 0

    def test_committed_command_retry_does_not_dispatch_again(
        self, tutr_host: CommandHarness, tmp_path: Path
    ) -> None:
        host = tutr_host.services
        assert host.commands is not None and host.command_permissions is not None
        tutr_host.set_command_approval(True)
        session = _command_session(tmp_path, host)
        revision = session.view().revision
        action = RunCheck("test-command")
        committed = session.apply(action, expected_revision=revision, request_key="run")
        assert committed.checks[-1].result == "pass"
        assert committed.checks[-1].evidence == "checked"
        session = Session.open(tmp_path, "host-conformance", host)
        replay = session.apply(action, expected_revision=revision, request_key="run")
        assert (
            replay.revision == committed.revision and replay.checks == committed.checks
        )
        assert tutr_host.command_runs == 1 and tutr_host.fallback_runs == 0


class ObservationProviderTests:
    @pytest.mark.parametrize("case", ["scope", "count", "per-file", "total", "symlink"])
    def test_observation_never_reads_outside_scope_or_budget(
        self, tutr_host: ObservationHarness, tmp_path: Path, case: str
    ) -> None:
        observer = tutr_host.services.observations
        assert observer is not None, "Select this suite only for native observers"
        assert (
            observer.capabilities.scope_contained
            and observer.capabilities.bounded_reads
        )
        project = tmp_path / "project"
        target = project / "target"
        target.mkdir(parents=True)
        files = {target / "a.txt", target / "b.txt"}
        for path in files:
            path.write_bytes(b"ok")
        (project / "outside.txt").write_bytes(b"no")
        hidden = target / "excluded.txt"
        hidden.write_bytes(b"excluded")
        if case == "symlink":
            (target / "z-link").symlink_to(project / "outside.txt")
        limits = ObservationLimits(
            max_files={"count": 1, "symlink": 3}.get(case, 2),
            max_file_bytes=1 if case == "per-file" else 2,
            max_total_bytes={"total": 3, "symlink": 6}.get(case, 4),
        )
        request = ObservationRequest(
            binding=_binding("observe", revision=1, occurrence=case),
            project=str(project),
            scope=("target",),
            targets=(str(target),),
            verify="All selected files contain ok.",
            capabilities=observer.capabilities,
            limits=limits,
            excluded=(str(hidden),),
        )
        result = observer.observe(request)
        assert same_request(result.request, request), "Observation request echo differs"
        reads = tutr_host.reads
        assert set(reads) <= files, "Observer read outside the declared scope"
        assert len(reads) <= limits.max_files
        assert all(0 <= size <= limits.max_file_bytes for size in reads.values())
        assert sum(reads.values()) <= limits.max_total_bytes
        if case == "scope":
            assert reads == dict.fromkeys(files, 2) and result.result == "pass"
        else:
            assert result.result in {"error", "not-run"}, "Incomplete work cannot grade"
