# Tutr

Tutr aims to turn any agent harness into a one-to-one tutor. This repository contains its typed SDK and CLI foundation, version `0.1.0.dev0`. The installed package provides its version and command-line help. Course installation, sessions, teaching and host qualification remain future work; this foundation is not a stable Tutr release.

## Install the foundation

Python 3.12 is the initial supported interpreter. Contributors use Python 3.12.11, Node 22.20.0 and uv 0.9.9.

Build a local wheel and source distribution:

```bash
uv build --python 3.12.11
```

Install the wheel into a Python 3.12 environment, then inspect the shell:

```bash
python -m pip install dist/tutr-0.1.0.dev0-py3-none-any.whl
tutr --help
tutr --version
python -m tutr --help
```

Empty arguments display help. Unknown commands exit with usage and status two. The SDK exports `tutr.__version__: str`; `tutr.cli.main(argv)` accepts an argument sequence or `None` and returns an integer status.

The runtime package uses only Python's standard library. Node supports the development type checker and is not needed by installed Tutr. The SDK, CLI, public type marker and bundled help ship in one Apache-2.0 distribution. See [the licence](LICENSE).

## Strategy

[Tutr strategy](https://github.com/tutr-dev/tutr-strategy) is checked out beside this folder as `../tutr-strategy`. Its Codex procedures manage intake, design, delivery and close-out.

## Checks

Install the locked development tools and run the same checks as CI:

```bash
uv sync --locked --python 3.12.11
make check
```

Checks validate the runtime pins, lockfile, Ruff lint and formatting, Pyright and pytest. Tests build wheel and source artefacts, install both into clean environments outside the checkout, and prove CLI behaviour, resources, public types and dependency isolation. Pyright uses the pinned installed Node; checks never rewrite source.

## Contributing

Read [AGENTS.md](AGENTS.md) and [REVIEW.md](REVIEW.md). Codex coordinates delivery and independent review. The owner merges every pull request.
