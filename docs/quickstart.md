---
title: Start learning with Tutr
description: Add the Tutr plugin to Claude Code or Codex and start an example course.
---

Tutr turns your agent into a tutor that follows a course, checks your work and remembers your progress.
The quickest way in is the plugin for Claude Code or Codex.

## Before you start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/downloads).
Use a folder where you want to learn and save your work.
The plugin fetches Tutr for you; you do not need a separate Python package install.
Your host supplies its usual model, account and network access.
The current SDK supports local POSIX workspaces on macOS and Linux; Windows is not a supported installation target.

The `tutr-dev` package is not on PyPI yet.
Set the plugin's package source in the terminal where you will start your host:

```bash
export TUTR_FROM='git+https://github.com/tutr-dev/tutr.git'
```

Start Claude Code or Codex from that same terminal so its launcher inherits `TUTR_FROM`.
Restart an already open host from this terminal after setting it.
Git must be able to read the Tutr repository; private access requires configured credentials.

## Add the plugin

### Claude Code

Start Claude Code with `claude` from the terminal above, then run these commands inside it:

```text
/plugin marketplace add tutr-dev/tutr
/plugin install tutr@tutr-dev
```

### Codex

Add the marketplace from your terminal:

```bash
codex plugin marketplace add tutr-dev/tutr
codex
```

Then open `/plugins` in Codex and install `tutr` from the `tutr-dev` marketplace.

## Start your first course

Ask your agent:

```text
Start the Tutr course at gh:tutr-dev/tutr#examples/reusable-prompt.
```

Use this explicit source while the versioned example tag is unpublished.
Tutr pins the current repository snapshot when the course is first installed.
The agent installs the example and guides you through its first lesson.
Approve the Tutr launcher command when your host asks.
Keep the host's permission checks enabled.
If uv cannot start inside the sandbox, approve the launcher command and retry as instructed.

Your workspace's `.agents/` folder retains the course pin and session progress.
Return to the same folder and ask your agent to resume the course.
See [while you learn](learning.md) for saved progress, project files and stopping safely.

## Take a course from GitHub

Courses do not need a manual clone.
With [the standalone CLI installed](#use-the-cli-instead), start a GitHub course in one command:

```bash
tutr start 'https://github.com/tutr-dev/tutr.git#examples/reusable-prompt'
```

Tutr installs and pins the source, then opens the first goal.
Run the same source again in the same workspace to resume from the saved snapshot without fetching.
`github.com/owner/repository` and `gh:owner/repository` also work, with optional `@tag` or `@commit` and `#folder` selectors.
For a publisher's course, follow their exact repository, tag and subfolder instructions.
See [course sources and GitHub](course-sources.md) for authentication and the separate install/start flow for hosts.

## What to expect

The tutor introduces a goal, waits for your agreement and helps you do the work.
Checks and explain-back steps record evidence of what you can do, rather than just marking content as read.
Hints and quizzes help you practise; they do not award objective credit on their own.

Tutr trusts the host to relay your replies and report checks honestly.
It does not independently verify who is typing or qualify the host's security controls.
See [how Tutr works](concepts.md) for the boundaries.

## Use the CLI instead

For authors and integrators, install the CLI from Git with uv:

```bash
uv tool install --python 3.12 'git+https://github.com/tutr-dev/tutr.git'
tutr --help
```

The distribution is `tutr-dev`; the command and Python import are `tutr`.
Python 3.12 or later is required; 3.12, 3.13 and 3.14 are tested. Node is only needed to develop this repository or build these docs.
These docs track the current repository. From an existing checkout, `uv tool install --python 3.12 .` is the local alternative.
Git must be able to read the repository; private access requires configured credentials.

From a checkout of [the Tutr repository](https://github.com/tutr-dev/tutr), try:

```bash
tutr course validate examples/minimal
tutr course add ./examples/minimal
tutr list
tutr start minimal
tutr progress minimal
```

`tutr start` shows the lesson goal; the agent or host drives the teaching steps.
The [CLI reference](cli.md) covers project selection, JSON envelopes and the full session workflow.

## Next steps

- [Write your first course](authoring.md) with a scaffold and a local validator.
- [Troubleshoot setup](troubleshooting.md) without deleting your saved state.
- [Explore the CLI](cli.md) to install courses and inspect progress.
- [Integrate the SDK](sdk-quickstart.md) to connect your own harness.
