<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
  <img alt="Tutr: turn the agent you already use into a one-to-one tutor." src=".github/assets/banner-light.svg" width="100%">
</picture>

An open SDK and CLI that run [Agent Courses](https://github.com/agentcourses/agentcourses) inside Claude Code, Codex and other agent hosts, with durable, truthful progress.

[![CI](https://github.com/tutr-dev/tutr/actions/workflows/gates.yml/badge.svg?branch=main)](https://github.com/tutr-dev/tutr/actions/workflows/gates.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12–3.14](https://img.shields.io/badge/python-3.12%E2%80%933.14-blue.svg)](pyproject.toml)
[![Agent Courses 0.1](https://img.shields.io/badge/Agent%20Courses-0.1-informational.svg)](https://github.com/agentcourses/agentcourses)
[![Status: early release](https://img.shields.io/badge/status-early%20release-orange.svg)](CHANGELOG.md)

[Quick start](#quick-start) ·
[Write a course](#write-a-course) ·
[SDK](#build-on-the-sdk) ·
[Docs](#documentation) ·
[Contributing](#contributing)

</div>

---

Tutr teaches by doing.
You work on something real in your own folder, one step at a time.
Your agent teaches each step and builds alongside you, while you make the decisions and explain your choices.
Tutr keeps the course state, decides what counts as progress and tells the agent what to do next.

```console
$ tutr course add ./examples/minimal
Added course minimal.

$ tutr start minimal
Started minimal, which is at lesson intro, step goal.

Choose a small goal for your project.

$ tutr progress minimal
minimal is at lesson intro, step goal; 0 of 3 lessons passed, 0 skipped, 3 left (intro, make, finish); 0 objectives evidenced, host-attested assurance; current streak: 0 days. Earned badges: none.
```

## Why Tutr

- **Courses are plain Markdown.** A course is a folder of `COURSE.md` and `LESSON.md` files in the open Agent Courses format. You can review it, diff it and fork it.
- **Bring your own agent.** Tutr runs inside the agent you already pay for. It pays for no inference and runs no learner code itself.
- **Progress is honest.** An objective counts as met only when its evidence and the learner's own decisions are reported. Skipped work never shows as passed.
- **State stays local.** Sessions live in your folder's `.agents/` directory, survive restarts and need no account.
- **Agents get one clear next step.** Every command can return a JSON envelope with the current step, the legal actions and advice for the agent.

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
The plugin runs Tutr through uv, so there is nothing else to install.

**Claude Code**

```text
/plugin marketplace add tutr-dev/tutr
/plugin install tutr@tutr-dev
```

**Codex**: add the marketplace, then install `tutr` from `/plugins`.

```text
codex plugin marketplace add tutr-dev/tutr
```

Then ask your agent to **"start the Tutr example"**.
It teaches you to write a prompt you can reuse, in a folder you choose.
To pick up later in a new conversation, ask it to **"resume my Tutr course"**.
The [plugin guide](plugins/tutr/README.md) has the details.

> [!NOTE]
> `1.0.0rc1` is a release candidate for Tutr 1.0.0.
> Run the CLI with `uvx --from tutr-dev==1.0.0rc1 tutr`, or install it with `uv tool install tutr-dev==1.0.0rc1`.

## Write a course

A course is a folder with a `COURSE.md` and one folder per lesson, each with a `LESSON.md`.
Each lesson declares its objectives, checks and assessments in its frontmatter.

```text
my-course/
├── COURSE.md
├── intro/
│   └── LESSON.md
├── make/
│   ├── LESSON.md
│   └── starter/
│       └── plan.md
└── finish/
    ├── LESSON.md
    └── tutor/
        └── rubric.md
```

Scaffold a course and validate it:

```console
$ uvx --from tutr-dev tutr course init my-course --title "My first course"
Scaffolded course my-course.
Created COURSE.md
Created intro/LESSON.md
Created intro/tutor/rubric.md

$ uvx --from tutr-dev tutr course validate my-course
Course my-course is valid.
```

Then ask your agent to start the course from that folder.
The plugin installs local folders as well as GitHub and Git sources.
The [examples](examples/) show a [minimal course](examples/minimal/), a [quiz with reteaching](examples/quiz-reteach/) and a [course-wide tutor style](examples/reusable-prompt/).

## Build on the SDK

```bash
python -m pip install tutr-dev
```

```python
from pathlib import Path
from tutr.course import HOST_ATTESTED_01, open_course

course = open_course(Path("examples/minimal"), context=HOST_ATTESTED_01)
print(course.summary["name"], [lesson.id for lesson in course.lessons])
# minimal ['intro', 'make', 'finish']
```

The distribution is `tutr-dev`; the import and the command are `tutr`.
Python 3.12, 3.13 and 3.14 are supported on macOS and Linux.

## Documentation

| Guide | What it covers |
| --- | --- |
| [Command line](docs/cli.md) | Every `tutr` command, its JSON envelope and exit codes. |
| [Reading and installing courses](docs/sdk.md) | Opening, validating, pinning and preparing courses through the SDK. |
| [Teaching sessions](docs/sessions.md) | Typed actions, host services, learner gates, progress and recovery. |
| [Command checks](docs/commands.md) | Running declared command checks through a host's permissions. |
| [Course upgrades](docs/upgrades.md) | Previewing changed course content and accepting it. |
| [Plugin](plugins/tutr/README.md) | How the Claude Code and Codex plugin runs Tutr. |
| [Stability and versioning](docs/stability.md) | What each release keeps compatible, and the supported platforms. |
| [Threat model](docs/threat-model.md) | What Tutr trusts, what it protects, and what it cannot prove. |
| [Host qualification](docs/hosts.md) | Which agent hosts are qualified, and the evidence each needs. |
| [Changelog](CHANGELOG.md) | What each release added and its known limits. |
| [Releasing](RELEASING.md) | How maintainers publish a release to PyPI. |

## Status

`1.0.0rc1` is the first release candidate for Tutr 1.0.0, for macOS and Linux, teaching through Claude Code and Codex.
The [stability policy](docs/stability.md) says what 1.0.0 will keep compatible, and [host qualification](docs/hosts.md) says which hosts are qualified so far.
The default `host-attested` profile trusts the host to report checks and learner replies honestly; it cannot independently prove where a reply came from.
See the [changelog](CHANGELOG.md) for known limits.

## Contributing

Bug reports, course-format questions and pull requests are welcome.
Read [CONTRIBUTING.md](CONTRIBUTING.md) to set up the checks, and [SECURITY.md](SECURITY.md) to report a vulnerability privately.
Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## License

Tutr is licensed under [Apache-2.0](LICENSE).
