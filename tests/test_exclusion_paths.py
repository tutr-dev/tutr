"""Git exclusion updates refuse path redirection before publishing changes."""

import shutil
import subprocess

import pytest

from tutr._course import install
from tutr.course import CourseError


def repository(tmp_path, layout="ordinary"):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", main], check=True)
    checkout = main
    if layout == "linked":
        subprocess.run(
            [
                "git",
                "-C",
                main,
                "-c",
                "user.name=Tutr tests",
                "-c",
                "user.email=tests@tutr.dev",
                "commit",
                "--allow-empty",
                "-qm",
                "initial",
            ],
            check=True,
        )
        checkout = tmp_path / "linked"
        subprocess.run(
            ["git", "-C", main, "worktree", "add", "-qb", "linked", checkout],
            check=True,
        )
    root = checkout if layout == "ordinary" else checkout / "nested [project]"
    root.mkdir(exist_ok=True)
    exclude = main / ".git/info/exclude"
    exclude.write_bytes(b"# personal\nkeep.txt")
    return root, exclude


def refused(call):
    with pytest.raises(CourseError) as caught:
        call()
    assert caught.value.code == "recovery_required"
    assert [finding.code for finding in caught.value.findings] == ["req-install-store"]


def test_add_exclusions_refuses_symlink_parent_without_outside_write(tmp_path):
    root, exclude = repository(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    external = outside / "exclude"
    external.write_bytes(b"outside personal marker")
    shutil.rmtree(exclude.parent)
    exclude.parent.symlink_to(outside, target_is_directory=True)
    refused(lambda: install.add_exclusions(root))
    assert external.read_bytes() == b"outside personal marker"


def test_exclusion_plan_refuses_leaf_during_preflight(tmp_path):
    root, exclude = repository(tmp_path)
    external = tmp_path / "outside"
    external.write_bytes(b"outside personal marker")
    exclude.unlink()
    exclude.symlink_to(external)
    with pytest.raises(CourseError) as caught:
        with install.exclusion_plan(root):
            pytest.fail("Unsafe exclusion leaf passed preflight")
    assert caught.value.code == "recovery_required"
    assert [finding.code for finding in caught.value.findings] == ["req-install-store"]
    assert external.read_bytes() == b"outside personal marker"


@pytest.mark.parametrize("layout", ["ordinary", "nested", "linked"])
def test_exclusion_plan_defers_updates_and_preserves_personal_bytes(tmp_path, layout):
    root, exclude = repository(tmp_path, layout)
    before = exclude.read_bytes()
    with install.exclusion_plan(root) as apply:
        assert exclude.read_bytes() == before
        apply()
        once = exclude.read_bytes()
        assert once.startswith(before + b"\n")
        apply()
        assert exclude.read_bytes() == once
    for relative, code in (
        (".agents/courses/course/progress.json", 0),
        (".agents/courses.lock", 1),
    ):
        result = subprocess.run(
            ["git", "-C", root, "check-ignore", str(root / relative)],
            capture_output=True,
        )
        assert result.returncode == code, result.stderr


@pytest.mark.parametrize("missing", ["info", "exclude"])
def test_exclusion_plan_creates_only_missing_metadata_suffix_on_apply(
    tmp_path, missing
):
    root, exclude = repository(tmp_path)
    target = exclude.parent if missing == "info" else exclude
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with install.exclusion_plan(root) as apply:
        assert not target.exists()
        apply()
    assert b".agents/courses/\n" in exclude.read_bytes()


@pytest.mark.parametrize("target_name", ["info", "exclude"])
def test_exclusion_plan_refuses_swapped_parent_or_leaf_without_outside_write(
    tmp_path, target_name
):
    root, exclude = repository(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    external = outside / "exclude"
    external.write_bytes(b"outside personal marker")
    target = exclude.parent if target_name == "info" else exclude
    with install.exclusion_plan(root) as apply:
        target.rename(target.with_name(target.name + "-original"))
        target.symlink_to(
            outside if target_name == "info" else external,
            target_is_directory=target_name == "info",
        )
        refused(apply)
    assert external.read_bytes() == b"outside personal marker"


@pytest.mark.parametrize("missing", ["info", "exclude"])
def test_exclusion_plan_refuses_missing_suffix_replaced_with_symlink(tmp_path, missing):
    root, exclude = repository(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    external = outside / "exclude"
    external.write_bytes(b"outside personal marker")
    target = exclude.parent if missing == "info" else exclude
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with install.exclusion_plan(root) as apply:
        target.symlink_to(
            outside if missing == "info" else external,
            target_is_directory=missing == "info",
        )
        refused(apply)
    assert external.read_bytes() == b"outside personal marker"


def test_exclusion_plan_does_not_create_a_missing_selected_project(tmp_path):
    root, exclude = repository(tmp_path, "nested")
    before = exclude.read_bytes()
    root.rmdir()
    refused(lambda: install.add_exclusions(root))
    assert not root.exists()
    assert exclude.read_bytes() == before


@pytest.mark.parametrize("missing", ["info", "exclude"])
def test_two_plans_share_missing_metadata_without_losing_nested_exclusions(
    tmp_path, missing
):
    root, exclude = repository(tmp_path)
    nested = root / "nested [project]"
    nested.mkdir()
    target = exclude.parent if missing == "info" else exclude
    shutil.rmtree(target) if target.is_dir() else target.unlink()
    with install.exclusion_plan(root) as apply_root:
        with install.exclusion_plan(nested) as apply_nested:
            assert not target.exists()
            apply_root()
            apply_nested()
    payload = exclude.read_bytes()
    assert b".agents/courses/\n" in payload
    assert b"nested\\ \\[project\\]/.agents/courses/\n" in payload


def test_exclusion_plan_closes_held_descriptors_on_success_and_refusal(
    tmp_path, monkeypatch
):
    root, exclude = repository(tmp_path)
    external = tmp_path / "outside"
    external.write_bytes(b"outside personal marker")
    opened = set()
    real_open = install.os.open
    real_close = install.os.close

    def tracked_open(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.add(descriptor)
        return descriptor

    def tracked_close(descriptor):
        opened.discard(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(install.os, "open", tracked_open)
    monkeypatch.setattr(install.os, "close", tracked_close)
    with install.exclusion_plan(root) as apply:
        assert opened
        apply()
    assert not opened
    exclude.unlink()
    exclude.symlink_to(external)
    refused(lambda: install.add_exclusions(root))
    assert not opened
    assert external.read_bytes() == b"outside personal marker"
