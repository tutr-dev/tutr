"""Public recovery preflights every Git target before repairing derived files."""

import os
import subprocess
from pathlib import Path

import pytest

from tutr.course import CourseError, install_course
from tutr.host import GateReport, HostServices
from tutr.session import ChooseProject, Session, Start

FIXTURE = Path(__file__).parent / "fixtures/tutr/quickstart"


class Learner:
    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")


def selected_session(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project = workspace / "project"
    project.mkdir()
    install_course(FIXTURE, workspace=workspace)
    session = Session.open(
        workspace, "quickstart", HostServices(learner_input=Learner())
    )
    session.apply(Start(), expected_revision=0, request_key="start")
    session.apply(
        ChooseProject("own", "project"), expected_revision=1, request_key="project"
    )
    subprocess.run(["git", "init", "-q", workspace], check=True)
    subprocess.run(["git", "init", "-q", project], check=True)
    return workspace, project


@pytest.mark.parametrize("unsafe", ["exclude-leaf", "info-parent"])
def test_session_recovery_refusal_preserves_every_derived_file_and_outside_bytes(
    tmp_path, unsafe
):
    workspace, project = selected_session(tmp_path)
    canonical = workspace / ".agents/courses/quickstart/progress.json"
    mirror = project / ".agents/courses/quickstart/progress.json"
    record = workspace / ".agents/records/quickstart/record.json"
    journal = workspace / ".agents/records/quickstart/events.jsonl"
    control = workspace / ".agents/records/quickstart/control.json"
    lock = workspace / ".agents/courses.lock"
    canonical.write_bytes(b"malformed canonical must survive refused recovery")
    mirror.write_bytes(b"malformed mirror must survive refused recovery")
    record.write_bytes(b"malformed internal record must survive refused recovery")
    workspace_exclude = workspace / ".git/info/exclude"
    workspace_exclude.write_bytes(b"# existing workspace exclusion\nprivate.txt")
    before = {
        target: target.read_bytes()
        for target in (
            canonical,
            mirror,
            record,
            journal,
            control,
            lock,
            workspace_exclude,
        )
    }
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "exclude"
    marker.write_bytes(b"external personal marker")
    original = marker.read_bytes()
    info = project / ".git/info"
    if unsafe == "exclude-leaf":
        (info / "exclude").unlink()
        (info / "exclude").symlink_to(marker)
    else:
        (info / "exclude").unlink()
        info.rmdir()
        info.symlink_to(outside, target_is_directory=True)
    code = None
    try:
        Session.open(workspace, "quickstart")
    except CourseError as error:
        code = error.code
    assert {target: target.read_bytes() for target in before} == before
    assert marker.read_bytes() == original
    assert code == "recovery_required"
    assert list(outside.iterdir()) == [marker]


# Without O_PATH or O_SEARCH, such as Python 3.12 on macOS, opening a directory
# needs read permission, so Tutr refuses a parent it may only search.
needs_search_open = pytest.mark.skipif(
    not hasattr(os, "O_PATH") and not hasattr(os, "O_SEARCH"),
    reason="this Python cannot open a directory with search permission only",
)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param("search-only-git", marks=needs_search_open),
        pytest.param("search-only-plain", marks=needs_search_open),
        "read-only-exclude",
        "read-only-later",
    ],
)
def test_restricted_workspaces_install_and_read_without_needless_access(tmp_path, case):
    outer = tmp_path / "outer"
    workspace = outer / "workspace"
    workspace.mkdir(parents=True)
    exclude = workspace / ".git/info/exclude"
    if case != "search-only-plain":
        subprocess.run(["git", "init", "-q", workspace], check=True)
    if case == "read-only-exclude":
        exclude.write_bytes(
            exclude.read_bytes()
            + b".agents/records/\n.agents/course-snapshots/\n"
            + b".agents/course-installations/\n.agents/courses.lock.mutex\n"
            + b".agents/courses/\n"
        )
        exclude.chmod(0o444)
    if case.startswith("search-only"):
        outer.chmod(0o311)
    try:
        install_course(FIXTURE, workspace=workspace)
        Session.open(workspace, "quickstart").apply(
            Start(), expected_revision=0, request_key="start"
        )
        if case == "read-only-later":
            exclude.chmod(0o444)
        before = exclude.read_bytes() if exclude.exists() else None
        session = Session.open(workspace, "quickstart")
        assert session.view().revision == 1
        assert (exclude.read_bytes() if exclude.exists() else None) == before
    finally:
        outer.chmod(0o755)
        if exclude.exists():
            exclude.chmod(0o644)


def test_session_recovery_repairs_both_projects_sharing_initially_absent_git_exclude(
    tmp_path,
):
    import shutil

    workspace, project = selected_session(tmp_path)
    shutil.rmtree(project / ".git")
    exclude = workspace / ".git/info/exclude"
    exclude.unlink()
    canonical = workspace / ".agents/courses/quickstart/progress.json"
    mirror = project / ".agents/courses/quickstart/progress.json"
    expected = canonical.read_bytes()
    canonical.write_bytes(b"malformed canonical")
    mirror.write_bytes(b"malformed mirror")
    Session.open(workspace, "quickstart")
    assert canonical.read_bytes() == expected
    assert mirror.read_bytes() == expected
    excluded = subprocess.run(
        [
            "git",
            "-C",
            workspace,
            "check-ignore",
            ".agents/courses/quickstart/progress.json",
            "project/.agents/courses/quickstart/progress.json",
        ],
        check=True,
        capture_output=True,
    )
    assert excluded.stdout.splitlines() == [
        b".agents/courses/quickstart/progress.json",
        b"project/.agents/courses/quickstart/progress.json",
    ]
