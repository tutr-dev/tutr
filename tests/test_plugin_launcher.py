"""Run the plugin's launcher against a stand-in for uv's `uvx`."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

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
    wheel = str(tmp_path / "dist" / "tutr_dev-1.0.0rc1-py3-none-any.whl")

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


def test_launcher_sandbox_panic_gives_one_recovery_instruction(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "bin"
    folder.mkdir()
    uvx = folder / "uvx"
    uvx.write_text(
        "#!/bin/sh\nprintf 'Attempted to create a NULL object.\\n' >&2\nexit 101\n"
    )
    uvx.chmod(0o755)

    result = launch(["--version", "--json"], path=folder, home=home)

    assert result.returncode == 4
    assert result.stdout == ""
    assert result.stderr == (
        "Tutr could not start in this sandbox. Approve this launcher command "
        "when the host requests access, then retry.\n"
    )


def test_launcher_preserves_cli_results_and_stderr(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "bin"
    folder.mkdir()
    uvx = folder / "uvx"
    for code in (0, 2, 3, 4):
        uvx.write_text(
            "#!/bin/sh\nprintf '{\"ok\":false}\\n'\n"
            f"printf 'CLI diagnostic\\n' >&2\nexit {code}\n"
        )
        uvx.chmod(0o755)
        result = launch(["--version", "--json"], path=folder, home=home)
        assert result.returncode == code
        assert result.stdout == '{"ok":false}\n'
        assert result.stderr == "CLI diagnostic\n"


def test_launcher_preserves_stderr_bytes(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "bin"
    folder.mkdir()
    uvx = folder / "uvx"
    for message in (b"diagnostic", b"\n", b"diagnostic\n\n", b"\x00raw\n"):
        uvx.write_text(
            f"#!{sys.executable}\nimport os, sys\n"
            f"os.write(2, {message!r})\nsys.exit(3)\n"
        )
        uvx.chmod(0o755)
        result = subprocess.run(
            [str(LAUNCHER)],
            env={"PATH": str(folder), "HOME": str(home)},
            capture_output=True,
            check=False,
            timeout=30,
        )
        assert result.returncode == 3
        assert result.stderr == message


def test_launcher_termination_reaps_child(tmp_path):
    import os
    import signal
    import time

    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "bin"
    folder.mkdir()
    pid_file = tmp_path / "child.pid"
    uvx = folder / "uvx"
    uvx.write_text(
        f"#!{sys.executable}\nimport os, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "time.sleep(60)\n"
    )
    uvx.chmod(0o755)
    child_pid = None
    process = subprocess.Popen(
        [str(LAUNCHER)],
        env={"PATH": str(folder), "HOME": str(home)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid_file.exists()
        child_pid = int(pid_file.read_text())
        process.terminate()
        process.communicate(timeout=5)
        assert process.returncode == -signal.SIGTERM
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            pass
        else:
            pytest.fail("launcher left uvx running after termination")
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        if child_pid is not None:
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_launcher_preserves_stdin(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "bin"
    folder.mkdir()
    uvx = folder / "uvx"
    uvx.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
    )
    uvx.chmod(0o755)
    payload = b"learner input\n"
    result = subprocess.run(
        [str(LAUNCHER)],
        env={"PATH": str(folder), "HOME": str(home)},
        input=payload,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout == payload
    assert result.stderr == b""
