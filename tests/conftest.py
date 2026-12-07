"""Build and inspect artefacts as consumers outside the source checkout."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0rc1"
# Artefacts are built and installed with the interpreter running the tests, so
# each Python lane proves its own wheel and sdist installs.
PYTHON = ".".join(str(part) for part in sys.version_info[:3])


def run(args, *, cwd, env=None):
    clean_env = os.environ.copy()
    clean_env.pop("PYTHONPATH", None)
    clean_env.pop("PYTHONHOME", None)
    if env:
        clean_env.update(env)
    return subprocess.run(
        [str(arg) for arg in args],
        cwd=cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        check=False,
        timeout=180,
    )


def checked(args, *, cwd, label, env=None):
    result = run(args, cwd=cwd, env=env)
    assert result.returncode == 0, f"{label}\n{result.stdout}\n{result.stderr}"
    return result


class Consumer:
    def __init__(self, directory):
        self.directory = directory
        self.python = directory / "venv" / "bin" / "python"
        self.console = directory / "venv" / "bin" / "tutr"

    def run(self, *args):
        return run(args, cwd=self.directory, env={"PATH": str(self.python.parent)})

    def inspect(self):
        result = self.run(
            self.python,
            "-I",
            "-c",
            """
import importlib.metadata as metadata
import importlib.resources as resources
import json
import sys
import tutr
import tutr.cli
import tutr.course
import tutr.host
import tutr.session

package = resources.files('tutr')
contracts = package.joinpath('resources', 'contracts')
print(json.dumps({
    'version': tutr.__version__,
    'metadata_version': metadata.version('tutr-dev'),
    'distribution_name': metadata.metadata('tutr-dev')['Name'],
    'python': list(sys.version_info[:3]),
    'file': tutr.__file__,
    'typed': package.joinpath('py.typed').is_file(),
    'contract': json.loads(contracts.joinpath('0.1', 'schemas',
                                              'course.schema.json').read_text())['$id'],
    'provenance': contracts.joinpath('0.1', 'PROVENANCE.json').read_text(),
    'contract_resources': sorted(item.name for item in contracts.iterdir()),
    'contract_schemas': sorted(item.name for item in
                               contracts.joinpath('0.1', 'schemas').iterdir()),
    'storage_schemas': {name: json.loads(package.joinpath(
        'resources', 'tutr', 'schemas', name + '.schema.json').read_text())
        for name in ('common', 'event', 'record', 'lock')},
    'help': package.joinpath('resources', 'cli-help.txt').read_text(),
    'requires': metadata.requires('tutr-dev') or [],
    'extras': metadata.metadata('tutr-dev').get_all('Provides-Extra') or [],
    'distributions': sorted(dist.metadata['Name'] for dist in metadata.distributions()),
    'nonstdlib_imports': sorted({name.split('.')[0] for name in sys.modules}
                              - sys.stdlib_module_names - {'__main__', 'tutr'}),
    'public': sorted(name for name in vars(tutr) if not name.startswith('_')),
}))
""",
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)


@pytest.fixture(scope="session")
def consumers(tmp_path_factory):
    built = None
    installed = {}

    def get(kind, label):
        nonlocal built
        if not (ROOT / "pyproject.toml").is_file():
            pytest.fail(label)
        if built is None:
            built = tmp_path_factory.mktemp("artefacts")
            checked(
                ["uv", "build", "--python", PYTHON, "--out-dir", built, ROOT],
                cwd=built,
                label=label,
            )
        if kind not in installed:
            suffix = "*.whl" if kind == "wheel" else "*.tar.gz"
            artefacts = list(built.glob(suffix))
            assert len(artefacts) == 1, (label, artefacts)
            directory = tmp_path_factory.mktemp(f"consumer-{kind}")
            consumer = Consumer(directory)
            checked(
                [sys.executable, "-m", "venv", "--without-pip", directory / "venv"],
                cwd=directory,
                label=label,
            )
            checked(
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    consumer.python,
                    artefacts[0],
                ],
                cwd=directory,
                label=label,
            )
            installed[kind] = consumer
        return installed[kind]

    return get
