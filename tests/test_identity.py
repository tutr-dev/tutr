"""Portable identity rules retain their bytes under the Tutr identity namespace."""

import json
import os
import shutil
from pathlib import Path

import pytest

from tutr._course.identity import Entry, identity, snapshot
from tutr.course import CourseError

VECTORS = Path(__file__).parent / "fixtures/contracts/examples/identity-vectors"
MANIFEST = json.loads((VECTORS / "manifest.json").read_text())


# Independent Node crypto calculation over unchanged vendor inputs, 30 October 2026.
# These Tutr digests are separate from the vendor manifest's old namespace.
TUTR_DIGESTS = {
    "baseline": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "empty-directory-counts": (
        "sha256:2fc32d964824fe7e4aa0609345fb06fa85fd2e1dfb154142ce458a4ca4eda596"
    ),
    "ignored-file-leaves-directory-empty": (
        "sha256:2fc32d964824fe7e4aa0609345fb06fa85fd2e1dfb154142ce458a4ca4eda596"
    ),
    "byte-change": (
        "sha256:e803163825dd69dc2f0337405ac92d3856e42d7f15ba0c9802c6ae9033725d8b"
    ),
    "rename-changes-digest": (
        "sha256:01c7a52e2f4b2c91849dde5a2f3356746ca9795848a021593300c0d5e2e02b53"
    ),
    "ordering-bytewise": (
        "sha256:e493afca41acf1429a8b8a32fe2659f646450ed5552afcabca03cd0df755ebdb"
    ),
    "ordering-code-point-not-utf16": (
        "sha256:60ac6c735c435cfa51ab9fbfd9cae64c8f03d057cb31b227c2bf94f069561406"
    ),
    "framing-boundary-a": (
        "sha256:94a75e8436e97c616f4e630740cf56d0f25bf3bd03f0efdfd12bcfa7dc75394e"
    ),
    "framing-boundary-b": (
        "sha256:ddd794446bac25457adbc5867839203f62874da5cdb7dc5cfeea1e5a4b592dc8"
    ),
    "content-split-a": (
        "sha256:63b430e017a62692b48211e69a42b62fb202ae52590a65a97a7b8359623fea04"
    ),
    "content-split-b": (
        "sha256:d5fbd4ba44d50e09d8475b49ad644d5dbcfb7cb2affa13b73f8a81d479683538"
    ),
    "line-endings-crlf": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "line-endings-lone-cr": (
        "sha256:d08bad6f13bcafd32b89988bcd28ee5d7eace04c25bd5ffe86ff166ba0833c22"
    ),
    "line-endings-double-cr": (
        "sha256:e8f6f3f736070edbc7a734e3676229911cacd08aca139b031cecc31a16cd55c0"
    ),
    "binary-keeps-crlf": (
        "sha256:2092c97c689133bbfff88f8724c4e9084cef8db244063e11cd60874062972404"
    ),
    "binary-lf": (
        "sha256:b1d7b4a6ab8384df4c4a591465b985306dd69368711385183c77ae3cf4f9bf72"
    ),
    "invalid-utf8-is-binary": (
        "sha256:c69c77638063d84b49e1dfed9c67538d4fb4c43505ffaac2cadbaff98cd39d0c"
    ),
    "bom-is-content": (
        "sha256:9188ad2c2845e6f9d65ac2c5842205c7d7ed08ebb2fd8fb9729d386b27fe2e33"
    ),
    "content-nfc": (
        "sha256:87a2f3d10f6a153924adaca1a725fb7ed42d22845fb13558241612b533c667da"
    ),
    "content-nfd": (
        "sha256:01d3c5402f28aa3d1b4c3fb8290777e131d53c47daabd724442a23a37a4e6efd"
    ),
    "path-nfc-accepted": (
        "sha256:2d7d7f0e8c9e21ed51ff4a85f666b177f9500a8acd9e3494739e968444d63646"
    ),
    "path-case-distinct-directories": (
        "sha256:2e2b35e583900b88cbb0990dbb635c8e2030dd87cfe45a003c9254572465b497"
    ),
    "path-component-255-bytes": (
        "sha256:5394bab62d23aba50ba08bdcf47d3678caeecfb726b6db02d0544dbb61928b6e"
    ),
    "symlink-inside": (
        "sha256:7245d409eef277be4bc6625470c662ecd3dce51c193e132b75f458c5efcf3a7b"
    ),
    "symlink-escape": (
        "sha256:f2486a51f46972497ef7a54a45e7d1c1503f9cf54f2f88c77e78ca19d6380f85"
    ),
    "symlink-dangling": (
        "sha256:ded352e30558ce75a0b9638d18db1e8666baf852564ff6c3f1a79b21a0cc2d29"
    ),
    "symlink-loop": (
        "sha256:99bdd93f602360f8fda4040e73d64a91ce547a35fca68f9ef3dba2b8863ea334"
    ),
    "git-metadata-excluded": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "platform-file-excluded": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "runner-state-excluded": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "generated-site-excluded": (
        "sha256:b29006057b0223271129d69a068bfce17c8ef6cd58a72cf7f9fb783be678739f"
    ),
    "exclusions-apply-only-at-root": (
        "sha256:9159373594ca41b31dc2c72207773944fab825c55139353d7f83a0996118b2fe"
    ),
}


@pytest.mark.parametrize("vector", MANIFEST["vectors"], ids=lambda v: v["case"])
@pytest.mark.parametrize("generation", ["stable", "host-attested-rc1"])
def test_portable_identity_vectors_in_tutr_namespace(vector, tmp_path, generation):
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
            == TUTR_DIGESTS[vector["case"]]
        )


def test_public_identity_pins_paths_bytes_links_and_empty_directories(tmp_path):
    root = tmp_path / "minimal"
    shutil.copytree(VECTORS.parents[0] / "minimal", root)
    baseline = identity(snapshot(root))
    # Independent Node calculation of Tutr framing, 30 October 2026.
    assert (
        baseline
        == "sha256:712a97a44dd93240ba78974a6319f1917d7a5995fa24f708d9a8e32fe606df14"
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
