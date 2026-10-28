"""Wheel and source installs carry the complete dependency-free foundation."""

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
    assert installed["requires"] == []
    assert installed["extras"] == []
    assert installed["distributions"] == ["tutr"]
    assert installed["nonstdlib_imports"] == []
    assert installed["public"] == ["cli"]


def test_wheel(consumers):
    check_installed(consumers("wheel", "distribution wheel mismatch"))


def test_sdist(consumers):
    check_installed(consumers("sdist", "distribution sdist mismatch"))


def test_dependency_boundary(consumers):
    for kind in ("wheel", "sdist"):
        check_installed(consumers(kind, "dependency boundary mismatch"))
