# Tutr

Tutr turns the agent you already use into a one-to-one tutor.
You work on something real in your own folder, one step at a time.
The tutor teaches and builds alongside you, while you make the decisions and explain your choices.
Courses are plain Markdown folders in the open [Agent Courses](https://github.com/agentcourses/agentcourses) format.

This repository holds the Tutr SDK and CLI, distributed on PyPI as `tutr-dev`, and the Tutr plugin for Claude Code and Codex.
Everything here is [Apache-2.0](LICENSE).

> **Status:** `0.1.0` is an early release.
> It supports macOS and Linux, and teaches through Claude Code and Codex.
> Host qualification is unfinished: Tutr trusts the host to report checks and learner replies honestly.
> `tutr-dev` is not on PyPI yet. Until it is, run Tutr from GitHub with `uvx --from git+https://github.com/tutr-dev/tutr tutr`, and set `TUTR_FROM=git+https://github.com/tutr-dev/tutr` for the plugin.

## Learn with your agent

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
You never install Tutr by hand: the plugin runs it through uv.

In Claude Code:

```text
/plugin marketplace add tutr-dev/tutr
/plugin install tutr@tutr-dev
```

In Codex, add the marketplace, then install `tutr` from `/plugins`:

```text
codex plugin marketplace add tutr-dev/tutr
```

Then ask your agent to "start the Tutr example".
It teaches you to write a prompt you can reuse, in a folder you choose.
The tutor teaches each step, waits for your decisions, and credits only your own replies.
Your progress stays in your folder's `.agents/` directory.
To carry on in a new conversation, ask your agent to "resume my Tutr course".
See [the plugin guide](plugins/tutr/README.md) for details.

## Write a course

A course is a folder with a `COURSE.md` and one folder per lesson, each with a `LESSON.md`:

```text
my-course/
  COURSE.md
  intro/
    LESSON.md
  make/
    LESSON.md
    starter/
      plan.md
  finish/
    LESSON.md
    tutor/
      rubric.md
```

Each lesson declares its own checks, objectives and assessments in its frontmatter.
Scaffold a course and validate it with the CLI:

```bash
uvx --from tutr-dev tutr course init my-course --title "My first course"
uvx --from tutr-dev tutr course validate my-course
```

Then ask your agent to start the course from that folder; the plugin adds local folders as well as GitHub sources.
The [examples](examples/) show a minimal course, a quiz with reteaching and a course-wide tutor style.

## Build on the SDK

```bash
python -m pip install tutr-dev
```

```python
from pathlib import Path
from tutr.course import HOST_ATTESTED_01, open_course

course = open_course(Path("examples/minimal"), context=HOST_ATTESTED_01)
print(course.summary["name"], [lesson.id for lesson in course.lessons])
```

Python 3.12 is supported. The distribution is `tutr-dev`; the import and command are `tutr`.

## Documentation

| Guide | What it covers |
| --- | --- |
| [The learner command line](docs/cli.md) | Every `tutr` command, its JSON envelope and exit codes. |
| [Reading and installing courses](docs/sdk.md) | Opening, validating, pinning and preparing courses through the SDK. |
| [Teaching sessions](docs/sessions.md) | Typed actions, host services, learner gates, progress and recovery. |
| [Command checks](docs/commands.md) | Running declared command checks through a host's permissions. |
| [Course upgrades](docs/upgrades.md) | Previewing changed course content and accepting it. |
| [The Tutr plugin](plugins/tutr/README.md) | How the Claude Code and Codex plugin runs Tutr. |
| [Changelog](CHANGELOG.md) | What each release added and its known limits. |

## Contributing

Bug reports, course-format questions and pull requests are welcome.
Read [CONTRIBUTING.md](CONTRIBUTING.md) to set up the checks, and [SECURITY.md](SECURITY.md) to report a vulnerability privately.
Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).
