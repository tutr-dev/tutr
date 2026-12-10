"""Session integration keeps upgrade confirmation separate from assessment control."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from test_upgrade import Host, course_source, make_case, to_assessment, tree

from tutr.cli import main
from tutr.course import CourseError, install_course
from tutr.host import GateReport
from tutr.session import AcceptUpgrade, Advance, Session


def test_learner_start_enters_first_lesson_of_the_upgraded_course(tmp_path, capsys):
    original = course_source(tmp_path / "original")
    target = course_source(tmp_path / "target", version="2.0.0")
    lesson = target / "finish/LESSON.md"
    goal = "Explain how your choice changed."
    lesson.write_text(lesson.read_text().replace("Explain one useful choice.", goal))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(original, workspace=workspace)
    command = ["start", "minimal", "--workspace", str(workspace), "--json"]
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["position"] == {"lesson": "finish", "step": "goal"}

    session = Session.open(workspace, "minimal", Host().services())
    preview = session.preview_upgrade(target, expected_revision=first["revision"])
    upgraded = session.apply(
        AcceptUpgrade(preview.base, preview.target),
        expected_revision=first["revision"],
        request_key="upgrade",
    )
    assert upgraded.generation == 2
    assert upgraded.position is None

    assert main(command) == 0
    restarted = json.loads(capsys.readouterr().out)
    assert restarted["revision"] == upgraded.revision + 1
    assert restarted["position"] == {"lesson": "finish", "step": "goal"}
    assert restarted["content"] == {"Goal": goal}


@pytest.mark.parametrize("malformed", ["binding", "report", "tutor", "unverified"])
def test_upgrade_requires_exact_bound_learner_report(tmp_path, malformed):
    case = make_case(tmp_path)
    preview = case.preview()
    before = tree(case.workspace)

    def confirm_gate(request):
        if malformed == "binding":
            return GateReport(replace(request.binding, generation=True), "learner")
        if malformed == "report":
            return {"binding": request.binding, "by": "learner"}
        return GateReport(request.binding, malformed)

    case.host.confirm_gate = confirm_gate
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_action"
    assert tree(case.workspace) == before


def test_preview_in_assessment_does_not_dispatch_or_release_controls(tmp_path):
    case = make_case(tmp_path)
    to_assessment(case)
    before = tree(case.workspace)
    gates, modes = len(case.host.gates), len(case.host.modes)
    preview = case.session.preview_upgrade(
        case.target, expected_revision=case.session.view().revision
    )
    # view() above asserts continuity once; preview itself has no host dispatch.
    assert len(case.host.modes) == modes + 1
    assert len(case.host.gates) == gates
    assert tree(case.workspace) == before
    assert case.host.disabled is True
    with pytest.raises(CourseError) as error:
        case.accept(preview)
    assert error.value.code == "invalid_action"
    assert case.host.disabled is True
    assert len(case.host.modes) == modes + 1


def test_committed_teaching_key_conflicts_before_upgrade_gate(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    before = tree(case.workspace)
    with pytest.raises(CourseError) as error:
        case.accept(preview, key="step-2")
    assert error.value.code == "request_conflict"
    assert tree(case.workspace) == before
    assert not any(request.gate == "upgrade" for request in case.host.gates)


def test_historical_upgrade_conflict_needs_no_preview_or_host(tmp_path):
    case = make_case(tmp_path)
    preview = case.preview()
    case.accept(preview)
    case.do(Advance())
    case.session = Session.open(case.workspace, "minimal")
    before = tree(case.workspace)
    forged = replace(preview, base=replace(preview.base, project=None))
    with pytest.raises(CourseError) as error:
        case.accept(forged)
    assert error.value.code == "request_conflict"
    assert tree(case.workspace) == before


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_installed_consumer_previews_accepts_and_retries_without_source(
    consumers, tmp_path, kind
):
    consumer = consumers(kind, "installed public upgrade lifecycle")
    source = tmp_path / "source/minimal"
    target = tmp_path / "target/minimal"
    fixture = Path(__file__).parent / "fixtures/tutr/minimal"
    shutil.copytree(fixture, source)
    shutil.copytree(fixture, target)
    course = target / "COURSE.md"
    course.write_text(course.read_text().replace("1.0.0", "2.0.0"))
    workspace = tmp_path / "workspace"
    script = f"""
import json
import shutil
from pathlib import Path
from tutr.course import install_course
from tutr.host import GateReport, HostServices
from tutr.session import AcceptUpgrade, Session, Start
source, target, workspace = map(Path, {tuple(map(str, (source, target, workspace)))!r})
workspace.mkdir()
(workspace / 'learner.txt').write_text('learner work')
install_course(source, workspace=workspace)
class Learner:
    def confirm_gate(self, request):
        assert request.gate == 'upgrade'
        assert request.upgrade is not None
        assert request.upgrade.target.version == '2.0.0'
        return GateReport(request.binding, 'learner')
    def report_call(self, request):
        raise AssertionError('unexpected call')
session = Session.open(workspace, 'minimal', HostServices(learner_input=Learner()))
session.apply(Start(), expected_revision=0, request_key='start')
preview = session.preview_upgrade(target, expected_revision=1)
action = AcceptUpgrade(preview.base, preview.target)
shutil.rmtree(target)
accepted = session.apply(action, expected_revision=1, request_key='upgrade')
assert accepted.snapshot == preview.target.snapshot
assert accepted.generation == 2
assert session.view() == accepted
resumed = Session.open(workspace, 'minimal')
assert resumed.apply(action, expected_revision=1, request_key='upgrade') == accepted
assert (workspace / 'learner.txt').read_text() == 'learner work'
print(json.dumps({{'generation': accepted.generation, 'revision': accepted.revision}}))
"""
    result = consumer.run(consumer.python, "-I", "-c", script)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout) == {"generation": 2, "revision": 2}


def test_upgrade_cannot_reuse_a_durable_quiz_key_after_reopening(tmp_path):
    from test_upgrade import Host, course_source

    from tutr.course import install_course
    from tutr.session import AnswerQuiz, ChooseProject, RunCheck, Start
    from tutr.upgrade import AcceptUpgrade

    source = course_source(tmp_path / "source")
    lesson = source / "finish/LESSON.md"
    lesson.write_text(
        lesson.read_text() + "\n## Quiz\n\n1. Which choice?\n   - One\n   - Two\n"
    )
    (source / "finish/tutor/quiz.yaml").write_text("- answer: 0\n  why: One works.\n")
    target = tmp_path / "target/minimal"
    shutil.copytree(source, target)
    manifest = target / "COURSE.md"
    manifest.write_text(manifest.read_text().replace("1.0.0", "2.0.0"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace)
    host = Host()
    session = Session.open(workspace, "minimal", host.services())
    for revision, action in enumerate((Start(), ChooseProject("own"), Advance())):
        session.apply(
            action, expected_revision=revision, request_key=f"step-{revision}"
        )
    while session.view().position.step != "review":
        view = session.view()
        revision = view.revision
        if view.position.step == "check":
            session.apply(
                RunCheck("work-ok"),
                expected_revision=revision,
                request_key=f"step-{revision}",
            )
            revision = session.view().revision
        session.apply(
            Advance(), expected_revision=revision, request_key=f"step-{revision}"
        )
    revision = session.view().revision
    session.apply(
        AnswerQuiz(0, 0), expected_revision=revision, request_key="private-quiz"
    )
    session = Session.open(workspace, "minimal", host.services())
    preview = session.preview_upgrade(target, expected_revision=revision)
    before = tree(workspace)
    with pytest.raises(CourseError) as error:
        session.apply(
            AcceptUpgrade(preview.base, preview.target),
            expected_revision=revision,
            request_key="private-quiz",
        )
    assert error.value.code == "request_conflict"
    assert tree(workspace) == before
    assert not any(request.gate == "upgrade" for request in host.gates)
