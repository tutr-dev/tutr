# Changelog

This file records each Tutr release, newest first.
Each release publishes the `tutr-dev` distribution to PyPI; the import and command remain `tutr`.
A release is the `v<version>` tag that matches `tutr.__version__`.

## 1.0.0rc2 - Unreleased

The second release candidate for Tutr 1.0.0.
It carries the Tutr Done brand; courses, sessions and commands behave as in 1.0.0rc1.
The Tutr plugin runs it with `uvx --from tutr-dev==1.0.0rc2`.

### Changed

- The Tutr Done brand in the README and documentation site, with package and plugin descriptions that name no host.
- `tutr --help` opens with the same summary as the package description.

## 1.0.0rc1 - 2026-12-10

The first release candidate for Tutr 1.0.0, and the first published release.
It reads Agent Courses 0.1 folders and teaches through durable sessions.
The Tutr plugin runs it with `uvx --from tutr-dev==1.0.0rc1`, so learners never install Tutr by hand.
The [stability policy](docs/stability.md) says what 1.0.0 will keep compatible; it applies from 1.0.0.

### Added

- A typed SDK that reads Agent Courses 0.1 folders, refuses earlier formats and reports stable findings.
- Pinned course installation from local folders and Git sources, with safe preparation of editable projects and lesson starter files.
- Teaching sessions with permission-backed command checks, bounded observations and controlled explain-back.
- Upgrade preview: the learner confirms changed course content before it replaces the installed course.
- The `tutr` command for course installation and learner sessions.
- `tutr course init` scaffolds an editable Agent Courses 0.1 course without a learner workspace.
- `tutr course validate` checks local courses without installing them, with JSON diagnostics and optional strict warning handling.
- `open_course(..., strict=True)` treats validation warnings as failures in the SDK, as `tutr course validate --strict` does.
- Authoring warnings for one-question or two-option quizzes, single-criterion rubrics and objectives proved only by an optional check.
- Optional `feedback` for individual wrong quiz options, shown to the tutor as `quiz-feedback`.
- Entering review requires every required check to pass; the refusal carries the `required-checks-pending` finding.
- A missing installed course names the workspace that Tutr searched.
- Validation findings that name the field or file to fix, each listed in the [validation codes guide](docs/validation-codes.md).
- Agent Courses file and metadata rules enforced at validation and installation; courses pinned under earlier rules still resume.
- Optional companion videos for a course or lesson under `metadata.tutr.videos`, with start and end times and a local transcript; see [authoring](docs/authoring.md#add-an-optional-companion-video).
- `tutr mcp serve`, a local stdio MCP server for every course installed in a workspace, from the optional `tutr-dev[mcp]` extra.
- `tutr.conformance` provider test suites and a [host qualification harness](docs/host-qualification.md) for adapters and hosts.
- The Tutr plugin for Claude Code and Codex, with a launcher pinned to this release.
- Publication to PyPI through trusted publishing, with signed attestations, after the wheel and sdist install and run on macOS and Linux at Python 3.12, 3.13 and 3.14.
- Support for Python 3.12 or later, with runtime dependencies that declare minimum versions only.
- CLI and storage schemas published at the addresses their `$id` names.
- A [stability policy](docs/stability.md), a [threat model](docs/threat-model.md) and [host qualification](docs/hosts.md) criteria.

### Known limits

- No host is qualified yet; [host qualification](docs/hosts.md) lists the evidence each needs.
- Installation supports local POSIX filesystems on macOS and Linux; network filesystems and Windows are unsupported.
