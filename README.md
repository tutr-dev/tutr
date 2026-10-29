# Tutr

Tutr aims to turn any agent harness into a one-to-one tutor. This repository contains its typed SDK and CLI foundation, version `0.1.0.dev0`. The installed package reads and validates local Agent Courses 1.0.0 folders through a typed SDK. It also provides command-line help and version output. Course installation, sessions, teaching and host qualification remain future work; this foundation is not a stable Tutr release.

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

The course reader uses ruamel.yaml in safe pure-Python mode, markdown-it-py, jsonschema and referencing. Their tested versions and transitive dependencies are pinned in `uv.lock`. Host and embedding frameworks are not installed by this distribution. Node supports the development type checker and is not needed by installed Tutr. The SDK, CLI, public type marker and bundled help ship in one Apache-2.0 distribution. See [the licence](LICENSE).

## Read a local course

Pass a directory containing `COURSE.md` to the SDK:

```python
from pathlib import Path
from tutr.course import CourseError, open_course

try:
    course = open_course(Path("./courses/quickstart"))
except CourseError as error:
    print(error.code)
    for finding in error.findings:
        print(finding.code, finding.path, finding.message)
else:
    print(dict(course.summary))
    print(course.identity)
    print([lesson.id for lesson in course.lessons])
```

`open_course` returns a frozen `CourseDefinition` with immutable mappings and ordered lesson tuples.
It checks the pinned schemas, Markdown structure, curriculum order, identifiers, check ownership, objectives, assessments and contained resources.
Lessons retain their explicit ids when a bundle moves.
Unknown optional fields are ignored; `warnings` reports them without activating extensions.
The YAML interpretation is 1.2: `true` and `false` are booleans; `yes`, `no`, `on` and `off` remain strings.
Duplicate mapping keys and unsafe YAML tags refuse the read.

Only `summary` is catalogue-safe.
It contains the authored `name`, `description`, `version`, `license`, `compatibility` and `spec` fields when present.
Other definition fields contain tutor-addressed material, assessment criteria and quiz keys.
Applications must enforce audience rules before presenting that material.
The summary projection uses course metadata only; full course validation separately checks local tutor files.
Definitions omit teaching content from their default representation.

The identity follows the [pinned Agent Courses identity contract](https://github.com/agentcourses/agentcourses/blob/80231c65ca5486413907a8c80663acf93da821f2/spec/identity.md).
It includes paths, normalised text line endings, literal link text and empty included directories.
Parsing and hashing use one captured byte view; observed changes during capture refuse the read.
Identity proves authored bytes, not publisher authenticity or course safety.
The reader checks fixture structure and never runs authored checks to qualify their behaviour.

`CourseError.code` is `invalid_course` for unreadable, unsafe or invalid content, or `unsupported_source` for a remote source.
Each finding has a stable code, a relative source location and a short diagnostic.
No authored commands, network requests, model calls, project writes or feedback collection occur.
Remote resolution, installation, project preparation and sessions remain future work.
A later read sees any changes to the local source; this operation does not install or retain a snapshot.

The [bundled contract data](src/tutr/resources/contracts/README.md) records upstream provenance, exact hashes and licensing.
Published identity vectors and authored course examples test the implementation independently.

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
