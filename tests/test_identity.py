"""Published identity vectors are fixed external oracles, independent of Tutr."""

import json
import os
import shutil
from pathlib import Path

import pytest

from tutr._course.identity import Entry, identity, snapshot
from tutr.course import CourseError, open_course

VECTORS = Path(__file__).parent / "fixtures/contracts/examples/identity-vectors"
MANIFEST = json.loads((VECTORS / "manifest.json").read_text())


@pytest.mark.parametrize("vector", MANIFEST["vectors"], ids=lambda v: v["case"])
@pytest.mark.parametrize("generation", ["stable", "host-attested-rc1"])
def test_published_identity_vectors(vector, tmp_path, generation):
    vectors = (
        VECTORS
        if generation == "stable"
        else VECTORS.parents[1] / "host-attested-rc1/examples/identity-vectors"
    )
    manifest = json.loads((vectors / "manifest.json").read_text())
    vector = next(
        item for item in manifest["vectors"] if item["case"] == vector["case"]
    )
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
                    pytest.fail(f"Unsupported published operation: {operation['op']}")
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
    shutil.copytree(VECTORS.parents[0] / "minimal", root)
    baseline = open_course(root).identity
    # Independent Node implementation of the normative framing, 29 October 2026.
    assert (
        baseline
        == "sha256:11801ff6833577c3906701746065820f0f51064a49a5db949a5b9aef7cde420f"
    )
    (root / "empty").mkdir()
    empty = open_course(root).identity
    assert empty != baseline
    (root / "alias").symlink_to("finish/LESSON.md")
    linked = open_course(root).identity
    assert linked != empty
    (root / "alias").unlink()
    (root / "alias").symlink_to("COURSE.md")
    assert open_course(root).identity != linked
    (root / ".agents").mkdir()
    (root / ".agents/state").write_text("ignored")
    before = open_course(root).identity
    (root / ".agents/state").write_text("different")
    assert open_course(root).identity == before


def test_pinned_contract_data_has_provenance_and_exact_bytes():
    import hashlib
    from importlib.resources import files

    bundled = files("tutr").joinpath("resources", "contracts")
    provenance = json.loads(bundled.joinpath("PROVENANCE.json").read_text())
    assert provenance["commit"] == "80231c65ca5486413907a8c80663acf93da821f2"
    assert provenance["license"] == "Apache-2.0"
    for path, expected in provenance["files"].items():
        assert (
            hashlib.sha256(bundled.joinpath(path).read_bytes()).hexdigest() == expected
        )
    fixtures = VECTORS.parent
    actual = {str(p.relative_to(fixtures)) for p in fixtures.rglob("*") if p.is_file()}
    assert actual == set(provenance["fixture_files"])
    for path, expected in provenance["fixture_files"].items():
        assert hashlib.sha256((fixtures / path).read_bytes()).hexdigest() == expected


def test_new_contract_bytes_have_separate_provenance():
    import hashlib
    from importlib.resources import files

    bundled = files("tutr").joinpath("resources", "contracts", "host-attested-rc1")
    provenance = json.loads(bundled.joinpath("PROVENANCE.json").read_text())
    assert provenance["format"] == "1.0.0-rc.1"
    assert provenance["contract_revision"] == "host-attested-rc1"
    assert provenance["commit"] == "7ba8465397c16f8a87442326b9693442a6d77c3f"
    assert provenance["source_tree_sha256"] == (
        "f59d79fd95f6d30a6941c38f3c313f2adcb90d17f0be86d83369b0576eeff142"
    )
    assert provenance["schema_manifest_sha256"] == (
        "97b29d497d3b95816b7145ca0e534c036264d8a572bddbdd886ef6ad3c3fca7a"
    )
    assert (
        hashlib.sha256(
            bundled.joinpath("schemas/manifest.json").read_bytes()
        ).hexdigest()
        == provenance["schema_manifest_sha256"]
    )
    assert provenance["license"] == "Apache-2.0"
    for path, expected in provenance["files"].items():
        assert (
            hashlib.sha256(bundled.joinpath(path).read_bytes()).hexdigest() == expected
        )
    fixtures = VECTORS.parents[1] / "host-attested-rc1/examples"
    assert {
        str(p.relative_to(fixtures)) for p in fixtures.rglob("*") if p.is_file()
    } == set(provenance["fixture_files"])
    for path, expected in provenance["fixture_files"].items():
        assert hashlib.sha256((fixtures / path).read_bytes()).hexdigest() == expected
