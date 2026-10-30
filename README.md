# Tutr

Tutr aims to turn any agent harness into a one-to-one tutor. This repository contains its typed SDK and CLI foundation, version `0.1.0.dev0`. The installed package reads and validates local Agent Courses folders under an explicit contract context through a typed SDK. It also provides command-line help and version output. The SDK also pins local and Git sources and prepares editable projects. The SDK now provides durable history, typed teaching sessions and permission-backed command checks. Learner CLI commands and host qualification remain future work; this is not a stable Tutr release.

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

The course reader uses ruamel.yaml in safe pure-Python mode, markdown-it-py, jsonschema and referencing. Installation uses filelock with its native POSIX backend. Their tested versions and transitive dependencies are pinned in `uv.lock`. Host and embedding frameworks are not installed by this distribution. Node supports the development type checker and is not needed by installed Tutr. The SDK, CLI, public type marker and bundled help ship in one Apache-2.0 distribution. See [the licence](LICENSE).

## Read a local course

Pass a directory containing `COURSE.md` to the SDK:

```python
from pathlib import Path
from tutr.course import HOST_ATTESTED_RC1, CourseError, open_course

try:
    course = open_course(
        Path("./courses/quickstart"),
        context=HOST_ATTESTED_RC1,
    )
except CourseError as error:
    print(error.code)
    for finding in error.findings:
        print(finding.code, finding.path, finding.message)
else:
    print(dict(course.summary))
    print(course.identity)
    print([lesson.id for lesson in course.lessons])
```

The new RC1 label also existed historically, so the format string cannot select its interpretation.
Pass `HOST_ATTESTED_RC1` explicitly for the current recommended contract.
It equals `ContractContext("1.0.0-rc.1", "host-attested-rc1")`.
Its default policy is `host-attested`; select `"protected"` as the third argument for that installation policy.
The frozen `course.context` discloses the selected candidate, revision and profile.
Reader and installation profile selection records policy only. The [teaching-session SDK](docs/sessions.md) derives settlement from required reported evidence; no protected authority is provided.
Unknown or missing RC1 context raises `invalid_context` with `req-contract-context` before installation writes.
Original stable `1.0.0` courses retain their original interpretation and may still omit context.
Historical RC1 and RC2 interpretations are unsupported and refuse explicitly.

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

The identity follows the [pinned Agent Courses identity contract](https://github.com/agentcourses/agentcourses/blob/7ba8465397c16f8a87442326b9693442a6d77c3f/spec/identity.md).
It includes paths, normalised text line endings, literal link text and empty included directories.
Parsing and hashing use one captured byte view; observed changes during capture refuse the read.
Identity proves authored bytes, not publisher authenticity or course safety.
The reader checks fixture structure and never runs authored checks to qualify their behaviour.

`CourseError.code` is `invalid_context` for unsupported interpretation, `invalid_course` for unreadable, unsafe or invalid content, or `unsupported_source` for a remote source.
Each finding has a stable code, a relative source location and a short diagnostic.
No authored commands, network requests, model calls, project writes or feedback collection occur.
This reader remains local and read-only. Use the separate installation operations below for Git sources and project preparation.
A later read sees any changes to the local source; this operation does not install or retain a snapshot.

The [bundled contract data](src/tutr/resources/contracts/README.md) records upstream provenance, exact hashes and licensing.
Published identity vectors and authored course examples test the implementation independently.

## Install and prepare a course

From this checkout, use the [small example course](examples/minimal/COURSE.md):

```python
from pathlib import Path
from tutr.course import (
    HOST_ATTESTED_RC1, install_course, prepare_project, prepare_lesson,
)

workspace = Path("./learning")
workspace.mkdir(exist_ok=True)
installed = install_course(
    Path("examples/minimal"), workspace=workspace,
    context=HOST_ATTESTED_RC1,
)
project = prepare_project(installed, choice="starter", destination="my-project")
copied = prepare_lesson(installed, project, "write-plan")
print(project.root, copied)
```

The installed course is retained under `.agents/course-snapshots/<digest>/<course>/`.
The shareable `.agents/courses.lock` records its identity, version, source and selected RC1 context.
Local paths never enter that lock.
Git sources use `gh:owner/repo@tag#course` or `git+https://host/repo@tag#course`.
Omit the revision to resolve the default branch once, or use a full commit.
Installation accepts direct filesystem paths through `Path`; explicit `./` strings follow the contract reference grammar.
Git runs with a 60-second timeout per operation and no interactive authentication prompt.
It uses the caller's configured Git credentials, without checking out files, running hooks, filters or project scripts.
Submodules are refused.

`prepare_project` requires a supplied choice when a course offers alternatives.
A single option is selected automatically.
An `own` project must exist; a `starter`, local folder or Git project uses a fresh or empty destination.
For Git projects, the destination is the checkout root; a `#folder` becomes the editable project root inside it.
Git metadata is generated locally with a detached HEAD and a new index; remote working-tree configuration and hooks are never copied.
Local project options resolve inside the installed course, never the author's original folder.
Copying materialises contained source links as ordinary files or directories.
It preserves whether a file is executable through retention and editable copies.
Execution permission does not invoke the file; preparation never runs authored code.
Permissions are not part of portable course identity.
Every source and target is checked before any project file is written.
Existing files are never replaced; a collision refuses the entire selected copy.
`prepare_lesson` copies only that lesson's listed additions, relative to its own starter folder.
Omitted additions return an empty tuple.

For later inspection, call `open_installed_course("minimal", workspace=workspace)`.
It verifies retained bytes and original installation context without fetching a newer source.
The selected profile cannot change on an individual preparation or repeated installation.
The lock and retained installation context must agree before interpreting the snapshot.
Missing or unsupported retained context refuses with recovery advice.
Stable installations retain their original lock and context bytes without relabelling.
An identical install reuses the pin; changed content requires an explicit upgrade. Public upgrade preview and acceptance remain future work.
Keep the existing editable project when resuming; preparation is a first-start operation and does not resume a session.
Repeated starter or lesson preparation refuses existing files.

Installation findings use `CourseError` with `invalid_source`, `source_unavailable`, `pin_conflict`, `choice_required`, `copy_conflict`, `invalid_destination` or `recovery_required`.
Invalid course content retains the reader's `invalid_course` findings.
If publication fails, preserve the installation files for inspection; this API does not reconstruct unfinished transitions.
Original parser context lives outside authored snapshots, in locally excluded installation metadata.
These same-user files are installation facts, not protected provenance or learner confirmation.
These installation operations grant no learning credit and qualify no host.
Installation currently supports local POSIX filesystems on macOS and Linux; network filesystems and Windows are unsupported.

## Teaching sessions

Use the [session SDK guide](docs/sessions.md) for typed actions, host reporting services, learner gates, truthful progress and recovery. The engine uses the same retained courses and durable records. The [command-check adapter](docs/commands.md) uses supplied native permission and execution services. The shell has no teaching commands yet.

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
