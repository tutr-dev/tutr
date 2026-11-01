"""Derived portable files follow the latest fully validated committed replay."""

import json
import shutil
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tutr._storage import CourseStore
from tutr.course import CourseError, Finding, install_course

FIXTURE = Path(__file__).parent / "fixtures/tutr/quickstart"
SCHEMA = json.loads(
    (
        Path(__file__).parent / "fixtures/contracts/0.1/schemas/progress.schema.json"
    ).read_text()
)


def setup_store(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(FIXTURE, workspace=workspace)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    return workspace, installed, store


def path(root):
    return root / ".agents/courses/quickstart/progress.json"


def progress(root):
    value = json.loads(path(root).read_bytes())
    Draft202012Validator(SCHEMA, format_checker=FormatChecker()).validate(value)
    assert set(value) <= {
        "spec",
        "course",
        "current",
        "project",
        "lessons",
        "calls",
        "objectives",
    }
    return value


def put(store, data, key):
    return store.append(data, expected_revision=store.read().revision, request_key=key)


def test_start_writes_exact_portable_projection(tmp_path):
    workspace, _, _ = setup_store(tmp_path)
    assert progress(workspace) == {
        "spec": "0.1",
        "course": {"name": "quickstart", "version": "1.0.0"},
        "current": "intro",
        "lessons": {},
        "calls": {},
        "objectives": {},
    }


def test_own_project_lesson_skip_and_finish_follow_committed_progress(tmp_path):
    workspace, installed, store = setup_store(tmp_path)
    store.choose_project(
        installed,
        choice="own",
        destination=None,
        expected_revision=1,
        request_key="project",
    )
    assert progress(workspace)["project"] == "own"
    for lesson in ("intro", "make", "finish"):
        put(store, {"kind": "lesson-started", "lesson": lesson}, lesson)
        assert progress(workspace)["current"] == lesson
        assert progress(workspace)["lessons"][lesson] == "in-progress"
        put(store, {"kind": "lesson-skipped", "lesson": lesson}, lesson + "-skip")
    assert progress(workspace) == {
        "spec": "0.1",
        "course": {"name": "quickstart", "version": "1.0.0"},
        "project": "own",
        "current": None,
        "lessons": {"intro": "skipped", "make": "skipped", "finish": "skipped"},
        "calls": {},
        "objectives": {},
    }


@pytest.mark.parametrize("damage", [None, b"{", b'{"spec":"0.1","answers":"private"}'])
def test_missing_malformed_and_forged_projection_rebuilt_from_replay(tmp_path, damage):
    workspace, _, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    expected = progress(workspace)
    if damage is None:
        path(workspace).unlink()
    else:
        path(workspace).write_bytes(damage)
    CourseStore.open(workspace, "quickstart")
    assert progress(workspace) == expected


@pytest.mark.parametrize("where", ["workspace", "project"])
def test_progress_tutr_never_wrote_is_kept_beside_the_projection_it_gives_way_to(
    tmp_path, where
):
    workspace = tmp_path / "workspace"
    (workspace / "app").mkdir(parents=True)
    target = path(workspace if where == "workspace" else workspace / "app")
    target.parent.mkdir(parents=True)
    brought = b'{"spec":"0.1","lessons":{"intro":"done","make":"done"}}\n'
    target.write_bytes(brought)
    installed = install_course(FIXTURE, workspace=workspace)
    store = CourseStore.open(workspace, "quickstart")
    assert target.read_bytes() == brought
    store.start(expected_revision=0, request_key="start")
    store.choose_project(
        installed,
        choice="own",
        destination="app",
        expected_revision=1,
        request_key="project",
    )
    # Later rewrites of Tutr's own projection keep no further copies.
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    CourseStore.open(workspace, "quickstart")
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}
    assert progress(target.parents[3]) == progress(workspace)
    kept = [item for item in target.parent.iterdir() if item != target]
    assert [item.read_bytes() for item in kept] == [brought]


def test_historical_retry_never_rolls_back_portable_state(tmp_path):
    workspace, _, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    expected = path(workspace).read_bytes()
    retried = store.start(expected_revision=0, request_key="start")
    assert retried.record["lessons"] == {}
    assert path(workspace).read_bytes() == expected


def test_missing_authority_preserves_portable_projection(tmp_path):
    workspace, _, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "finish"}, "lesson")
    put(
        store,
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        "step",
    )
    admission = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=3
    )
    store.submit(admission, {"met": 2, "of": 3}, request_key="explain")
    expected = path(workspace).read_bytes()
    (workspace / ".agents/records/quickstart/admissions.json").unlink()
    with pytest.raises(CourseError, match="authority"):
        CourseStore.open(workspace, "quickstart")
    assert path(workspace).read_bytes() == expected


def test_copy_mirrors_portable_project_choice_and_omits_deleted_project(tmp_path):
    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    manifest = source / "COURSE.md"
    manifest.write_text(
        manifest.read_text().replace("project:\n- own", "project: [own, ./starter]")
    )
    (source / "starter").mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    store.choose_project(
        installed,
        choice="./starter",
        destination="work",
        expected_revision=1,
        request_key="project",
    )
    assert progress(workspace)["project"] == "./starter"
    assert progress(workspace / "work") == progress(workspace)
    shutil.rmtree(workspace / "work")
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    assert not (workspace / "work").exists()
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}


def test_protected_raw_reports_never_settle_objectives_without_a_verifier(tmp_path):
    from tutr.course import ContractContext

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(
        FIXTURE, workspace=workspace, context=ContractContext(profile="protected")
    )
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    put(store, {"kind": "lesson-started", "lesson": "finish"}, "lesson")
    with pytest.raises(CourseError) as report:
        put(
            store,
            {
                "kind": "check-run",
                "lesson": "finish",
                "check": "final-check",
                "result": "pass",
                "evidence": "checked",
            },
            "check",
        )
    assert report.value.code == "invalid_action"
    put(
        store,
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        "step",
    )
    with pytest.raises(CourseError) as judgement:
        put(
            store,
            {"kind": "explain-judged", "lesson": "finish", "met": 3, "of": 3},
            "explain",
        )
    assert judgement.value.code == "invalid_action"
    assert store.read().record["objectives"] == []


@pytest.mark.parametrize("ownership", ["learner", "tutor", "unverified", "open"])
def test_pass_exports_only_settled_objectives_and_authorised_call_attribution(
    tmp_path, ownership
):
    workspace, _, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "finish"}, "lesson")
    put(
        store,
        {"kind": "call-put", "lesson": "finish", "call": "choose-check"},
        "call-put",
    )
    assert progress(workspace)["calls"] == {}
    if ownership != "open":
        admitted = store.admit(
            "call",
            lesson="finish",
            target="choose-check",
            expected_revision=store.read().revision,
        )
        store.submit(admitted, {"by": ownership}, request_key="decision")
    admitted = store.admit(
        "check",
        lesson="finish",
        target="final-check",
        expected_revision=store.read().revision,
    )
    store.submit(
        admitted, {"result": "pass", "evidence": "checked"}, request_key="check"
    )
    put(
        store,
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        "step",
    )
    admitted = store.admit(
        "explain",
        lesson="finish",
        target="explain-back",
        expected_revision=store.read().revision,
    )
    store.submit(admitted, {"met": 2, "of": 3}, request_key="explain")
    completed = put(store, {"kind": "lesson-completed", "lesson": "finish"}, "complete")
    at = completed.event["at"]
    assert progress(workspace) == {
        "spec": "0.1",
        "course": {"name": "quickstart", "version": "1.0.0"},
        "current": "intro",
        "lessons": {"finish": "done"},
        "calls": {"choose-check": ownership}
        if ownership in {"learner", "tutor"}
        else {},
        "objectives": {
            "agent-passes": {"evidence": "checked", "at": at},
            "agent-explained": {"evidence": "explained", "at": at},
        }
        if ownership == "learner"
        else {},
    }
    payload = path(workspace).read_text()
    for private in (
        "snapshot",
        "generation",
        "admission",
        "consent",
        "history",
        "provenance",
        "request_key",
        "sha256:",
        "answer",
        "conversation",
    ):
        assert private not in payload


@pytest.mark.parametrize("point", ["journal", "before-progress", "after-progress"])
def test_recovery_after_commit_interruption_rebuilds_latest_portable_projection(
    tmp_path, monkeypatch, point
):
    from tutr._storage import portable
    from tutr._storage import store as storage

    workspace, _, store = setup_store(tmp_path)
    original = path(workspace).read_bytes()
    append = storage.append_bytes
    atomic = portable.atomic_progress

    def interrupted_append(*args, **kwargs):
        append(*args, **kwargs)
        raise OSError("crash after journal fsync")

    def interrupted_progress(target, value, **kwargs):
        if point == "after-progress":
            atomic(target, value, **kwargs)
        raise OSError("crash around progress replacement")

    with monkeypatch.context() as patch:
        if point == "journal":
            patch.setattr(storage, "append_bytes", interrupted_append)
        else:
            patch.setattr(portable, "atomic_progress", interrupted_progress)
        with pytest.raises(CourseError) as interrupted:
            put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
        assert interrupted.value.code == "recovery_required"
    assert (path(workspace).read_bytes() == original) == (point != "after-progress")
    recovered = CourseStore.open(workspace, "quickstart")
    assert recovered.read().revision == 2
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}
    before = path(workspace).read_bytes()
    assert (
        recovered.append(
            {"kind": "lesson-started", "lesson": "intro"},
            expected_revision=1,
            request_key="lesson",
        ).revision
        == 2
    )
    assert path(workspace).read_bytes() == before


def test_versionless_course_and_upgrade_retry_keep_latest_portable_state(tmp_path):
    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    manifest = source / "COURSE.md"
    manifest.write_text(manifest.read_text().replace("version: 1.0.0\n", ""))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    assert progress(workspace)["course"] == {"name": "quickstart"}
    manifest.write_text(
        manifest.read_text().replace("license:", "version: 2.0.0\nlicense:")
    )
    store.upgrade(source, expected_revision=1, request_key="upgrade")
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    before = path(workspace).read_bytes()
    historical = store.upgrade(source, expected_revision=1, request_key="upgrade")
    assert historical.record["lessons"] == {}
    assert path(workspace).read_bytes() == before
    assert progress(workspace)["course"] == {"name": "quickstart", "version": "2.0.0"}


@pytest.mark.parametrize(
    "component",
    [
        ".agents/courses",
        ".agents/courses/quickstart",
        ".agents/courses/quickstart/progress.json",
    ],
)
def test_unsafe_portable_target_refuses_without_following_outside_workspace(
    tmp_path, component
):
    workspace, _, store = setup_store(tmp_path)
    target = workspace / component
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "progress.json"
    marker.write_bytes(b"private outside bytes")
    if target.is_dir():
        shutil.rmtree(target)
        target.symlink_to(outside, target_is_directory=True)
    else:
        target.unlink()
        target.symlink_to(marker)
    journal = workspace / ".agents/records/quickstart/events.jsonl"
    before = journal.read_bytes()
    with pytest.raises(CourseError) as refused:
        store.append(
            {"kind": "lesson-started", "lesson": "intro"},
            expected_revision=1,
            request_key="lesson",
        )
    assert refused.value.code == "recovery_required"
    assert journal.read_bytes() == before
    assert marker.read_bytes() == b"private outside bytes"


def test_all_mirror_paths_preflight_before_repairing_canonical_progress(tmp_path):
    workspace, installed, store = setup_store(tmp_path)
    project = workspace / "project"
    project.mkdir()
    store.choose_project(
        installed,
        choice="own",
        destination="project",
        expected_revision=1,
        request_key="project",
    )
    assert progress(project) == progress(workspace)
    canonical = path(workspace)
    canonical.write_bytes(b"malformed canonical must survive refusal")
    shutil.rmtree(project / ".agents")
    outside = tmp_path / "outside"
    outside.mkdir()
    (project / ".agents").symlink_to(outside, target_is_directory=True)
    with pytest.raises(CourseError):
        CourseStore.open(workspace, "quickstart")
    assert canonical.read_bytes() == b"malformed canonical must survive refusal"
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("damage", ["missing-source", "profile"])
def test_replay_refusal_preserves_derived_progress(tmp_path, damage):
    workspace, installed, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    before = path(workspace).read_bytes()
    if damage == "missing-source":
        shutil.rmtree(installed.snapshot)
    else:
        retained = next((workspace / ".agents/course-installations").rglob("*.json"))
        value = json.loads(retained.read_bytes())
        value["profile"] = "protected"
        retained.write_text(json.dumps(value))
    with pytest.raises(CourseError):
        CourseStore.open(workspace, "quickstart")
    assert path(workspace).read_bytes() == before


def test_upgrade_frames_event_and_validates_prospective_lock_before_retaining(
    tmp_path, monkeypatch
):
    from tutr._course.install import paths
    from tutr.course import open_course

    workspace, _, store = setup_store(tmp_path)
    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    manifest = source / "COURSE.md"
    manifest.write_text(
        manifest.read_text().replace("version: 1.0.0", "version: 2.0.0")
    )
    target = open_course(source)
    retained, provenance = paths(workspace, "quickstart", target.identity)
    before = path(workspace).read_bytes()

    # This simulates a framing failure before any retained target side effect.
    def oversized(*args, **kwargs):
        raise CourseError(
            "invalid_action", Finding("framing", "events.jsonl", "Too large")
        )

    monkeypatch.setattr("tutr._storage.store.pending_event", oversized)
    with pytest.raises(CourseError):
        store.upgrade(source, expected_revision=1, request_key="upgrade")
    assert not retained.exists()
    assert not provenance.exists()
    assert path(workspace).read_bytes() == before


@pytest.mark.parametrize("without_calls", [False, True])
def test_protected_reports_in_historical_journal_never_create_completion_credit(
    tmp_path, without_calls
):
    from tutr.course import ContractContext

    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    if without_calls:
        lesson = source / "learn/finish/LESSON.md"
        lesson.write_text(
            lesson.read_text().replace(
                "calls:\n- id: choose-check\n"
                "  ask: Which behaviour will the final check protect?\n",
                "",
            )
        )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(
        source, workspace=workspace, context=ContractContext(profile="protected")
    )
    store = CourseStore.open(workspace, "quickstart")
    started = store.start(expected_revision=0, request_key="start")
    events = workspace / ".agents/records/quickstart/events.jsonl"
    raw = [
        {"kind": "lesson-started", "lesson": "finish"},
        {
            "kind": "check-run",
            "lesson": "finish",
            "check": "final-check",
            "result": "pass",
            "evidence": "checked",
        },
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        {"kind": "explain-judged", "lesson": "finish", "met": 3, "of": 3},
        {"kind": "lesson-completed", "lesson": "finish"},
    ]
    with events.open("ab") as output:
        for event in raw:
            output.write(
                json.dumps(
                    {
                        **event,
                        "at": "2026-10-30T12:00:00Z",
                        "snapshot": started.record["snapshot"],
                        "generation": 1,
                    }
                ).encode()
                + b"\n"
            )
    recovered = CourseStore.open(workspace, "quickstart").read()
    assert recovered.record["lessons"]["finish"]["status"] == "started"
    assert recovered.record["objectives"] == []
    assert progress(workspace)["objectives"] == {}


def test_missing_committed_admission_profile_refuses_and_preserves_progress(tmp_path):
    workspace, _, store = setup_store(tmp_path)
    put(store, {"kind": "lesson-started", "lesson": "finish"}, "lesson")
    admitted = store.admit(
        "check", lesson="finish", target="final-check", expected_revision=2
    )
    store.submit(
        admitted, {"result": "pass", "evidence": "checked"}, request_key="check"
    )
    before = path(workspace).read_bytes()
    authority = workspace / ".agents/records/quickstart/admissions.json"
    value = json.loads(authority.read_bytes())
    value["bindings"][admitted.occurrence].pop("profile")
    authority.write_text(json.dumps(value))
    with pytest.raises(CourseError) as refused:
        CourseStore.open(workspace, "quickstart")
    assert refused.value.code == "recovery_required"
    assert path(workspace).read_bytes() == before


@pytest.mark.parametrize("mode", ["workspace", "nested", "linked"])
def test_portable_files_use_actual_selected_project_git_exclusions(tmp_path, mode):
    import subprocess

    workspace, installed, store = setup_store(tmp_path)

    def git(root, *args):
        return subprocess.run(
            ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    if mode == "workspace":
        project = workspace
        git(project, "init")
    elif mode == "nested":
        project = workspace / "project"
        project.mkdir()
        git(project, "init")
    else:
        origin = tmp_path / "origin"
        origin.mkdir()
        git(origin, "init")
        git(
            origin,
            "-c",
            "user.name=Proof",
            "-c",
            "user.email=proof@example.test",
            "commit",
            "--allow-empty",
            "-m",
            "Initial",
        )
        project = workspace / "project"
        git(origin, "worktree", "add", str(project))
    exclusion = Path(git(project, "rev-parse", "--git-path", "info/exclude"))
    if not exclusion.is_absolute():
        exclusion = project / exclusion
    original = b"# existing personal exclusion\nprivate.txt"  # preserve final byte too
    exclusion.write_bytes(original)
    selected = "." if mode == "workspace" else "project"
    store.choose_project(
        installed,
        choice="own",
        destination=selected,
        expected_revision=1,
        request_key="project",
    )
    assert progress(project) == progress(workspace)
    after = exclusion.read_bytes()
    assert after.startswith(original + b"\n")
    assert after.splitlines().count(b".agents/courses/") == 1
    assert (
        git(project, "check-ignore", ".agents/courses/quickstart/progress.json")
        == ".agents/courses/quickstart/progress.json"
    )
    CourseStore.open(workspace, "quickstart")
    assert exclusion.read_bytes() == after


def test_mirror_interruption_repairs_both_files_from_latest_journal(
    tmp_path, monkeypatch
):
    from tutr._storage import portable

    workspace, installed, store = setup_store(tmp_path)
    project = workspace / "project"
    project.mkdir()
    store.choose_project(
        installed,
        choice="own",
        destination="project",
        expected_revision=1,
        request_key="project",
    )
    atomic = portable.atomic_progress

    def partial(target, value, **kwargs):
        if target == path(project):
            raise OSError("crash before mirror replace")
        atomic(target, value, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(portable, "atomic_progress", partial)
        with pytest.raises(CourseError):
            put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}
    assert progress(project)["lessons"] == {}
    CourseStore.open(workspace, "quickstart")
    assert progress(project) == progress(workspace)


@pytest.mark.parametrize(
    "key,value", [("candidate", "0.1"), ("contract_revision", "0.1"), ("spec", "1.0")]
)
def test_old_installation_context_is_refused_without_rewriting_progress(
    tmp_path, key, value
):
    workspace, _, _ = setup_store(tmp_path)
    before = path(workspace).read_bytes()
    retained = next((workspace / ".agents/course-installations").rglob("*.json"))
    context = json.loads(retained.read_bytes())
    context[key] = value
    retained.write_text(json.dumps(context))
    with pytest.raises(CourseError) as refused:
        CourseStore.open(workspace, "quickstart")
    assert refused.value.code == "recovery_required"
    assert path(workspace).read_bytes() == before


def test_prospective_lock_failure_precedes_retention_and_journal_commit(
    tmp_path, monkeypatch
):
    from jsonschema import ValidationError

    from tutr._course.install import paths
    from tutr._storage import store as storage
    from tutr.course import open_course

    workspace, _, store = setup_store(tmp_path)
    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    manifest = source / "COURSE.md"
    manifest.write_text(
        manifest.read_text().replace("version: 1.0.0", "version: 2.0.0")
    )
    target = open_course(source)
    retained, provenance = paths(workspace, "quickstart", target.identity)
    before = path(workspace).read_bytes()
    journal = workspace / ".agents/records/quickstart/events.jsonl"
    committed = journal.read_bytes()
    validate = storage.validate_lock

    def reject_target(lock):
        if lock["courses"][0]["identity"] == target.identity:
            raise ValidationError("invalid prospective pin")
        validate(lock)

    monkeypatch.setattr(storage, "validate_lock", reject_target)
    with pytest.raises(CourseError) as refused:
        store.upgrade(source, expected_revision=1, request_key="upgrade")
    assert refused.value.code == "recovery_required"
    assert not retained.exists()
    assert not provenance.exists()
    assert journal.read_bytes() == committed
    assert path(workspace).read_bytes() == before


def test_copied_git_project_mirrors_progress_and_excludes_it_in_its_own_checkout(
    tmp_path, monkeypatch
):
    import subprocess

    from tutr._course.identity import Entry
    from tutr._course.sources import ResolvedSource

    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    option = "git+https://example.com/project@v1"
    manifest = source / "COURSE.md"
    manifest.write_text(
        manifest.read_text().replace("project:\n- own", f"project: {option}")
    )
    repository = tmp_path / "fetched"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", repository], check=True)
    (repository / ".git/info/exclude").write_bytes(b"# personal\nprivate.txt\n")
    metadata = {
        item.relative_to(repository).as_posix(): item.read_bytes()
        for item in (repository / ".git").rglob("*")
        if item.is_file()
    }
    directories = frozenset(
        [".git"]
        + [
            item.relative_to(repository).as_posix()
            for item in (repository / ".git").rglob("*")
            if item.is_dir()
        ]
    )

    def fetch(choice, *, project):
        assert choice == option and project
        return ResolvedSource(
            {"plan.md": Entry("f", b"starter plan\n", False, None)},
            "project",
            option,
            "a" * 40,
            metadata,
            directories,
        )

    monkeypatch.setattr("tutr._course.prepare.fetch_git", fetch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace)
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    store.choose_project(
        installed,
        choice=option,
        destination="copied",
        expected_revision=1,
        request_key="project",
    )
    copied = workspace / "copied"
    assert progress(copied) == progress(workspace)
    assert progress(copied)["project"] == option
    excluded = subprocess.run(
        [
            "git",
            "-C",
            copied,
            "check-ignore",
            ".agents/courses/quickstart/progress.json",
        ],
        check=True,
        capture_output=True,
    )
    assert excluded.stdout.strip() == b".agents/courses/quickstart/progress.json"
    assert (
        (copied / ".git/info/exclude")
        .read_bytes()
        .startswith(b"# personal\nprivate.txt\n")
    )


def test_project_deleted_after_commit_is_not_recreated_by_pending_mirror(
    tmp_path, monkeypatch
):
    from tutr._storage import store as storage

    workspace, installed, store = setup_store(tmp_path)
    project = workspace / "project"
    project.mkdir()
    store.choose_project(
        installed,
        choice="own",
        destination="project",
        expected_revision=1,
        request_key="project",
    )
    append = storage.append_bytes

    def delete_project_after_commit(*args, **kwargs):
        append(*args, **kwargs)
        shutil.rmtree(project)

    monkeypatch.setattr(storage, "append_bytes", delete_project_after_commit)
    result = put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
    assert result.revision == 3
    assert not project.exists()
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}


@pytest.mark.parametrize("change", ["deleted", "symlink"])
def test_project_changed_immediately_before_atomic_mirror_never_escapes_or_recreates(
    tmp_path, monkeypatch, change
):
    from tutr._storage import portable

    workspace, installed, store = setup_store(tmp_path)
    project = workspace / "project"
    project.mkdir()
    store.choose_project(
        installed,
        choice="own",
        destination="project",
        expected_revision=1,
        request_key="project",
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "private.txt"
    marker.write_bytes(b"private outside bytes")
    atomic = portable.atomic_progress

    def changed_before_replace(target, value, **kwargs):
        if target == path(project):
            shutil.rmtree(project)
            if change == "symlink":
                project.symlink_to(outside, target_is_directory=True)
        atomic(target, value, **kwargs)

    monkeypatch.setattr(portable, "atomic_progress", changed_before_replace)
    if change == "symlink":
        with pytest.raises(CourseError) as refused:
            put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
        assert refused.value.code == "recovery_required"
    else:
        put(store, {"kind": "lesson-started", "lesson": "intro"}, "lesson")
        assert not project.exists()
    assert marker.read_bytes() == b"private outside bytes"
    assert list(outside.iterdir()) == [marker]
    assert progress(workspace)["lessons"] == {"intro": "in-progress"}
