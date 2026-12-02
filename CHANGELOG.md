# Changelog

This file records each Tutr release, newest first.
Each release publishes the `tutr-dev` distribution to PyPI; the import and command remain `tutr`.
A release is the `v<version>` tag that matches `tutr.__version__`.

## 0.1.0 - Unreleased

The first published release of Tutr.
It reads Agent Courses 0.1 folders and teaches through durable sessions.
The Tutr plugin runs it with `uvx --from tutr-dev==0.1.0`, so learners never install Tutr by hand.

### Added

- A typed SDK that reads Agent Courses 0.1 folders, refuses earlier formats and reports stable findings.
- Pinned course installation from local folders and Git sources, with safe preparation of editable projects and lesson starter files.
- Teaching sessions with permission-backed command checks, bounded observations and controlled explain-back.
- Upgrade preview: the learner confirms changed course content before it replaces the installed course.
- The `tutr` command for course installation and learner sessions.
- `tutr course init` scaffolds an editable Agent Courses 0.1 course without a learner workspace.
- `tutr course validate` checks local courses without installing them, with JSON diagnostics and optional strict warning handling.
- The Tutr plugin for Claude Code and Codex, with a launcher pinned to this release.
- Publication to PyPI through trusted publishing, with signed attestations.

### Known limits

- Host qualification remains unfinished.
- Installation supports local POSIX filesystems on macOS and Linux; network filesystems and Windows are unsupported.
