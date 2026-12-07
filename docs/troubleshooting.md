---
title: Troubleshooting
description: Recover from missing tools, plugin discovery problems, source failures and course/session refusals without losing learner state.
---

Start with the failing command's code, message and advice.
Keep the learning workspace intact; deleting `.agents/` can destroy the information needed to recover.

## Check prerequisites in the same environment

```bash
git --version
uv --version
```

Install missing tools from the official [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/) instructions.
The agent host needs its usual account, model and network access; Tutr supplies none of those.
The installed SDK supports Python 3.12 or later and local POSIX filesystems on macOS and Linux.
Windows and network filesystems are not supported installation targets; see [supported platforms](stability.md#supported-platforms).

## `tutr` is not found

The plugin uses its own launcher; it does not require a globally installed `tutr` command.
For the standalone CLI:

```bash
uv tool install --python 3.12 'git+https://github.com/tutr-dev/tutr.git'
tutr --version
```

If uv says its tool directory is missing from `PATH`, follow its `uv tool update-shell` guidance and restart the terminal or host.
Check the command from the same environment that will use it.
Node is not needed to run the installed Tutr CLI; it is a contributor/docs build dependency.

## The plugin is unavailable

Confirm it is installed in the host you are using, not just another terminal or editor.
Reopen the host after installation if it has not discovered the plugin.
Check the host's plugin manager, then follow the matching [Claude Code or Codex installation steps](quickstart.md#add-the-plugin).
If the sandbox cannot launch uv, approve only the expected Tutr launcher command and retry as instructed.
Do not turn off the host's general permission checks.

## The plugin cannot find the Tutr package

The launcher defaults to `tutr-dev==0.1.0`, which is not published on PyPI yet.
Set the Git package source before starting your host:

```bash
export TUTR_FROM='git+https://github.com/tutr-dev/tutr.git'
```

Restart Claude Code or Codex from that same terminal so the launcher inherits the setting.
Follow the [quickstart prerequisites](quickstart.md#before-you-start) for repository access.
For the example, use the quickstart's explicit Git source while its versioned tag is unpublished.

## The GitHub course cannot be fetched

Use the repository clone URL or [GitHub shorthand](course-sources.md), not its `/tree/` web page URL.
Check the tag/full commit and the course subfolder, including capitalisation.
Confirm that your normal Git credentials can read the repository from the host environment.
Private repositories return access failures until that login is available.
Git operations are non-interactive and time out after 60 seconds per operation.

Do not paste a token into the command or URL.
Retained courses do not need a fresh fetch to resume, but a new remote course cannot be installed offline.

## The course is missing or progress looks empty

Run `tutr list` from the original learning folder.
The default workspace is the current directory, not a parent folder discovered automatically.
From elsewhere, add `--workspace /path/to/learning`.
Use the installed course name, not a registry alias or the GitHub repository name.

Keep hidden workspace files as well as learner project files when backing up.
Do not create a new installation and expect it to reconstruct an old conversation's progress.

## A course or action is refused

| Code | What to do |
| --- | --- |
| `invalid_source` | Use a supported credential-free source form; check the selected folder. |
| `source_unavailable` | Check network, Git access and the requested tag/commit. |
| `invalid_course` | Authors should run `tutr course validate PATH --strict` and inspect every finding. |
| `pin_conflict` | Keep the current pin; use an explicit SDK upgrade or a separate author preview workspace. |
| `choice_required` | Select one of the course's declared project choices. |
| `invalid_destination`, `copy_conflict` | Choose a fresh or empty copy destination; do not overwrite learner work. |
| `confirmation_required` | Wait for a real learner reply before the agent confirms on their behalf. |
| `stale_revision` | Read the current session before proposing a fresh action. |
| `request_conflict` | Do not reuse one request key for two different actions. |
| `unsupported_capability` | Supply the required host service; the CLI cannot execute command checks. |
| `recovery_required` | Stop and preserve state for inspection; do not edit or delete records. |

These are operation codes, not a complete validator finding catalogue.
Validation also returns findings with a specific `code`, `path` and `message`.
`req-course-name` means the course's `name` does not match its folder, or its repository name for a root-level Git course.
See [CLI envelopes and exit codes](cli.md#the-envelope) for automation.

## Starter files were not copied

`starter_not_copied` means the lesson started, but Tutr could not safely copy its starter inventory.
Existing files are never replaced. Inspect the project and warning before proceeding.
Do not delete learner work just to make a copy succeed.
The [CLI reference](cli.md#advance-verbs) explains complete and partial copy retries.

## Report a reproducible problem

Include the Tutr version, operating system, host, command and redacted code/message/advice in a [GitHub issue](https://github.com/tutr-dev/tutr/issues).
For an authoring problem, include a minimal course you can share and its validator findings.
Leave out credentials, private course rubrics and private learner records.
