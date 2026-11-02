"""Portable identity rules retain their bytes under the Tutr identity namespace."""

import json
import os
import shutil
from pathlib import Path

import pytest

from tutr._course.identity import Entry, identity, snapshot
from tutr.course import CourseError

VECTORS = Path(__file__).parent / "fixtures/tutr/identity-vectors"
MANIFEST = json.loads((VECTORS / "manifest.json").read_text())


@pytest.mark.parametrize("vector", MANIFEST["vectors"], ids=lambda v: v["case"])
def test_portable_identity_vectors_in_tutr_namespace(vector, tmp_path):
    vectors = VECTORS
    manifest = MANIFEST
    root = tmp_path / "course"
    baseline = vectors / manifest["roots"][vector["root"]]["path"]
    shutil.copytree(baseline, root)
    if "listing" in vector["requires"]:
        entries = {key: value for key, value in snapshot(root).items()}
        for operation in vector["changes"]:
            assert operation["op"] in {"write", "symlink"}
            payload = (
                bytes.fromhex(operation["bytes_hex"])
                if "bytes_hex" in operation
                else bytes.fromhex(operation["target_hex"])
                if "target_hex" in operation
                else operation.get("text", operation.get("target", "")).encode()
            )
            entries[operation["path"]] = Entry(
                "l" if operation["op"] == "symlink" else "f", payload
            )
    else:
        for operation in vector["changes"]:
            target = root / operation["path"]
            match operation["op"]:
                case "write":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(
                        bytes.fromhex(operation["bytes_hex"])
                        if "bytes_hex" in operation
                        else operation["text"].encode()
                    )
                case "mkdir":
                    target.mkdir(parents=True, exist_ok=True)
                case "symlink":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.symlink_to(operation["target"])
                case "remove":
                    shutil.rmtree(target) if target.is_dir() else target.unlink()
                case "fifo":
                    os.mkfifo(target)
                case "chmod":
                    target.chmod(int(operation["mode"], 8))
                case _:
                    pytest.fail(f"Unsupported identity operation: {operation['op']}")
        if "unprivileged-reads" in vector["requires"] and os.geteuid() == 0:
            pytest.skip("Unreadable vector needs an unprivileged process")
        entries = None
    if "expected_error" in vector:
        with pytest.raises(CourseError) as caught:
            identity(snapshot(root) if entries is None else entries)
        assert caught.value.findings[0].code == vector["expected_error"]
    else:
        assert (
            identity(snapshot(root) if entries is None else entries)
            == vector["expected_digest"]
        )


def test_public_identity_pins_paths_bytes_links_and_empty_directories(tmp_path):
    root = tmp_path / "minimal"
    shutil.copytree(VECTORS.parent / "minimal", root)
    baseline = identity(snapshot(root))
    # Independent Node calculation of Tutr framing, 30 October 2026.
    assert (
        baseline
        == "sha256:eb92e65b9f6c3d2e2b99d8a598f684590bea10caf29a2162ffd2945122d11c2e"
    )
    (root / "empty").mkdir()
    empty = identity(snapshot(root))
    assert empty != baseline
    (root / "alias").symlink_to("finish/LESSON.md")
    linked = identity(snapshot(root))
    assert linked != empty
    (root / "alias").unlink()
    (root / "alias").symlink_to("COURSE.md")
    assert identity(snapshot(root)) != linked
    (root / ".agents").mkdir()
    (root / ".agents/state").write_text("ignored")
    before = identity(snapshot(root))
    (root / ".agents/state").write_text("different")
    assert identity(snapshot(root)) == before


def test_pinned_reader_schemas_have_provenance_and_exact_bytes():
    import hashlib
    from importlib.resources import files

    bundled = files("tutr").joinpath("resources", "contracts", "0.1")
    provenance = json.loads(bundled.joinpath("PROVENANCE.json").read_text())
    assert provenance["commit"] == "f61ac6b037b2e9537986aef12763184c3776f4c1"
    assert set(provenance["sha256"]) == {
        "schemas/" + name + ".schema.json"
        for name in ("course", "lesson", "rubric", "quiz", "progress")
    }
    for path, expected in provenance["sha256"].items():
        assert (
            hashlib.sha256(bundled.joinpath(path).read_bytes()).hexdigest() == expected
        )
