"""Teaching sessions expose legal learning steps and refuse unavailable services."""

from pathlib import Path

import pytest

from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import GateReport, HostServices
from tutr.session import Advance, ChooseProject, Session, Skip, Start

FIXTURE = Path(__file__).parent / "fixtures/tutr/minimal"


def test_open_start_goal_and_missing_gate_are_truthful(tmp_path):
    install_course(FIXTURE, workspace=tmp_path, context=HOST_ATTESTED_01)
    session = Session.open(tmp_path, "minimal")
    assert session.view().revision == 0
    assert session.view().legal_actions == ("Start",)
    session.apply(Start(), expected_revision=0, request_key="start")

    class Ready:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

    ready = Session.open(tmp_path, "minimal", HostServices(learner_input=Ready()))
    ready.apply(ChooseProject("own"), expected_revision=1, request_key="project")
    view = session.apply(Advance(), expected_revision=2, request_key="lesson")
    assert view.position.lesson == "finish"
    assert view.position.step == "goal"
    assert view.content["Goal"] == "You can explain one everyday choice."
    with pytest.raises(CourseError) as error:
        session.apply(Advance(), expected_revision=view.revision, request_key="goal")
    assert error.value.code == "unsupported_capability"
    assert session.view().revision == view.revision
    assert session.view().progress.objectives == ()


def test_progress_reports_remaining_before_start_during_and_after_skip(tmp_path):
    class Ready:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

    install_course(FIXTURE, workspace=tmp_path, context=HOST_ATTESTED_01)
    session = Session.open(tmp_path, "minimal", HostServices(learner_input=Ready()))
    view = session.view()
    assert view.position is None
    assert view.progress.remaining == ("finish",)
    assert not view.progress.complete

    for action, key in [
        (Start(), "start"),
        (ChooseProject("own"), "project"),
        (Advance(), "lesson"),
    ]:
        view = session.apply(action, expected_revision=view.revision, request_key=key)
    assert (view.position.lesson, view.position.step) == ("finish", "goal")
    assert view.progress.remaining == ("finish",)

    skipped = session.apply(Skip(), expected_revision=view.revision, request_key="skip")
    reopened = Session.open(tmp_path, "minimal").view()
    assert reopened.revision == skipped.revision
    assert reopened.progress.remaining == ()
    assert reopened.progress.skipped == ("finish",)
    assert reopened.progress.passed == ()
    assert reopened.progress.complete


def test_history_revision_and_original_outcome_are_coherent(tmp_path):
    from tutr._storage import CourseStore

    install_course(FIXTURE, workspace=tmp_path, context=HOST_ATTESTED_01)
    store = CourseStore.open(tmp_path, "minimal")
    started = store.start(expected_revision=0, request_key="start")
    with pytest.raises(CourseError) as stale:
        store.history(expected_revision=0)
    assert stale.value.code == "stale_revision"
    events = store.history(expected_revision=1)
    events[0]["course"] = "changed"
    assert store.history(expected_revision=1)[0]["course"] == "minimal"
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    assert store.request_outcome("start") == started
    assert store.request_outcome("absent") is None


def test_session_refuses_cached_definition_after_external_upgrade(tmp_path):
    import shutil

    from tutr._storage import CourseStore

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(FIXTURE, workspace=workspace, context=HOST_ATTESTED_01)
    session = Session.open(workspace, "minimal")
    session.apply(Start(), expected_revision=0, request_key="start")
    source = tmp_path / "next" / "minimal"
    shutil.copytree(FIXTURE, source)
    file = source / "COURSE.md"
    file.write_text(file.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    CourseStore.open(workspace, "minimal").upgrade(
        source, context=HOST_ATTESTED_01, expected_revision=1, request_key="upgrade"
    )
    with pytest.raises(CourseError) as stale:
        session.view()
    assert stale.value.code == "invalid_context"


@pytest.mark.parametrize("failure", ["decline", "exception"])
def test_private_dispatch_key_is_single_use_across_restart(tmp_path, failure):
    import shutil

    from tutr._storage import CourseStore
    from tutr.host import CallReport
    from tutr.session import AnswerCall

    source = tmp_path / "source" / "minimal"
    shutil.copytree(FIXTURE, source)
    file = source / "finish/LESSON.md"
    file.write_text(
        file.read_text().replace(
            "stage: demonstrate",
            "stage: demonstrate\ncalls:\n- id: pick\n  ask: Choose.",
        )
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "project-chosen", "project": {"kind": "own", "path": "."}},
        expected_revision=1,
        request_key="project",
    )
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=2,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "calls"},
        expected_revision=3,
        request_key="step",
    )
    store.append(
        {"kind": "call-put", "lesson": "finish", "call": "pick"},
        expected_revision=4,
        request_key="put",
    )

    class Host:
        calls = 0

        def report_call(self, request):
            self.calls += 1
            if failure == "exception":
                raise RuntimeError("private-reply-481599")
            return CallReport(request.binding, "declined")

    host = Host()
    session = Session.open(workspace, "minimal", HostServices(learner_input=host))
    with pytest.raises(CourseError) as refused:
        session.apply(
            AnswerCall("pick", "private-reply-481599"),
            expected_revision=5,
            request_key="one-private-attempt",
        )
    assert "private-reply-481599" not in str(refused.value)
    assert session.view().revision == 5
    resumed = Session.open(workspace, "minimal", HostServices(learner_input=host))
    with pytest.raises(CourseError) as consumed:
        resumed.apply(
            AnswerCall("pick", "another-private-reply"),
            expected_revision=5,
            request_key="one-private-attempt",
        )
    assert consumed.value.code == "invalid_admission"
    assert host.calls == 1
    for file in (workspace / ".agents/records").rglob("*"):
        if file.is_file():
            assert b"private-reply-481599" not in file.read_bytes()


def test_public_view_serialises_as_a_dataclass_without_internal_content(tmp_path):
    from dataclasses import asdict

    install_course(FIXTURE, workspace=tmp_path, context=HOST_ATTESTED_01)
    view = Session.open(tmp_path, "minimal").view()
    assert asdict(view)["content"] == {}


@pytest.mark.parametrize("field", ["result", "evidence", "detail"])
def test_malformed_host_fields_refuse_without_serialising_private_data(tmp_path, field):
    from tutr._storage import CourseStore
    from tutr.host import CheckReport
    from tutr.session import RunCheck

    fixture = FIXTURE.parent / "quickstart"
    install_course(fixture, workspace=tmp_path, context=HOST_ATTESTED_01)
    store = CourseStore.open(tmp_path, "quickstart")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "project-chosen", "project": {"kind": "own", "path": "."}},
        expected_revision=1,
        request_key="project",
    )
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=2,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "check"},
        expected_revision=3,
        request_key="step",
    )

    class Host:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

        def report_check(self, request):
            values = {"result": "pass", "evidence": "checked"}
            values[field] = ["private-host-payload"]
            return CheckReport(request.binding, **values)

    host = Host()
    session = Session.open(
        tmp_path, "quickstart", HostServices(learner_input=host, evidence=host)
    )
    with pytest.raises(CourseError) as refused:
        session.apply(
            RunCheck("final-check"), expected_revision=4, request_key="malformed"
        )
    assert refused.value.code == "invalid_admission"
    assert "private-host-payload" not in str(refused.value)
    assert session.view().revision == 4


def starter_session(tmp_path, options="own, ./assets/starter"):
    import shutil

    source = tmp_path / "source" / "minimal"
    shutil.copytree(FIXTURE, source)
    file = source / "COURSE.md"
    file.write_text(
        file.read_text().replace("project:\n- own", f"project: [{options}]")
    )
    starter = source / "assets/starter"
    starter.mkdir(parents=True)
    (starter / "owned.txt").write_text("starter content")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)

    class Host:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

    session = Session.open(workspace, "minimal", HostServices(learner_input=Host()))
    session.apply(Start(), expected_revision=0, request_key="start")
    return workspace, session


def test_local_project_selection_retry_never_copies_again(tmp_path):
    workspace, session = starter_session(tmp_path)
    chosen = session.apply(
        ChooseProject("./assets/starter", "minimal"),
        expected_revision=1,
        request_key="project",
    )
    (workspace / "minimal/owned.txt").write_text("learner edit")
    retried = session.apply(
        ChooseProject("./assets/starter", "minimal"),
        expected_revision=1,
        request_key="project",
    )
    assert retried == chosen
    assert (workspace / "minimal/owned.txt").read_text() == "learner edit"


def test_project_preparation_serialises_with_competing_writer(tmp_path, monkeypatch):
    import threading

    from tutr._course import prepare
    from tutr._storage import CourseStore

    workspace, session = starter_session(tmp_path)
    copying, finished = threading.Event(), threading.Event()
    outcomes = []
    original = prepare.write_copy

    def at_copy(*args, **kwargs):
        copying.set()
        finished.wait(0.2)
        return original(*args, **kwargs)

    monkeypatch.setattr(prepare, "write_copy", at_copy)

    def competing():
        assert copying.wait(3)
        try:
            CourseStore.open(workspace, "minimal").append(
                {"kind": "project-chosen", "project": {"kind": "own", "path": "."}},
                expected_revision=1,
                request_key="competitor",
            )
            outcomes.append("committed")
        except CourseError as error:
            outcomes.append(error.code)
        finally:
            finished.set()

    thread = threading.Thread(target=competing)
    thread.start()
    try:
        chosen = session.apply(
            ChooseProject("./assets/starter", "minimal"),
            expected_revision=1,
            request_key="project",
        )
        assert chosen.revision == 2
    finally:
        thread.join(5)
    assert not thread.is_alive()
    assert outcomes == ["stale_revision"]
    assert (workspace / "minimal/owned.txt").read_text() == "starter content"


def test_local_project_retry_uses_original_selection_and_root(tmp_path):
    workspace, session = starter_session(tmp_path, "own, ./assets/starter")
    chosen = session.apply(
        ChooseProject("./assets/starter", "practice"),
        expected_revision=1,
        request_key="project",
    )
    (workspace / "practice/owned.txt").write_text("learner edit")
    assert (
        session.apply(
            ChooseProject("./assets/starter", "practice"),
            expected_revision=1,
            request_key="project",
        )
        == chosen
    )
    assert (workspace / "practice/owned.txt").read_text() == "learner edit"
    with pytest.raises(CourseError) as conflict:
        session.apply(
            ChooseProject("./assets/starter", "other"),
            expected_revision=1,
            request_key="project",
        )
    assert conflict.value.code == "request_conflict"


@pytest.mark.parametrize("destination", ["minimal/sub", "custom/sub"])
def test_git_selection_records_actual_editable_root_and_retries(
    tmp_path, monkeypatch, destination
):
    import json

    from tutr._course import prepare
    from tutr.course import PreparedProject

    choice = "git+https://example.com/starter@v1"
    workspace, session = starter_session(tmp_path, f"own, {choice}")
    calls = []

    def prepared(installed, *, choice, destination, before_write=None):
        root = workspace / destination
        result = PreparedProject(root, "git", ".", choice, "c" * 40)
        if before_write is not None:
            before_write(result)
        calls.append(choice)
        root.mkdir(parents=True)
        return result

    monkeypatch.setattr(prepare, "project", prepared)
    chosen = session.apply(
        ChooseProject(choice, destination), expected_revision=1, request_key="project"
    )
    project = json.loads(
        (workspace / ".agents/records/minimal/record.json").read_text()
    )["project"]
    assert project["path"] == destination
    assert project["source"] == choice
    assert (
        session.apply(
            ChooseProject(choice, destination),
            expected_revision=1,
            request_key="project",
        )
        == chosen
    )
    assert calls == [choice]


def test_unsupported_interpretation_preserves_history_and_refuses_mutation(tmp_path):
    from tutr._storage import CourseStore
    from tutr.course import ContractContext

    context = ContractContext(profile="protected")
    fixture = FIXTURE
    install_course(fixture, workspace=tmp_path, context=context)
    store = CourseStore.open(tmp_path, "minimal")
    store.start(expected_revision=0, request_key="retained-start")
    store.append(
        {"kind": "project-chosen", "project": {"kind": "own", "path": "."}},
        expected_revision=1,
        request_key="retained-project",
    )
    session = Session.open(tmp_path, "minimal")
    before = session.view()
    with pytest.raises(CourseError) as refused:
        session.apply(Advance(), expected_revision=2, request_key="new-lesson")
    assert refused.value.code == "unsupported_capability"
    assert session.view().revision == before.revision
    assert session.view().context == before.context
    assert session.view().progress.objectives == ()


def test_protected_profile_cannot_start_teaching_without_authority(tmp_path):
    from tutr.course import ContractContext

    install_course(
        FIXTURE,
        workspace=tmp_path,
        context=ContractContext(profile="protected"),
    )
    session = Session.open(tmp_path, "minimal")
    before = session.view()
    with pytest.raises(CourseError) as caught:
        session.apply(Start(), expected_revision=0, request_key="start")
    assert caught.value.code == "unsupported_capability"
    assert session.view() == before


def test_contained_symlink_project_retry_preserves_original_effective_scope(
    tmp_path, monkeypatch
):
    from tutr._course import prepare

    workspace, session = starter_session(tmp_path)
    (workspace / "real").mkdir()
    (workspace / "other").mkdir()
    link = workspace / "selected"
    link.symlink_to("real", target_is_directory=True)
    chosen = session.apply(
        ChooseProject("own", "selected"), expected_revision=1, request_key="project"
    )

    def unexpected(*args, **kwargs):
        pytest.fail("A committed retry must not prepare project files.")

    monkeypatch.setattr(prepare, "project", unexpected)
    assert (
        session.apply(
            ChooseProject("own", "selected"), expected_revision=1, request_key="project"
        )
        == chosen
    )
    link.unlink()
    link.symlink_to("other", target_is_directory=True)
    with pytest.raises(CourseError) as changed:
        session.apply(
            ChooseProject("own", "selected"), expected_revision=1, request_key="project"
        )
    assert changed.value.code == "request_conflict"
    assert session.view().revision == chosen.revision


def test_committed_retry_after_upgrade_keeps_original_snapshot_interpretation(tmp_path):
    import shutil

    from tutr._storage import CourseStore

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(FIXTURE, workspace=workspace, context=HOST_ATTESTED_01)
    first = Session.open(workspace, "minimal").apply(
        Start(), expected_revision=0, request_key="start"
    )
    source = tmp_path / "next" / "minimal"
    shutil.copytree(FIXTURE, source)
    file = source / "COURSE.md"
    file.write_text(file.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    CourseStore.open(workspace, "minimal").upgrade(
        source, context=HOST_ATTESTED_01, expected_revision=1, request_key="upgrade"
    )
    resumed = Session.open(workspace, "minimal")
    assert resumed.view().snapshot != first.snapshot
    retried = resumed.apply(Start(), expected_revision=0, request_key="start")
    assert retried.snapshot == first.snapshot
    assert retried.context == first.context
    assert retried.generation == first.generation
    assert resumed.view().generation == 2
