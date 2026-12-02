# Tutr

Tutr aims to turn any agent harness into a one-to-one tutor. This repository contains Tutr SDK `0.1.0`, distributed as `tutr-dev`. It reads Agent Courses 0.1 folders, pins local and Git sources, prepares editable projects and provides durable teaching sessions with permission-backed command checks, bounded observations and controlled explain-back. Use the [`tutr` CLI](docs/cli.md) to scaffold and validate local courses, install and list courses, and start or drive learner sessions. Host qualification remains unfinished.

## Install the SDK

Python 3.12 is the initial supported interpreter. Contributors use Python 3.12.11, Node 22.20.0 and uv 0.9.9.

Build a local wheel and source distribution:

```bash
uv build --python 3.12.11
```

Install the local wheel into a Python 3.12 environment, then inspect the shell:

```bash
python -m pip install dist/tutr_dev-0.1.0-py3-none-any.whl
tutr --help
tutr --version
python -m tutr --help
```

Empty arguments display help. Unknown commands exit with usage and status two. The distribution name is `tutr-dev`; the import and command remain `tutr`. The SDK exports `tutr.__version__: str`; `tutr.cli.main(argv)` accepts an argument sequence or `None` and returns an integer status.

The course reader uses ruamel.yaml in safe pure-Python mode, markdown-it-py, jsonschema and referencing. Installation uses filelock with its native POSIX backend. Their tested versions and transitive dependencies are pinned in `uv.lock`. Host and embedding frameworks are not installed by this distribution. Node supports the development type checker and is not needed by installed Tutr. The SDK, CLI, public type marker and bundled help ship in one Apache-2.0 distribution. See [the licence](LICENSE).

## Read a local course

Pass a directory containing `COURSE.md` to the SDK:

```python
from pathlib import Path
from tutr.course import HOST_ATTESTED_01, CourseError, open_course

try:
    course = open_course(
        Path("./examples/minimal"),
        context=HOST_ATTESTED_01,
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

Tutr accepts courses declaring `spec: "0.1"` and refuses earlier formats.
The default context is `HOST_ATTESTED_01`, with Tutr's ordinary `host-attested` policy.
A caller may retain the optional `protected` installation policy, but no protected teaching authority is provided.
The frozen `course.context` discloses the selected Tutr policy.
The [teaching-session SDK](docs/sessions.md) derives settlement from required reported evidence and honest learner attribution.
Unsupported context is refused before installation writes.
Existing development installations are not silently reinterpreted as 0.1.

`open_course` returns a frozen `CourseDefinition` with immutable mappings and ordered lesson tuples.
It checks the pinned schemas, Markdown structure, curriculum order, identifiers, check ownership, objectives, assessments and contained resources.
Lesson IDs come from their containing folder names; moving the whole course keeps them unchanged.
Unknown optional fields are ignored; `warnings` reports them without activating extensions.
The YAML interpretation is 1.2: `true` and `false` are booleans; `yes`, `no`, `on` and `off` remain strings.
Duplicate mapping keys and unsafe YAML tags refuse the read.

Only `summary` is catalogue-safe.
It contains the authored `name`, `description`, `version`, `license`, `compatibility` and `spec` fields when present.
Other definition fields contain tutor-addressed material, assessment criteria and quiz keys.
Applications must enforce audience rules before presenting that material.
The summary projection uses course metadata only; full course validation separately checks local tutor files.
Definitions omit teaching content from their default representation.

Tutr retains its own internal content identity; Agent Courses 0.1 does not define that format.
It includes paths, normalised text line endings, literal link text and empty included directories.
Parsing and hashing use one captured byte view; observed changes during capture refuse the read.
Identity proves authored bytes, not publisher authenticity or course safety.
The reader checks fixture structure and never runs authored checks to qualify their behaviour.

`CourseError.code` is `invalid_context` for unsupported interpretation, `invalid_course` for unreadable, unsafe or invalid content, or `unsupported_source` for a remote source.
Each finding has a stable code, a relative source location and a short diagnostic.
No authored commands, network requests, model calls, project writes or feedback collection occur.
This reader remains local and read-only. Use the separate installation operations below for Git sources and project preparation.
A later read sees any changes to the local source; this operation does not install or retain a snapshot.

The [bundled provenance](src/tutr/resources/contracts/0.1/PROVENANCE.json) records the upstream source and exact hashes.
The data ships under the [Apache-2.0 licence](LICENSE).
Tutr-owned identity vectors and pinned Agent Courses 0.1 examples test the implementation independently.

### Set a course-wide tutor style

Add `metadata.tutr.tutor` to the YAML frontmatter of `COURSE.md`, as in the
[reusable prompt example](examples/reusable-prompt/COURSE.md):

```yaml
metadata:
  tutr:
    tutor:
      persona: A writing coach who helps learners sharpen their own ideas.
      tone: Warm, plainspoken and concise.
```

Declare either or both fields as non-blank text. `persona` describes the role
the tutor adopts; `tone` describes how it speaks. This optional Tutr extension
applies throughout the course, not just to one lesson. It guides the tutor's
replies without changing authored prompts or assessment rules. Courses without
it keep the tutor's normal style.

## Install and prepare a course

From this checkout, use the [small example course](examples/minimal/COURSE.md):

```python
from pathlib import Path
from tutr.course import (
    HOST_ATTESTED_01, install_course, prepare_project, prepare_lesson,
)

workspace = Path("./learning")
workspace.mkdir(exist_ok=True)
installed = install_course(
    Path("examples/minimal"), workspace=workspace,
    context=HOST_ATTESTED_01,
)
project = prepare_project(installed, choice="./starter", destination="my-project")
copied = prepare_lesson(installed, project, "make")
print(project.root, copied)
```

The installed course is retained under `.agents/course-snapshots/<digest>/<course>/`.
The shareable `.agents/courses.lock` records its identity, version, source and selected Tutr profile.
Local paths never enter that lock.
Git sources use `gh:owner/repo@tag#course` or `git+https://host/repo@tag#course`.
Omit the revision to resolve the default branch once, or use a full commit.
Installation accepts direct filesystem paths through `Path`; explicit `./` strings follow the contract reference grammar.
Git runs with a 60-second timeout per operation and no interactive authentication prompt.
It uses the caller's configured Git credentials, without checking out files, running hooks, filters or project scripts.
Submodules are refused.

`prepare_project` requires a supplied choice when a course offers alternatives.
Selecting an `own` project is explicit, even when it is the only option.
An `own` project must exist. A local folder or Git project needs an explicit fresh or empty destination.
Projects use `own`, `./folder` or a pinned `git+https://host/repository@ref`; Git project subfolders are unsupported.
Git metadata is generated locally with a detached HEAD and a new index; remote working-tree configuration and hooks are never copied.
Local project options resolve inside the installed course, never the author's original folder.
Copying materialises contained source links as ordinary files or directories.
It preserves whether a file is executable through retention and editable copies.
Execution permission does not invoke the file; preparation never runs authored code.
Permissions are not part of portable course identity.
Every source and target is checked before any project file is written.
Existing files are never replaced; a collision refuses the entire selected copy.
`prepare_lesson` copies the full inventory of that lesson's `starter/` folder.
A lesson without starter files returns an empty tuple.

For later inspection, call `open_installed_course("minimal", workspace=workspace)`.
It verifies retained bytes and retained Tutr profile without fetching a newer source.
The selected profile cannot change on an individual preparation or repeated installation.
The lock and retained installation context must agree before interpreting the snapshot.
Missing or unsupported retained context refuses with recovery advice.
Earlier-format installations are refused with recovery advice; they are never relabelled as 0.1.
An identical install reuses the pin.
For changed content, [preview and accept an upgrade](docs/upgrades.md) through `Session.preview_upgrade` and `AcceptUpgrade`.
The SDK captures the previewed bytes and waits for learner confirmation before committing the upgrade.
Keep the existing editable project when resuming; preparation is a first-start operation and does not resume a session.
Repeated starter or lesson preparation refuses existing files.

Installation findings use `CourseError` with `invalid_source`, `source_unavailable`, `pin_conflict`, `choice_required`, `copy_conflict`, `invalid_destination` or `recovery_required`.
Invalid course content retains the reader's `invalid_course` findings.
If publication fails, preserve the installation files for inspection; this API does not reconstruct unfinished transitions.
The retained Tutr profile lives outside authored snapshots, in locally excluded installation metadata.
These same-user files are installation facts, not protected provenance or learner confirmation.
These installation operations grant no learning credit and qualify no host.
Installation currently supports local POSIX filesystems on macOS and Linux; network filesystems and Windows are unsupported.

## Teaching sessions

Use the [session SDK guide](docs/sessions.md) for typed actions, host reporting services, learner gates, truthful progress and recovery. The engine uses the same retained courses and durable records. The [command-check adapter](docs/commands.md) uses supplied native permission and execution services. Native observation and assessment controls are supplied through `HostServices.observations` and `HostServices.assessment_controls`. Their guarantees remain honest host assertions. Run `tutr progress COURSE` to see where you are and what is left, or see the [learner CLI guide](docs/cli.md).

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
