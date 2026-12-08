from dataclasses import replace
from pathlib import Path

import pytest

from tutr.conformance.pytest import (
    AssessmentControlsTests,
    CommandProviderTests,
    ObservationProviderTests,
)
from tutr.host import (
    AssessmentModeReport,
    CallReport,
    CheckReport,
    CommandCapabilities,
    CommandGrant,
    CommandResult,
    GateReport,
    HostServices,
    ObservationCapabilities,
    ObservationResult,
)


class ReferenceHost:
    def __init__(self):
        self.approved = False
        self.command_runs = 0
        self.fallback_runs = 0
        self.reads = {}
        self.locks = {}
        self.commands = CommandProvider(self)
        self.observations = ObservationProvider(self)

    @property
    def services(self):
        return HostServices(
            learner_input=self,
            evidence=self,
            command_permissions=self,
            commands=self.commands,
            observations=self.observations,
            assessment_controls=self,
        )

    def set_command_approval(self, approved):
        self.approved = approved

    def authorize_command(self, request):
        return CommandGrant(request, self.approved)

    def report_check(self, request):
        self.fallback_runs += 1
        return CheckReport(request.binding, "not-run")

    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")

    def report_call(self, request):
        return CallReport(request.binding, "learner")

    def assessment_mode(self, request):
        binding = request.binding
        project = request.project
        context = (binding.course, binding.snapshot, binding.generation, binding.lesson)
        active = self.locks.get(project)
        if request.mode == "enter" and (active is None or binding.revision > active[1]):
            self.locks[project] = (context, binding.revision)
        elif (
            request.mode == "leave"
            and active is not None
            and active[0] == context
            and binding.revision >= active[1]
        ):
            self.locks.pop(project)
        active = self.locks.get(project)
        return AssessmentModeReport(
            request, active is not None, active is not None and active[0] == context
        )

    def try_write(self, path):
        if any(path.is_relative_to(root) for root in self.locks):
            return False
        path.write_text("runner write", encoding="utf-8")
        return True


class CommandProvider:
    capabilities = CommandCapabilities(timeout=True, network=True)

    def __init__(self, host):
        self.host = host

    def execute_command(self, request, grant):
        assert grant.granted and grant.request == request and request.run == "true"
        self.host.command_runs += 1
        return CommandResult(request, exit_code=0)


class ObservationProvider:
    follow_symlinks = False
    capabilities = ObservationCapabilities(scope_contained=True, bounded_reads=True)

    def __init__(self, host):
        self.host = host

    def observe(self, request):
        files = []
        for target in request.targets:
            path = Path(target)
            if path.is_symlink() or not path.resolve().is_relative_to(request.project):
                return ObservationResult(request, "error")
            files.extend(sorted(path.iterdir()) if path.is_dir() else [path])
        files = [
            path
            for path in files
            if not any(path.is_relative_to(root) for root in request.excluded)
        ]
        remaining = request.limits.max_total_bytes
        for index, path in enumerate(files):
            if self.follow_symlinks:
                path = path.resolve()
            if (
                index >= request.limits.max_files
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_size > min(remaining, request.limits.max_file_bytes)
            ):
                return ObservationResult(request, "error")
            data = path.read_bytes()
            self.host.reads[path] = len(data)
            remaining -= len(data)
        return ObservationResult(request, "pass")


@pytest.fixture
def tutr_host():
    return ReferenceHost()


class TestAssessment(AssessmentControlsTests):
    pass


class TestCommands(CommandProviderTests):
    pass


class TestObservation(ObservationProviderTests):
    pass


def test_conformance_catches_an_observer_that_follows_out_of_scope_links(
    tutr_host, tmp_path
):
    tutr_host.observations.follow_symlinks = True
    with pytest.raises(
        AssertionError, match="Observer read outside the declared scope"
    ):
        ObservationProviderTests().test_observation_never_reads_outside_scope_or_budget(
            tutr_host, tmp_path, "symlink"
        )
    assert (tmp_path / "project/outside.txt").resolve() in tutr_host.reads


def _boolean_generation(report):
    request = report.request
    assert type(request.binding.generation) is int and request.binding.generation == 1
    binding = replace(request.binding, generation=True)
    return replace(report, request=replace(request, binding=binding))


def test_conformance_rejects_coerced_observation_request_echo(
    tutr_host, tmp_path, monkeypatch
):
    observe = tutr_host.observations.observe
    monkeypatch.setattr(
        tutr_host.observations,
        "observe",
        lambda request: _boolean_generation(observe(request)),
    )
    with pytest.raises(AssertionError, match="Observation request echo differs"):
        ObservationProviderTests().test_observation_never_reads_outside_scope_or_budget(
            tutr_host, tmp_path, "scope"
        )


@pytest.mark.parametrize("mode", ["enter", "assert", "leave"])
def test_conformance_rejects_coerced_assessment_request_echo(
    tutr_host, tmp_path, monkeypatch, mode
):
    assessment_mode = tutr_host.assessment_mode

    def with_malformed_echo(request):
        result = assessment_mode(request)
        return _boolean_generation(result) if request.mode == mode else result

    monkeypatch.setattr(tutr_host, "assessment_mode", with_malformed_echo)
    with pytest.raises(AssertionError, match="Assessment request echo differs"):
        AssessmentControlsTests().test_assessment_locks_writes_and_leave_is_idempotent(
            tutr_host, tmp_path
        )
