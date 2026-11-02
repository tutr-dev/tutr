"""Preview preparation captures authored bytes without changing learner state."""

import hashlib
import shutil
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from tutr._course.identity import Entry
from tutr._course.sources import ResolvedSource
from tutr._engine.upgrades import prepare_upgrade
from tutr._storage import CourseStore
from tutr.course import ContractContext, CourseError, install_course
from tutr.upgrade import (
    AcceptUpgrade,
    UpgradeBase,
    UpgradePreview,
    UpgradeProject,
    UpgradeTarget,
)

FIXTURE = Path(__file__).parent / "fixtures/tutr/minimal"


def setup(tmp_path, *, profile="host-attested", project=True):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(
        FIXTURE, workspace=workspace, context=ContractContext(profile=profile)
    )
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    if project:
        store.choose_project(
            installed,
            choice="own",
            destination=None,
            expected_revision=1,
            request_key="project",
        )
    (workspace / "learner.py").write_bytes(b"private learner work\n")
    source = tmp_path / "minimal"
    shutil.copytree(FIXTURE, source)
    course = source / "COURSE.md"
    course.write_text(course.read_text().replace("1.0.0", "0.5.0"))
    return workspace, store, source


def files(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def expected_digest(payloads):
    # Independent framing oracle for these regular UTF-8 fixture files.
    digest = hashlib.sha256(b"tutr-identity-1\n")
    for path in sorted(payloads, key=lambda value: value.encode("utf-8")):
        encoded = path.encode("utf-8")
        payload = payloads[path].replace(b"\r\n", b"\n")
        digest.update(b"f")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return "sha256:" + digest.hexdigest()


def prepare(store, source, **kwargs):
    current = store.read()
    return prepare_upgrade(
        source,
        current=current,
        expected_revision=current.revision,
        revalidate=store.read,
        **kwargs,
    )


def test_public_models_are_frozen_hashable_domain_values():
    project = UpgradeProject("own", ".")
    base = UpgradeBase("minimal", "sha256:old", 1, "host-attested", 2, project)
    target = UpgradeTarget(
        "minimal", "sha256:new", None, "local", None, "host-attested"
    )
    preview = UpgradePreview(
        base,
        target,
        2,
        ("position", "lessons", "calls", "objectives"),
        1,
        True,
        True,
        True,
        True,
        True,
    )
    assert preview.findings == ()
    assert {AcceptUpgrade(base, target): preview}[
        AcceptUpgrade(base, target)
    ] == preview
    with pytest.raises(FrozenInstanceError):
        project.path = "elsewhere"


def test_preview_exact_identity_and_consequences_without_writes(tmp_path):
    workspace, store, source = setup(tmp_path)
    before = files(workspace)
    current = store.read()
    captured = files(source)
    prepared = prepare(store, source)
    preview = prepared.preview
    assert preview.base == UpgradeBase(
        "minimal",
        expected_digest(files(FIXTURE)),
        1,
        "host-attested",
        2,
        UpgradeProject("own", "."),
    )
    assert preview.target == UpgradeTarget(
        "minimal",
        expected_digest(captured),
        "0.5.0",
        "local",
        None,
        "host-attested",
    )
    assert preview.next_generation == 2
    assert preview.archives_generation == 1
    assert preview.resets == ("position", "lessons", "calls", "objectives")
    assert preview.preserves_project is True
    assert preview.preserves_history is True
    assert preview.preserves_attribution is True
    assert preview.cancels_pending_evidence is True
    assert preview.can_accept is True
    assert preview.findings == ()
    assert files(workspace) == before
    assert store.read().record == current.record
    assert prepared.course.identity == preview.target.snapshot
    assert prepared.source == "local"
    assert prepared.commit is None
    assert "private learner work" not in repr(preview)


@pytest.mark.parametrize("change", ["edit", "delete"])
def test_captured_bytes_survive_original_source_change(tmp_path, change):
    workspace, store, source = setup(tmp_path)
    expected = files(source)
    prepared = prepare(store, source)
    if change == "edit":
        (source / "COURSE.md").write_bytes(b"destroyed")
    else:
        shutil.rmtree(source)
    assert {path: entry.payload for path, entry in prepared.entries.items()} == expected
    assert prepared.course.summary["version"] == "0.5.0"
    assert prepared.preview.target.snapshot == expected_digest(expected)
    with pytest.raises(TypeError):
        prepared.entries["COURSE.md"] = Entry("f", b"altered")
    with pytest.raises(FrozenInstanceError):
        prepared.entries["COURSE.md"].payload = b"altered"
    assert (workspace / "learner.py").read_bytes() == b"private learner work\n"


def test_git_capture_preserves_provenance_and_detaches_resolver_mapping(
    tmp_path, monkeypatch
):
    _, store, source = setup(tmp_path)
    payloads = files(source)
    entries = {path: Entry("f", payload) for path, payload in payloads.items()}
    selector = "gh:example/minimal@v2"
    commit = "a" * 40
    calls = []

    def resolve(value):
        calls.append(value)
        return ResolvedSource(entries, "minimal", selector, commit)

    monkeypatch.setattr("tutr._engine.upgrades.resolve", resolve)
    prepared = prepare(store, selector)
    entries.clear()
    assert calls == [selector]
    assert prepared.source == selector
    assert prepared.commit == commit
    assert prepared.preview.target.source == selector
    assert prepared.preview.target.commit == commit
    assert {path: entry.payload for path, entry in prepared.entries.items()} == payloads


@pytest.mark.parametrize("revision", [True, 1.0, "2", -1, 3])
def test_invalid_or_stale_revision_refuses_before_resolution(
    tmp_path, monkeypatch, revision
):
    _, store, source = setup(tmp_path)

    def unexpected_resolve(_):
        pytest.fail("A stale preview resolved a source")

    monkeypatch.setattr("tutr._engine.upgrades.resolve", unexpected_resolve)
    with pytest.raises(CourseError) as result:
        prepare_upgrade(
            source,
            current=store.read(),
            expected_revision=revision,
            revalidate=store.read,
        )
    assert result.value.code == "stale_revision"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("snapshot", "sha256:" + "a" * 64),
        ("generation", 2),
        ("generation", True),
        ("profile", "protected"),
        ("project", {"kind": "own", "path": "elsewhere"}),
        ("project", None),
    ],
)
def test_complete_base_is_rechecked_after_capture(tmp_path, field, value):
    workspace, store, source = setup(tmp_path)
    current = store.read()
    before = files(workspace)
    latest = replace(current, record={**current.record, field: value})
    with pytest.raises(CourseError) as result:
        prepare_upgrade(
            source,
            current=current,
            expected_revision=current.revision,
            revalidate=lambda: latest,
        )
    assert result.value.code == "stale_revision"
    assert files(workspace) == before


def test_revision_change_during_source_resolution_refuses_without_retention(tmp_path):
    workspace, store, source = setup(tmp_path)
    current = store.read()
    before = files(workspace)
    with pytest.raises(CourseError) as result:
        prepare_upgrade(
            source,
            current=current,
            expected_revision=current.revision,
            revalidate=lambda: replace(current, revision=current.revision + 1),
        )
    assert result.value.code == "stale_revision"
    assert files(workspace) == before


@pytest.mark.parametrize("version", [None, "1.0.0", "0.0.1"])
def test_version_is_optional_and_never_decides_upgrade(tmp_path, version):
    _, store, source = setup(tmp_path)
    course = source / "COURSE.md"
    text = course.read_text().replace("version: 0.5.0\n", "")
    if version is not None:
        text = text.replace("license:", f"version: {version}\nlicense:")
    course.write_text(text + "\nChanged authored explanation.\n")
    preview = prepare(store, source).preview
    assert preview.target.version == version
    assert preview.can_accept is True
    assert preview.next_generation == 2


def test_same_active_target_does_not_invent_a_generation(tmp_path):
    workspace, store, _ = setup(tmp_path)
    before = files(workspace)
    preview = prepare(store, FIXTURE).preview
    assert preview.can_accept is False
    assert [finding.code for finding in preview.findings] == ["upgrade-already-active"]
    assert preview.next_generation == preview.base.generation
    assert preview.resets == ()
    assert preview.cancels_pending_evidence is False
    assert files(workspace) == before


@pytest.mark.parametrize("profile", ["host-attested", "protected"])
def test_protected_target_is_nonaccepting_and_omitted_context_inherits(
    tmp_path, profile
):
    workspace, store, source = setup(tmp_path, profile=profile)
    before = files(workspace)
    prepared = prepare(store, source)
    assert prepared.preview.base.profile == profile
    assert prepared.preview.target.profile == profile
    assert prepared.course.context.profile == profile
    assert prepared.preview.can_accept is (profile == "host-attested")
    expected = ["upgrade-profile-unsupported"] if profile == "protected" else []
    assert [finding.code for finding in prepared.preview.findings] == expected
    assert files(workspace) == before


def test_explicit_protected_context_does_not_grant_authority(tmp_path):
    _, store, source = setup(tmp_path)
    preview = prepare(
        store, source, context=ContractContext(profile="protected")
    ).preview
    assert preview.target.profile == "protected"
    assert preview.can_accept is False
    assert [finding.code for finding in preview.findings] == [
        "upgrade-profile-unsupported"
    ]


def test_incompatible_selected_project_is_nonaccepting(tmp_path):
    workspace, store, source = setup(tmp_path)
    course = source / "COURSE.md"
    course.write_text(course.read_text().replace("- own", "- ./assets/project"))
    project_source = source / "assets/project"
    project_source.mkdir(parents=True)
    (project_source / "starter.py").write_bytes(b"authored project\n")
    before = files(workspace)
    preview = prepare(store, source).preview
    assert preview.can_accept is False
    assert [finding.code for finding in preview.findings] == [
        "upgrade-project-incompatible"
    ]
    assert preview.base.project == UpgradeProject("own", ".")
    assert files(workspace) == before


def test_different_course_is_nonaccepting(tmp_path):
    _, store, source = setup(tmp_path)
    course = source / "COURSE.md"
    course.write_text(course.read_text().replace("name: minimal", "name: another"))
    source = source.rename(source.with_name("another"))
    preview = prepare(store, source).preview
    assert preview.target.course == "another"
    assert preview.can_accept is False
    assert [finding.code for finding in preview.findings] == ["upgrade-course-mismatch"]


def test_invalid_course_uses_existing_validation_findings(tmp_path):
    workspace, store, source = setup(tmp_path)
    (source / "COURSE.md").write_text('---\nspec: "9.9"\n---\n')
    before = files(workspace)
    with pytest.raises(CourseError) as result:
        prepare(store, source)
    assert result.value.code == "invalid_course"
    assert [finding.code for finding in result.value.findings] == ["unsupported-spec"]
    assert files(workspace) == before


def test_preview_without_project_selection_keeps_none(tmp_path):
    _, store, source = setup(tmp_path, project=False)
    preview = prepare(store, source).preview
    assert preview.base.project is None
    assert preview.can_accept is True


@pytest.mark.parametrize("offered", ["./assets/project", "./assets/other"])
def test_copied_project_requires_exact_source_and_keeps_learner_files(
    tmp_path, offered
):
    original = tmp_path / "original/minimal"
    shutil.copytree(FIXTURE, original)
    course = original / "COURSE.md"
    course.write_text(course.read_text().replace("- own", "- ./assets/project"))
    assets = original / "assets/project"
    assets.mkdir(parents=True)
    (assets / "work.py").write_bytes(b"initial authored bytes\n")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(original, workspace=workspace)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.choose_project(
        installed,
        choice="./assets/project",
        destination="my-work",
        expected_revision=1,
        request_key="project",
    )
    learner = workspace / "my-work/work.py"
    learner.write_bytes(b"learner changed this\n")
    target = tmp_path / "target/minimal"
    shutil.copytree(original, target)
    target_course = target / "COURSE.md"
    target_course.write_text(
        target_course.read_text()
        .replace("1.0.0", "2.0.0")
        .replace("./assets/project", offered)
    )
    if offered != "./assets/project":
        shutil.copytree(target / "assets/project", target / "assets/other")
    (target / "assets/project/work.py").write_bytes(b"new authored bytes\n")
    before = files(workspace)
    preview = prepare(store, target).preview
    assert preview.base.project == UpgradeProject(
        "local", "my-work", "./assets/project"
    )
    assert preview.can_accept is (offered == "./assets/project")
    expected = [] if offered == "./assets/project" else ["upgrade-project-incompatible"]
    assert [finding.code for finding in preview.findings] == expected
    assert files(workspace) == before
    assert learner.read_bytes() == b"learner changed this\n"


def test_preview_leaves_pending_admission_and_authored_program_unexecuted(tmp_path):
    workspace, store, source = setup(tmp_path)
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=2,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=3,
        request_key="explain-step",
    )
    store.admit(
        "explain",
        lesson="finish",
        target="explain-back",
        expected_revision=4,
        request_key="pending-evidence",
    )
    marker = workspace / "authored-program-ran"
    (source / "never_execute.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
    )
    before = files(workspace)
    before_paths = {path.relative_to(workspace) for path in workspace.rglob("*")}
    preview = prepare(store, source).preview
    assert preview.cancels_pending_evidence is True
    assert files(workspace) == before
    assert {
        path.relative_to(workspace) for path in workspace.rglob("*")
    } == before_paths
    assert not marker.exists()
    assert b'"pending"' in before[".agents/records/minimal/admissions.json"]


@pytest.mark.parametrize(
    "context", [False, "protected", ContractContext(profile="bad")]
)
def test_invalid_context_refuses_without_resolving(tmp_path, monkeypatch, context):
    workspace, store, source = setup(tmp_path)
    before = files(workspace)

    def unexpected_resolve(_):
        pytest.fail("An invalid context resolved a source")

    monkeypatch.setattr("tutr._engine.upgrades.resolve", unexpected_resolve)
    with pytest.raises(CourseError) as result:
        prepare(store, source, context=context)
    assert result.value.code == "invalid_context"
    assert [finding.code for finding in result.value.findings] == [
        "req-contract-context"
    ]
    assert files(workspace) == before
