"""Interpretation comes from explicit context, never a reused candidate label."""

import json
import shutil
from pathlib import Path

import pytest

from tutr.course import (
    ContractContext,
    CourseError,
    install_course,
    open_course,
    open_installed_course,
    prepare_project,
)

FIXTURES = Path(__file__).parent / "fixtures/contracts"
RC1 = ContractContext("1.0.0-rc.1", "host-attested-rc1", "host-attested")


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "minimal"
    shutil.copytree(FIXTURES / "host-attested-rc1/examples/minimal", path)
    return path


def refusal(call, code="invalid_context", finding="req-contract-context"):
    with pytest.raises(CourseError) as caught:
        call()
    assert caught.value.code == code
    assert [item.code for item in caught.value.findings] == [finding]


def test_new_rc1_needs_explicit_revision_even_when_digest_matches(source):
    refusal(lambda: open_course(source))
    course = open_course(source, context=RC1)
    assert course.context == RC1
    assert course.lessons[-1].rubric.threshold == 1
    assert course.summary["name"] == "minimal"
    refusal(lambda: open_course(source))
    assert not (source / ".agents").exists()


@pytest.mark.parametrize(
    "context",
    [
        ContractContext("1.0.0-rc.1", None, "host-attested"),
        ContractContext("1.0.0-rc.1", "unknown", "host-attested"),
        ContractContext("1.0.0-rc.2", "host-attested-rc1", "host-attested"),
        ContractContext("1.0.0-rc.1", "host-attested-rc1", "unknown"),
    ],
)
def test_unknown_context_refuses_before_installation(source, tmp_path, context):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    refusal(lambda: install_course(source, workspace=workspace, context=context))
    assert list(workspace.iterdir()) == []


def test_context_must_match_authored_format(source):
    refusal(
        lambda: open_course(source, context=ContractContext("1.0.0", None, "protected"))
    )


@pytest.mark.parametrize("profile", ["host-attested", "protected"])
def test_selected_profile_survives_reopen_and_cannot_switch(source, tmp_path, profile):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    context = ContractContext("1.0.0-rc.1", "host-attested-rc1", profile)
    installed = install_course(source, workspace=workspace, context=context)
    assert installed.course.context == context
    lock_path = workspace / ".agents/courses.lock"
    lock = json.loads(lock_path.read_text())
    assert lock["courses"][0]["profile"] == profile
    assert lock["courses"][0]["contract_revision"] == "host-attested-rc1"
    provenance = (
        workspace
        / ".agents/course-installations"
        / installed.course.identity[7:]
        / "minimal.json"
    )
    retained = json.loads(provenance.read_text())
    assert retained["candidate"] == "1.0.0-rc.1"
    assert retained["profile"] == profile
    assert retained["contract_revision"] == "host-attested-rc1"
    assert open_installed_course("minimal", workspace=workspace) == installed
    alternate = ContractContext(
        "1.0.0-rc.1",
        "host-attested-rc1",
        "protected" if profile == "host-attested" else "host-attested",
    )
    refusal(
        lambda: install_course(source, workspace=workspace, context=alternate),
        "pin_conflict",
        "req-course-pin",
    )
    assert json.loads(lock_path.read_text()) == lock
    provenance.unlink()
    refusal(
        lambda: prepare_project(installed),
        "recovery_required",
        "req-record-replay-data",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("profile", "unknown"),
        ("contract_revision", "unknown"),
        ("candidate", "1.0.0-rc.2"),
        ("commit", "0" * 40),
    ],
)
def test_unknown_retained_context_preserves_everything(source, tmp_path, field, value):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=RC1)
    provenance = (
        workspace
        / ".agents/course-installations"
        / installed.course.identity[7:]
        / "minimal.json"
    )
    context = json.loads(provenance.read_text())
    context[field] = value
    provenance.write_text(json.dumps(context))
    before = {
        p.relative_to(workspace): p.read_bytes()
        for p in workspace.rglob("*")
        if p.is_file()
    }
    refusal(
        lambda: open_installed_course("minimal", workspace=workspace),
        "recovery_required",
        "req-record-replay-data",
    )
    assert before == {
        p.relative_to(workspace): p.read_bytes()
        for p in workspace.rglob("*")
        if p.is_file()
    }


def test_original_stable_installation_retains_original_interpretation(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    stable = FIXTURES / "examples/minimal"
    installed = install_course(stable, workspace=workspace)
    assert installed.course.context == ContractContext("1.0.0", None, "protected")
    provenance = (
        workspace
        / ".agents/course-installations"
        / installed.course.identity[7:]
        / "minimal.json"
    )
    assert json.loads(provenance.read_text()) == {
        "contract": "agentcourses",
        "commit": "80231c65ca5486413907a8c80663acf93da821f2",
    }
    assert open_installed_course("minimal", workspace=workspace) == installed


@pytest.mark.parametrize(
    "name", ["minimal", "quickstart", "starter-extension", "feedback-extension"]
)
def test_current_upstream_examples_read_through_public_api(name):
    course = open_course(FIXTURES / "host-attested-rc1/examples" / name, context=RC1)
    assert course.context == RC1
    assert course.summary["name"] == name
    assert course.lessons[-1].stage == "demonstrate"


@pytest.mark.parametrize(
    "field", ["candidate", "profile", "contract_revision", "commit"]
)
def test_missing_retained_context_never_infers_from_bytes(source, tmp_path, field):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=RC1)
    provenance = (
        workspace
        / ".agents/course-installations"
        / installed.course.identity[7:]
        / "minimal.json"
    )
    context = json.loads(provenance.read_text())
    del context[field]
    provenance.write_text(json.dumps(context))
    refusal(
        lambda: open_installed_course("minimal", workspace=workspace),
        "recovery_required",
        "req-record-replay-data",
    )


def test_lock_profile_must_match_retained_profile(source, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=RC1)
    lock_path = workspace / ".agents/courses.lock"
    lock = json.loads(lock_path.read_text())
    lock["courses"][0]["profile"] = "protected"
    lock_path.write_text(json.dumps(lock))
    refusal(
        lambda: prepare_project(installed),
        "recovery_required",
        "req-record-replay-data",
    )
    assert not (workspace / "minimal").exists()


@pytest.mark.parametrize(
    "context",
    [
        {},
        "host-attested",
        [],
        ContractContext("1.0.0-rc.1", "host-attested-rc1", []),
        ContractContext([], "host-attested-rc1", "host-attested"),
        ContractContext("1.0.0-rc.1", {}, "host-attested"),
    ],
)
def test_malformed_context_refuses_through_public_apis(source, tmp_path, context):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    refusal(lambda: open_course(source, context=context))
    refusal(lambda: install_course(source, workspace=workspace, context=context))
    assert list(workspace.iterdir()) == []


def test_definition_constructor_retains_original_positional_and_keyword_arguments():
    from tutr.course import CourseDefinition

    positional = CourseDefinition(
        "sha256:" + "1" * 64, {"name": "example"}, (), {}, "", ("own",), {}, None, ()
    )
    keywords = CourseDefinition(
        identity="sha256:" + "1" * 64,
        summary={"name": "example"},
        lessons=(),
        sections={},
        body="",
        project=("own",),
        metadata={},
        feedback=None,
        warnings=(),
    )
    assert positional == keywords
    assert positional.context == ContractContext("1.0.0", None, "protected")
    current = CourseDefinition(
        "sha256:" + "1" * 64,
        {"name": "example"},
        (),
        {},
        "",
        ("own",),
        {},
        None,
        (),
        context=RC1,
    )
    assert current.context == RC1
    assert current.summary == {"name": "example"}
