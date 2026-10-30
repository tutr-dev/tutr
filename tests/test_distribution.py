"""Wheel and source installs provide the same usable, typed local course reader."""

import json
import shutil
from pathlib import Path


def check_installed(consumer):
    installed = consumer.inspect()
    assert installed["version"] == installed["metadata_version"] == "0.1.0.dev0"
    assert installed["python"] == [3, 12, 11]
    assert Path(installed["file"]).is_relative_to(consumer.directory / "venv")
    assert installed["typed"] is True
    assert "Tutr SDK and CLI foundation." in installed["help"]
    help_result = consumer.run(consumer.console, "--help")
    assert help_result.returncode == 0
    assert installed["help"].strip() in help_result.stdout
    declared = {
        requirement.split("==")[0].lower().replace("_", "-").replace(".", "-")
        for requirement in installed["requires"]
    }
    assert declared == {
        "ruamel-yaml",
        "markdown-it-py",
        "jsonschema",
        "referencing",
        "filelock",
    }
    assert installed["extras"] == []
    distributions = {
        name.lower().replace("_", "-").replace(".", "-")
        for name in installed["distributions"]
    }
    assert {
        "tutr",
        "ruamel-yaml",
        "markdown-it-py",
        "jsonschema",
        "referencing",
        "filelock",
    } <= distributions
    assert not distributions.intersection(
        {"fastapi", "pydantic-ai", "openai", "anthropic", "typer"}
    )
    assert not set(installed["nonstdlib_imports"]).intersection(
        {"fastapi", "pydantic_ai", "openai", "anthropic"}
    )
    assert installed["public"] == ["cli", "course"]
    assert (
        installed["contract"]
        == "https://agentcourses.io/schemas/1.0.0/course.schema.json"
    )
    assert (
        json.loads(installed["provenance"])["commit"]
        == "80231c65ca5486413907a8c80663acf93da821f2"
    )
    fixture = Path(__file__).parent / "fixtures/contracts/examples/minimal"
    course = consumer.directory / "minimal"
    if not course.exists():
        shutil.copytree(fixture, course)
    result = consumer.run(
        consumer.python,
        "-I",
        "-c",
        """
from pathlib import Path
import sys
from tutr.course import (CourseError, open_course, install_course,
                         open_installed_course, prepare_project, prepare_lesson)
course = open_course(Path('minimal'))
assert dict(course.summary) == {
    'name': 'minimal', 'description': 'Explain one everyday choice.',
    'version': '1.0.0', 'license': 'Apache-2.0',
}
assert course.lessons[0].id == 'finish'
assert course.lessons[0].rubric.threshold == 1
assert course.identity == (
    'sha256:11801ff6833577c3906701746065820f0f51064a49a5db949a5b9aef7cde420f'
)
try:
    open_course('gh:example/remote')
except CourseError as error:
    assert error.code == 'unsupported_source'
else:
    raise AssertionError('remote fetch unexpectedly accepted')
assert not Path('minimal/.agents').exists()
workspace = Path('installed-workspace')
workspace.mkdir(exist_ok=True)
installed = install_course(Path('minimal'), workspace=workspace)
assert installed.course.identity == course.identity
assert open_installed_course('minimal', workspace=workspace) == installed
project = prepare_project(installed)
assert project.kind == 'own'
assert prepare_lesson(installed, project, 'finish') == ()
assert Path('minimal/COURSE.md').is_file()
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
