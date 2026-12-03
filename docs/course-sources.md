---
title: Course sources and GitHub
description: Start courses directly from GitHub, or install from HTTPS Git repositories and local folders with explicit pins.
---

A course can live at a repository root, in a repository subfolder or on your machine.
Tutr validates and retains its content before a session uses it.
You do not need to clone a GitHub course by hand.

## Start from GitHub

From your learning workspace:

```bash
tutr start 'https://github.com/tutr-dev/tutr.git#examples/reusable-prompt'
```

Tutr validates and installs the source, pins its snapshot and opens the first lesson's goal.
The learner runs this short form themselves: the command is their consent to start.
Run the same source again in the same workspace to resume without fetching.
The example course is named `reusable-prompt`, matching its selected subfolder.
Public repositories need no special Tutr login; private repositories use your configured Git credentials.

GitHub shorthand is useful when sharing a course:

```bash
tutr start 'gh:owner/repository@v1.0.0#courses/my-course'
```

Replace the owner, repository, tag, folder and course name with the publisher's values.
Omit `#courses/my-course` when `COURSE.md` is at the repository root.
For a root course, its `name` must match the repository name without `.git`.
For a subfolder course, its `name` must match the last folder segment, such as `my-course` above.
For example, `name: intro` belongs in an `intro` repository or an `#intro` subfolder, not at the root of `my-courses`.
Quote sources containing `#` so your shell passes the complete reference.

`tutr start 'github.com/owner/repository@v1.0.0#courses/my-course'` is another supported spelling.

## Install separately for a host

Hosts can retain the two-step acquisition and explicit, learner-confirmed start flow:

```bash
tutr course add 'gh:owner/repository@v1.0.0#courses/my-course'
tutr start my-course --project own --confirmed-by learner --key start-1
```

Ask the learner before passing `--confirmed-by learner`, and use a project option the course actually declares.
Use `tutr list` to find the installed name; it may differ from the repository name for a subfolder course.
For a separate learner-run install, `tutr install SOURCE` followed by `tutr start NAME` remains available.

## Supported source forms

| Source | Example | Command |
| --- | --- | --- |
| Local course | `./my-course` | `tutr start ./my-course` |
| GitHub HTTPS | `https://github.com/owner/repository` | `tutr start 'https://github.com/owner/repository'` |
| GitHub short URL | `github.com/owner/repository` | `tutr start 'github.com/owner/repository'` |
| GitHub default branch | `gh:owner/repository` | `tutr start 'gh:owner/repository'` |
| GitHub tag and subfolder | `gh:owner/repository@v1.0.0#courses/my-course` | `tutr start 'gh:owner/repository@v1.0.0#courses/my-course'` |
| HTTPS Git repository | `https://example.com/team/my-course.git` | `tutr install 'https://example.com/team/my-course.git'` |
| HTTPS tag and subfolder | `git+https://example.com/team/repository@v1.0.0#courses/my-course` | `tutr course add 'git+https://example.com/team/repository@v1.0.0#courses/my-course'` |

An `@revision` is a tag or full commit ID, not a branch name.
Omitting it resolves the repository's default `HEAD` once.
Use a reviewed release tag for a readable command, or a full commit for an immutable source reference.
The resolved commit and captured content identify what was actually installed.
An existing course pin is not silently replaced by another source or revision with different content; Tutr refuses the conflict.

SSH, SCP-style refs, ZIP downloads, GitHub `/tree/` browser URLs and Git submodules are not supported course sources.
Use the repository's HTTPS clone URL or GitHub shorthand instead.

## Private repositories and credentials

Tutr uses Git's configured credentials in the environment running the command.
Authenticate Git for that repository before starting the host or launcher.
No interactive Git login prompt opens during acquisition; a missing login causes `source_unavailable`.

Do not put a token, username/password pair or other credential in the source URL.
Confirm access using your normal Git tooling in the same environment.
A login available in one terminal might not be available inside your agent's sandbox.

Installing a course does not execute its authored commands, checkout hooks or filters.
It also does not verify the publisher's identity or make the content trustworthy.
Keep the host's permission checks enabled during lessons.

## Local courses and pinned copies

```bash
tutr course validate ./my-course --strict
tutr start ./my-course
```

Local validation is read-only and accepts a directory, not a remote reference.
Run the short start form yourself; it is your consent to begin.
Use `./` for a folder in the current directory; a bare name means an already installed course.
The path is relative to where you run the command, even when you pass `--workspace`.
To install without starting, use `tutr course add ./my-course` instead.
The installed snapshot is separate from the author's working files.
Editing those source files later does not change the installation.

Repeated installation keeps an existing pin; conflicting content can refuse with `pin_conflict`.
Do not delete state to force an update.
Use an [upgrade preview and learner acceptance](upgrades.md) through an SDK integration, or a separate preview workspace while authoring.

## Optional registry aliases

`tutr install` can resolve a short name through a local JSON file:

```json
{
  "starter-course": "https://github.com/example/my-course.git"
}
```

Set `TUTR_COURSE_REGISTRY` to that file's path and run `tutr install starter-course`.
The alias is not a hosted catalogue or trust guarantee.
Continue using the course's installed name, which may differ from the alias.

For project choices and consent at startup, see the [CLI reference](cli.md#starting-a-course).
