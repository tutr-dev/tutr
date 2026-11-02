"""Prepared upgrades commit captured bytes and replay bound historical retries."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from tutr._course.identity import Entry
from tutr._course.install import paths
from tutr._engine.upgrades import prepare_upgrade
from tutr._storage import CourseStore
from tutr.course import CourseError, install_course

FIXTURE = Path(__file__).parent / "fixtures/tutr/minimal"


def setup(tmp_path, *, copied=False):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    original = FIXTURE
    if copied:
        original = tmp_path / "original/minimal"
        shutil.copytree(FIXTURE, original)
        manifest = original / "COURSE.md"
        manifest.write_text(manifest.read_text().replace("- own", "- ./assets/project"))
        assets = original / "assets/project"
        assets.mkdir(parents=True)
        (assets / "work.py").write_bytes(b"initial authored project")
    installed = install_course(original, workspace=workspace)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.choose_project(
        installed,
        choice="./assets/project" if copied else "own",
        destination="my-work" if copied else None,
        expected_revision=1,
        request_key="project",
    )
    source = tmp_path / "minimal"
    shutil.copytree(original, source)
    manifest = source / "COURSE.md"
    manifest.write_text(manifest.read_text().replace("1.0.0", "2.0.0"))
    current = store.read()
    prepared = prepare_upgrade(
        source,
        current=current,
        expected_revision=current.revision,
        revalidate=store.read,
    )
    return workspace, store, source, prepared


def accept(store, prepared, **kwargs):
    return store.upgrade_prepared(
        prepared.preview.base,
        prepared.preview.target,
        prepared=prepared,
        expected_revision=prepared.preview.base.revision,
        request_key="upgrade",
        **kwargs,
    )


def files(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_accept_uses_captured_bytes_after_source_disappears(tmp_path, monkeypatch):
    workspace, store, source, prepared = setup(tmp_path)
    (workspace / "learner.py").write_bytes(b"private learner code")
    shutil.rmtree(source)
    monkeypatch.setattr(
        "tutr._course.sources.resolve",
        lambda *_: pytest.fail("acceptance must never resolve source"),
    )
    result = accept(store, prepared)
    assert result.revision == 3
    assert result.record["generation"] == 2
    assert result.record["snapshot"] == prepared.preview.target.snapshot
    assert result.record["project"] == {"kind": "own", "path": "."}
    assert result.record["history"][0]["profile"] == "host-attested"
    assert result.record["lessons"] == {}
    assert (workspace / "learner.py").read_bytes() == b"private learner code"
    retained, _ = paths(workspace, "minimal", prepared.preview.target.snapshot)
    assert (retained / "COURSE.md").read_bytes() == prepared.entries[
        "COURSE.md"
    ].payload


def test_restart_retry_without_plan_returns_original_without_portable_rollback(
    tmp_path,
):
    workspace, store, source, prepared = setup(tmp_path)
    original = accept(store, prepared)
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=3,
        request_key="later",
    )
    shutil.rmtree(source)
    reopened = CourseStore.open(workspace, "minimal")
    before = files(workspace)
    retry = reopened.upgrade_prepared(
        prepared.preview.base,
        prepared.preview.target,
        expected_revision=2,
        request_key="upgrade",
    )
    assert retry.record == original.record
    assert retry.revision == original.revision
    assert files(workspace) == before
    assert reopened.read().revision == 4


@pytest.mark.parametrize(
    "field,value",
    [
        ("revision", 1),
        ("generation", 2),
        ("snapshot", "sha256:" + "0" * 64),
        ("profile", "protected"),
        ("project", None),
    ],
)
def test_committed_key_binds_entire_original_base(tmp_path, field, value):
    workspace, store, _, prepared = setup(tmp_path)
    accept(store, prepared)
    base = replace(prepared.preview.base, **{field: value})
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            base,
            prepared.preview.target,
            expected_revision=base.revision,
            request_key="upgrade",
        )
    assert caught.value.code == "request_conflict"
    assert files(workspace) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", "3.0.0"),
        ("source", "gh:example/course@v2"),
        ("commit", "a" * 40),
        ("profile", "protected"),
        ("snapshot", "sha256:" + "0" * 64),
        ("course", "another"),
    ],
)
def test_committed_key_binds_entire_target(tmp_path, field, value):
    workspace, store, _, prepared = setup(tmp_path)
    accept(store, prepared)
    target = replace(prepared.preview.target, **{field: value})
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            prepared.preview.base,
            target,
            expected_revision=2,
            request_key="upgrade",
        )
    assert caught.value.code == "request_conflict"
    assert files(workspace) == before


@pytest.mark.parametrize("field,value", [("revision", True), ("generation", True)])
def test_forged_base_types_refuse_before_storage_io(
    tmp_path, monkeypatch, field, value
):
    _, store, _, prepared = setup(tmp_path)
    monkeypatch.setattr(store, "_locked", lambda: pytest.fail("no storage I/O"))
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            replace(prepared.preview.base, **{field: value}),
            prepared.preview.target,
            prepared=prepared,
            expected_revision=2,
            request_key="upgrade",
        )
    assert caught.value.code == "invalid_action"


@pytest.mark.parametrize("forgery", ["bytes", "course", "source", "commit"])
def test_captured_target_is_validated_not_trusted_by_identity(tmp_path, forgery):
    workspace, store, _, prepared = setup(tmp_path)
    if forgery == "bytes":
        prepared = replace(
            prepared,
            entries={**prepared.entries, "extra.txt": Entry("f", b"different bytes")},
        )
    elif forgery == "course":
        prepared = replace(prepared, course=replace(prepared.course, lessons=()))
    elif forgery == "source":
        prepared = replace(prepared, source="gh:example/course")
    else:
        prepared = replace(prepared, commit="f" * 40)
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        accept(store, prepared)
    assert caught.value.code == "invalid_action"
    assert files(workspace) == before


def test_fresh_accept_requires_plan_and_strict_expected_revision(tmp_path):
    workspace, store, _, prepared = setup(tmp_path)
    before = files(workspace)
    for revision in (True, 1):
        with pytest.raises(CourseError) as caught:
            store.upgrade_prepared(
                prepared.preview.base,
                prepared.preview.target,
                prepared=prepared,
                expected_revision=revision,
                request_key="upgrade",
            )
        assert caught.value.code == "stale_revision"
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            prepared.preview.base,
            prepared.preview.target,
            expected_revision=2,
            request_key="upgrade",
        )
    assert caught.value.code == "invalid_action"
    assert files(workspace) == before


@pytest.mark.parametrize("cut", ["framing", "lock", "portable"])
def test_preflight_failure_precedes_retention(tmp_path, monkeypatch, cut):
    workspace, store, _, prepared = setup(tmp_path)
    import tutr._storage.store as storage
    from tutr.course import Finding

    def fail(*args, **kwargs):
        raise CourseError("recovery_required", Finding("cut", ".", "Preflight refused"))

    if cut == "framing":
        monkeypatch.setattr(storage, "pending_event", fail)
    elif cut == "lock":
        monkeypatch.setattr(store, "_check_lock_entry", fail)
    else:
        original = storage.progress_files

        def prospective(root, course, record):
            if course.identity == prepared.preview.target.snapshot:
                fail()
            return original(root, course, record)

        monkeypatch.setattr(storage, "progress_files", prospective)
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        accept(store, prepared)
    assert caught.value.code == "recovery_required"
    assert files(workspace) == before


@pytest.mark.parametrize("bad", [True, 1])
def test_source_wrapper_same_snapshot_checks_revision_before_resolution(
    tmp_path, monkeypatch, bad
):
    _, store, _, _ = setup(tmp_path)
    monkeypatch.setattr(
        "tutr._course.sources.resolve", lambda *_: pytest.fail("stale source I/O")
    )
    with pytest.raises(CourseError) as caught:
        store.upgrade(FIXTURE, expected_revision=bad, request_key="noop")
    assert caught.value.code == "stale_revision"


def test_legacy_source_wrapper_requires_source_but_prepared_retry_does_not(tmp_path):
    workspace, store, source, prepared = setup(tmp_path)
    original = accept(store, prepared)
    shutil.rmtree(source)
    reopened = CourseStore.open(workspace, "minimal")
    with pytest.raises(CourseError) as caught:
        reopened.upgrade(source, expected_revision=2, request_key="upgrade")
    assert caught.value.code == "invalid_source"
    retry = reopened.upgrade_prepared(
        prepared.preview.base,
        prepared.preview.target,
        expected_revision=2,
        request_key="upgrade",
    )
    assert retry.record == original.record
    assert retry.revision == original.revision


@pytest.mark.parametrize(
    "cut",
    ["append", "pin", "record", "portable-workspace", "portable-project", "control"],
)
def test_durable_event_recovers_target_after_each_derived_cut(
    tmp_path, monkeypatch, cut
):
    workspace, store, source, prepared = setup(tmp_path, copied=True)
    learner = workspace / "my-work/work.py"
    learner.write_bytes(b"learner revised project")
    import tutr._storage.portable as portable
    import tutr._storage.store as storage

    def crashed():
        raise OSError("simulated interruption")

    with monkeypatch.context() as patch:
        if cut == "append":
            original = storage.append_bytes

            def append(*args, **kwargs):
                original(*args, **kwargs)
                crashed()

            patch.setattr(storage, "append_bytes", append)
        elif cut == "pin":
            original = store._repair_lock

            def repair(replay):
                original(replay)
                if replay.record["generation"] == 2:
                    crashed()

            patch.setattr(store, "_repair_lock", repair)
        elif cut.startswith("portable-"):
            original = portable.atomic_progress

            def write(path, value, **kwargs):
                original(path, value, **kwargs)
                expected_root = (
                    workspace if cut == "portable-workspace" else workspace / "my-work"
                )
                if (
                    value["course"]["version"] == "2.0.0"
                    and path == expected_root / ".agents/courses/minimal/progress.json"
                ):
                    crashed()

            patch.setattr(portable, "atomic_progress", write)
        else:
            original = storage.atomic_json

            def write(path, value, **kwargs):
                original(path, value, **kwargs)
                if path.name == cut + ".json" and (
                    value.get("generation") == 2 or value.get("revision") == 3
                ):
                    crashed()

            patch.setattr(storage, "atomic_json", write)
        with pytest.raises(CourseError) as caught:
            accept(store, prepared)
        assert caught.value.code == "recovery_required"
    shutil.rmtree(source)
    recovered = CourseStore.open(workspace, "minimal")
    current = recovered.read()
    assert current.revision == 3
    assert current.record["generation"] == 2
    assert current.record["snapshot"] == prepared.preview.target.snapshot
    assert len(current.record["history"]) == 1
    pin = json.loads((workspace / ".agents/courses.lock").read_bytes())["courses"][0]
    assert pin["identity"] == current.record["snapshot"]
    portable_value = json.loads(
        (workspace / ".agents/courses/minimal/progress.json").read_bytes()
    )
    assert portable_value["course"]["version"] == "2.0.0"
    assert (
        recovered.upgrade_prepared(
            prepared.preview.base,
            prepared.preview.target,
            expected_revision=2,
            request_key="upgrade",
        ).revision
        == 3
    )


@pytest.mark.parametrize("key", ["", True, "bad key"])
def test_same_snapshot_refuses_bad_key_before_source_io(tmp_path, monkeypatch, key):
    _, store, _, _ = setup(tmp_path)
    monkeypatch.setattr(
        "tutr._course.sources.resolve", lambda *_: pytest.fail("bad key source I/O")
    )
    with pytest.raises(CourseError) as caught:
        store.upgrade(FIXTURE, expected_revision=2, request_key=key)
    assert caught.value.code == "invalid_action"


def test_fresh_same_snapshot_is_a_checked_noop(tmp_path):
    workspace, store, _, _ = setup(tmp_path)
    before = files(workspace)
    result = store.upgrade(FIXTURE, expected_revision=2, request_key="noop")
    assert result.revision == 2
    assert result.record["generation"] == 1
    assert files(workspace) == before


@pytest.mark.parametrize("cut", ["materialise", "rename", "provenance"])
def test_uncommitted_retention_never_promotes_or_overwrites_orphan(
    tmp_path, monkeypatch, cut
):
    workspace, store, _, prepared = setup(tmp_path)
    import tutr._storage.transitions as transitions

    retained, provenance = paths(workspace, "minimal", prepared.preview.target.snapshot)
    before = store.read()
    with monkeypatch.context() as patch:
        if cut == "materialise":
            original = transitions.materialise

            def materialise(*args):
                original(*args)
                raise OSError("cut after materialisation")

            patch.setattr(transitions, "materialise", materialise)
        elif cut == "rename":
            original = transitions.os.rename

            def rename(source, destination):
                original(source, destination)
                if destination == retained:
                    raise OSError("cut after retained rename")

            patch.setattr(transitions.os, "rename", rename)
        else:
            original = transitions.atomic_json

            def write(path, *args, **kwargs):
                original(path, *args, **kwargs)
                if path == provenance:
                    raise OSError("cut after provenance")

            patch.setattr(transitions, "atomic_json", write)
        with pytest.raises(CourseError) as caught:
            accept(store, prepared)
        assert caught.value.code == "recovery_required"
    reopened = CourseStore.open(workspace, "minimal")
    assert reopened.read().record == before.record
    assert reopened.read().revision == before.revision
    if cut == "rename":
        assert retained.is_dir()
        assert not provenance.exists()
        orphan = files(retained)
        with pytest.raises(CourseError) as caught:
            accept(reopened, prepared)
        assert caught.value.code == "recovery_required"
        assert files(retained) == orphan
        assert not provenance.exists()
    else:
        assert accept(reopened, prepared).record["generation"] == 2


@pytest.mark.parametrize("forgery", [object(), None, {"course": "fake"}])
def test_untyped_private_capture_refuses_boundedly(tmp_path, forgery):
    workspace, store, _, prepared = setup(tmp_path)
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            prepared.preview.base,
            prepared.preview.target,
            prepared=forgery,
            expected_revision=2,
            request_key="upgrade",
        )
    assert caught.value.code == "invalid_action"
    assert files(workspace) == before


def test_copied_project_unsafe_progress_path_refuses_before_retention(tmp_path):
    workspace, store, _, prepared = setup(tmp_path, copied=True)
    target = workspace / "my-work/.agents/courses/minimal/progress.json"
    outside = tmp_path / "outside.json"
    outside.write_bytes(b"outside")
    target.unlink()
    target.symlink_to(outside)
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        accept(store, prepared)
    assert caught.value.code == "recovery_required"
    assert files(workspace) == before
    assert outside.read_bytes() == b"outside"
    retained, provenance = paths(workspace, "minimal", prepared.preview.target.snapshot)
    assert not retained.exists()
    assert not provenance.exists()


@pytest.mark.parametrize("namespace", ["link-parent", "excluded-path"])
def test_forged_canonical_capture_cannot_escape_captured_namespace(tmp_path, namespace):
    workspace, store, _, prepared = setup(tmp_path)
    from tutr._course.reader import read_entries

    outside = tmp_path / "outside"
    outside.mkdir()
    entries = dict(prepared.entries)
    if namespace == "link-parent":
        entries["unused"] = Entry("l", str(outside).encode())
        entries["unused/injected.py"] = Entry("f", b"must not write outside")
    else:
        entries[".agents/secret"] = Entry("f", b"not a captured included entry")
    canonical = read_entries(entries, "minimal")
    target = replace(prepared.preview.target, snapshot=canonical.identity)
    forged = replace(
        prepared,
        entries=entries,
        course=canonical,
        preview=replace(prepared.preview, target=target),
    )
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        accept(store, forged)
    assert caught.value.code == "invalid_action"
    assert files(outside) == {}
    assert files(workspace) == before


def test_source_wrapper_retry_conflicts_on_changed_source_kind_without_fetch(
    tmp_path, monkeypatch
):
    workspace, store, source, _ = setup(tmp_path)
    store.upgrade(source, expected_revision=2, request_key="upgrade")
    monkeypatch.setattr(
        "tutr._course.sources.resolve", lambda *_: pytest.fail("duplicate source I/O")
    )
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade("gh:example/other@v2", expected_revision=2, request_key="upgrade")
    assert caught.value.code == "request_conflict"
    assert files(workspace) == before


def test_legacy_source_wrapper_keeps_changed_local_target_conflict(tmp_path):
    workspace, store, source, _ = setup(tmp_path)
    store.upgrade(source, expected_revision=2, request_key="upgrade")
    manifest = source / "COURSE.md"
    manifest.write_text(manifest.read_text().replace("2.0.0", "3.0.0"))
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade(source, expected_revision=2, request_key="upgrade")
    assert caught.value.code == "request_conflict"
    assert files(workspace) == before


@pytest.mark.parametrize("departure", ["progress", "away-and-back"])
def test_prepared_base_stays_stale_after_state_change(tmp_path, departure):
    workspace, store, _, prepared = setup(tmp_path)
    if departure == "progress":
        store.append(
            {"kind": "lesson-started", "lesson": "finish"},
            expected_revision=2,
            request_key="changed",
        )
    else:
        accept(store, prepared)
        store.upgrade(FIXTURE, expected_revision=3, request_key="back")
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        store.upgrade_prepared(
            prepared.preview.base,
            prepared.preview.target,
            prepared=prepared,
            expected_revision=2,
            request_key="fresh-upgrade",
        )
    assert caught.value.code == "stale_revision"
    assert files(workspace) == before


def test_forged_entry_inode_is_not_accepted_as_validated_capture(tmp_path):
    workspace, store, _, prepared = setup(tmp_path)
    entries = dict(prepared.entries)
    entries["COURSE.md"] = replace(entries["COURSE.md"], inode=[])
    before = files(workspace)
    with pytest.raises(CourseError) as caught:
        accept(store, replace(prepared, entries=entries))
    assert caught.value.code == "invalid_action"
    assert files(workspace) == before
