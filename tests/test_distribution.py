"""Wheel and source installs provide the same usable, typed local course reader."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def check_package(consumer):
    installed = consumer.inspect()
    assert installed["version"] == installed["metadata_version"] == "1.0.0rc2"
    assert installed["distribution_name"] == "tutr-dev"
    assert installed["python"] == list(sys.version_info[:3])
    assert Path(installed["file"]).is_relative_to(consumer.directory / "venv")
    assert installed["typed"] is True
    assert (
        "Tutr: turn the AI you already use into a one-to-one tutor for Agent Courses."
        in installed["help"]
    )
    help_result = consumer.run(consumer.console, "--help")
    assert help_result.returncode == 0
    assert installed["help"].strip() in help_result.stdout
    requirements = [Requirement(requirement) for requirement in installed["requires"]]
    declared = {
        canonicalize_name(requirement.name)
        for requirement in requirements
        if requirement.marker is None
    }
    assert declared == {
        "ruamel-yaml",
        "markdown-it-py",
        "jsonschema",
        "referencing",
        "filelock",
        "tzdata",
        "langcodes",
        "language-tags",
        "packaging",
        "rfc3986-validator",
    }
    assert installed["extras"] == ["mcp"]
    assert [
        requirement for requirement in requirements if requirement.marker is not None
    ] == [Requirement('mcp>=2.3.0,<3; extra == "mcp"')]
    distributions = {
        name.lower().replace("_", "-").replace(".", "-")
        for name in installed["distributions"]
    }
    assert {
        "tutr-dev",
        "ruamel-yaml",
        "markdown-it-py",
        "jsonschema",
        "referencing",
        "filelock",
        "tzdata",
        "langcodes",
        "language-tags",
        "packaging",
        "rfc3986-validator",
    } <= distributions
    assert "tutr" not in distributions
    assert not distributions.intersection(
        {"fastapi", "pydantic-ai", "openai", "anthropic", "typer", "mcp"}
    )
    assert not set(installed["nonstdlib_imports"]).intersection(
        {"fastapi", "pydantic_ai", "openai", "anthropic", "mcp"}
    )
    assert installed["public"] == ["cli", "course", "host", "session", "upgrade"]
    assert (
        installed["contract"]
        == "https://agentcourses.io/schemas/0.1/course.schema.json"
    )
    assert json.loads(installed["provenance"])["commit"] == (
        "f61ac6b037b2e9537986aef12763184c3776f4c1"
    )
    assert installed["contract_resources"] == ["0.1"]
    assert installed["contract_schemas"] == sorted(
        name + ".schema.json"
        for name in ("course", "lesson", "progress", "quiz", "rubric")
    )
    for schema in installed["storage_schemas"].values():
        assert schema["$id"].startswith("https://tutr.dev/")
        assert "contract_revision" not in json.dumps(schema)
        assert "agentcourses" not in json.dumps(schema)
    for command in ([consumer.console], [consumer.python, "-I", "-m", "tutr"]):
        result = consumer.run(*command, "--version")
        expected = (0, "1.0.0rc2\n", "")
        assert (result.returncode, result.stdout, result.stderr) == expected


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_clean_package_identity_dependencies_and_resources(consumers, kind):
    check_package(consumers(kind, "package metadata or resource mismatch"))


def check_installed(consumer):
    check_package(consumer)
    current = consumer.directory / "current" / "minimal"
    if not current.exists():
        shutil.copytree(
            Path(__file__).parent / "fixtures/tutr/minimal",
            current,
        )
    fixture = Path(__file__).parent / "fixtures/contracts/0.1/examples/minimal"
    course = consumer.directory / "minimal"
    if not course.exists():
        shutil.copytree(fixture, course)
    for label, old_format in (("stable", "1.0.0"), ("rc1", "1.0.0-rc.1")):
        obsolete = consumer.directory / "superseded" / label / "minimal"
        if not obsolete.exists():
            shutil.copytree(Path(__file__).parent / "fixtures/tutr/minimal", obsolete)
            entry = obsolete / "COURSE.md"
            entry.write_text(
                entry.read_text().replace('spec: "0.1"', f"format: {old_format}")
            )
    result = consumer.run(
        consumer.python,
        "-I",
        "-c",
        """
from pathlib import Path
import sys
from tutr.course import (HOST_ATTESTED_01, ContractContext, CourseError,
                         open_course, install_course,
                         open_installed_course, prepare_project, prepare_lesson)
course = open_course(Path('minimal'))
assert dict(course.summary) == {
    'name': 'minimal',
    'description': 'Explain one everyday choice. The smallest complete course.',
    'spec': '0.1',
}
assert course.lessons[0].id == 'finish'
assert course.lessons[0].rubric.threshold == 2
assert course.identity.startswith('sha256:')
assert len(course.identity) == 71
assert 'version' not in course.summary
try:
    open_course('gh:example/remote')
except CourseError as error:
    assert error.code == 'unsupported_source'
else:
    raise AssertionError('remote fetch unexpectedly accepted')
assert not Path('minimal/.agents').exists()
for label in ('stable', 'rc1'):
    try:
        open_course(Path('superseded') / label / 'minimal')
    except CourseError as error:
        assert error.code == 'invalid_course'
        assert [finding.code for finding in error.findings] == ['unsupported-spec']
    else:
        raise AssertionError('superseded contract unexpectedly accepted')
workspace = Path('installed-workspace')
workspace.mkdir(exist_ok=True)
installed = install_course(Path('minimal'), workspace=workspace)
assert installed.course.identity == course.identity
assert open_installed_course('minimal', workspace=workspace) == installed
project = prepare_project(installed, choice='own')
assert project.kind == 'own'
assert prepare_lesson(installed, project, 'finish') == ()
assert Path('minimal/COURSE.md').is_file()
context = HOST_ATTESTED_01
current = open_course(Path('current/minimal'), context=context)
assert current.context.profile == 'host-attested'
assert open_course(Path('current/minimal')).context == context
current_workspace = Path('current-workspace')
current_workspace.mkdir(exist_ok=True)
retained = install_course(
    Path('current/minimal'), workspace=current_workspace, context=context)
assert open_installed_course('minimal', workspace=current_workspace) == retained
assert retained.course.context == context
assert prepare_project(retained, choice='own').kind == 'own'
from filelock import UnixFileLock
from tutr._storage import CourseStore
assert '_unix' in UnixFileLock.__module__.split('.')
store = CourseStore.open(current_workspace, 'minimal')
started = store.start(expected_revision=0, request_key='start')
assert started.record['profile'] == 'host-attested'
assert started.record['generation'] == 1
lesson = store.append({'kind': 'lesson-started', 'lesson': 'finish'},
                     expected_revision=1, request_key='lesson')
assert lesson.revision == 2
assert CourseStore.open(current_workspace, 'minimal').read().record == lesson.record
assert store.start(expected_revision=0, request_key='start').event == started.event

try:
    protected = ContractContext(profile='protected')
    install_course(Path('current/minimal'), workspace=current_workspace,
                   context=protected)
except CourseError as error:
    assert error.code == 'pin_conflict'
else:
    raise AssertionError('profile changed for the same installation')
from tutr.session import Session, Start, Advance
from tutr.host import HostServices
teaching = Session.open(current_workspace, 'minimal', HostServices())
assert teaching.view().revision == 2
assert teaching.view().context == context
assert teaching.view().progress.objectives == ()
assert teaching.view().checks == ()
assert teaching.view().judgements == ()
assert teaching.view().help is None
assert teaching.view().quiz is None
assert teaching.apply(Start(), expected_revision=0, request_key='start').revision == 1
assert teaching.view().revision == 2
assert not {'openai', 'anthropic', 'pydantic_ai', 'fastapi'} & sys.modules.keys()
""",
    )
    assert result.returncode == 0, (result.stdout, result.stderr)


def test_wheel(consumers):
    check_installed(consumers("wheel", "distribution wheel mismatch"))


def test_sdist(consumers):
    check_installed(consumers("sdist", "distribution sdist mismatch"))


def test_dependency_boundary(consumers):
    for kind in ("wheel", "sdist"):
        check_installed(consumers(kind, "dependency boundary mismatch"))


def test_installed_command_dispatch(consumers):
    for kind in ("wheel", "sdist"):
        consumer = consumers(kind, "installed command mismatch")
        course = consumer.directory / "commands/quickstart"
        shutil.copytree(
            Path(__file__).parent / "fixtures/tutr/quickstart",
            course,
        )
        result = consumer.run(
            consumer.python,
            "-I",
            "-c",
            """
from pathlib import Path
from tutr.course import HOST_ATTESTED_01, install_course
from tutr.host import (HostServices, CommandCapabilities, CommandGrant,
                       CommandResult, GateReport)
from tutr.session import Session, RunCheck
from tutr._storage import CourseStore
workspace = Path('command-workspace')
workspace.mkdir()
installed = install_course(Path('commands/quickstart'), workspace=workspace,
                           context=HOST_ATTESTED_01)
store = CourseStore.open(workspace, 'quickstart')
store.start(expected_revision=0, request_key='start')
for revision, event in enumerate([
    {'kind': 'project-chosen', 'project': {'kind': 'own', 'path': '.'}},
    {'kind': 'lesson-started', 'lesson': 'finish'},
    {'kind': 'step-entered', 'lesson': 'finish', 'step': 'check'},
], start=1):
    store.append(event, expected_revision=revision, request_key=f'prep-{revision}')
class Host:
    capabilities = CommandCapabilities(timeout=True, network=True)
    calls = 0
    def confirm_gate(self, request):
        return GateReport(request.binding, 'learner')
    def authorize_command(self, request):
        assert request.argv == ()
        assert request.run == 'python "$AGENT_LESSON_DIR/scripts/final_check.py"'
        assert dict(request.env) == {
            'AGENT_COURSE_DIR': str(installed.snapshot),
            'AGENT_COURSE_PROJECT': str(workspace.resolve()),
            'AGENT_LESSON_DIR': str(installed.snapshot / 'learn/finish'),
        }
        assert request.cwd == str(workspace.resolve())
        assert request.timeout == 30 and request.network is False
        return CommandGrant(request, True)
    def execute_command(self, request, grant):
        assert grant.request == request and grant.granted
        self.calls += 1
        return CommandResult(request, 1, stderr='private diagnostic')
host = Host()
session = Session.open(workspace, 'quickstart',
    HostServices(learner_input=host, commands=host, command_permissions=host))
view = session.apply(RunCheck('final-check'), expected_revision=4, request_key='check')
assert view.checks[0].result == 'fail'
assert view.checks[0].evidence == 'checked'
assert session.apply(RunCheck('final-check'), expected_revision=4,
                     request_key='check') == view
assert host.calls == 1
assert 'private diagnostic' not in repr(view)
""",
        )
        assert result.returncode == 0, (result.stdout, result.stderr)


def test_installed_namespace_and_profile_reader(consumers):
    for kind in ("wheel", "sdist"):
        consumer = consumers(kind, "namespace distribution mismatch")
        installed = consumer.inspect()
        assert installed["contract_resources"] == ["0.1"]
        assert installed["contract_schemas"] == sorted(
            name + ".schema.json"
            for name in ("course", "lesson", "progress", "quiz", "rubric")
        )
        assert json.loads(installed["provenance"])["commit"] == (
            "f61ac6b037b2e9537986aef12763184c3776f4c1"
        )
        for schema in installed["storage_schemas"].values():
            assert schema["$id"].startswith("https://tutr.dev/")
            raw = json.dumps(schema)
            assert "contract_revision" not in raw
            assert "agentcourses" not in raw
            assert '"spec"' not in raw
        source = consumer.directory / "namespace/minimal"
        shutil.copytree(Path(__file__).parent / "fixtures/tutr/minimal", source)
        result = consumer.run(
            consumer.python,
            "-I",
            "-c",
            """
from dataclasses import fields
from pathlib import Path
import json
import sys
from tutr.course import (ContractContext, HOST_ATTESTED_01, install_course,
                         open_course, open_installed_course)
assert [field.name for field in fields(ContractContext)] == ['profile']
assert HOST_ATTESTED_01 == ContractContext()
source = Path('namespace/minimal')
for profile in ('host-attested', 'protected'):
    context = ContractContext(profile=profile)
    assert open_course(source, context=context).context == context
    workspace = Path('namespace-' + profile)
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=context)
    assert open_installed_course('minimal', workspace=workspace) == installed
    lock = json.loads((workspace / '.agents/courses.lock').read_text())
    assert set(lock) == {'format', 'courses'} and lock['format'] == 1
    assert set(lock['courses'][0]) == {
        'name', 'source', 'identity', 'profile', 'version'}
    provenance = next((workspace / '.agents/course-installations').rglob('*.json'))
    assert json.loads(provenance.read_text()) == {
        'runner': 'tutr', 'format': 1, 'profile': profile}
assert not {'agentcourses', 'openai', 'anthropic'} & sys.modules.keys()
""",
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
