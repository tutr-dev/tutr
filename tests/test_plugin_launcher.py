"""Run the plugin's launcher against a stand-in for uv's `uvx`."""

import json
import subprocess
import sys
from pathlib import Path

import tutr

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "plugins" / "tutr" / "skills" / "learn" / "scripts" / "tutr"
UV_INSTALL = "https://docs.astral.sh/uv/getting-started/installation/"
# Spaces, quotes, globs, an empty string and shell variables must all arrive intact.
ARGS = [
    "advance",
    "reusable-prompt",
    "answer-call",
    "--reply",
    "two words, 'quoted' and \"double\"",
    "",
    "*",
    "$HOME",
    "--json",
]


def fake_uvx(directory: Path) -> Path:
    """Make a folder holding a `uvx` that prints the arguments it received."""
    folder = directory / "bin"
    folder.mkdir()
    uvx = folder / "uvx"
    uvx.write_text(
        f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n"
    )
    uvx.chmod(0o755)
    return folder


def launch(args, *, path, home, env=None):
    return subprocess.run(
        [str(LAUNCHER), *args],
        cwd=home,
        env={"PATH": str(path), "HOME": str(home), **(env or {})},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_launcher_pins_version_and_passes_args(tmp_path):
    home = tmp_path / "home"
    home.mkdir()

    result = launch(ARGS, path=fake_uvx(tmp_path), home=home)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        "--from",
        f"tutr-dev=={tutr.__version__}",
        "tutr",
        *ARGS,
    ]


def test_launcher_honours_tutr_from(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    wheel = str(tmp_path / "dist" / "tutr_dev-0.1.0-py3-none-any.whl")

    result = launch(
        ["--version"], path=fake_uvx(tmp_path), home=home, env={"TUTR_FROM": wheel}
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["--from", wheel, "tutr", "--version"]


def test_launcher_without_uvx_exits_4(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    empty = tmp_path / "empty-bin"
    empty.mkdir()

    result = launch(ARGS, path=empty, home=home)

    assert result.returncode == 4
    assert result.stdout == ""
    assert UV_INSTALL in result.stderr
    assert list(home.iterdir()) == []
    assert list(empty.iterdir()) == []
