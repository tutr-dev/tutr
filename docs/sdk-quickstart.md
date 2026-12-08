---
title: Build with the SDK
description: Read, install and reopen an Agent Course from Python, then connect the session engine to your own agent host.
---

The Python SDK handles courses, pins and durable session transitions.
Your application supplies the agent, learner interface and host services; Tutr is not a hosted model or ready-made web tutor.

## Install the package

Use Python 3.12 or later in your application's environment; 3.12, 3.13 and 3.14 are tested:

```bash
uv add 'tutr-dev @ git+https://github.com/tutr-dev/tutr.git'
```

The distribution is `tutr-dev`; import `tutr`.
This installs from Git rather than assuming a PyPI release exists.
The repository must be readable through your configured Git credentials if it is private.
Installed Tutr does not require Node or an agent framework dependency.
Its runtime dependencies declare lower bounds only, so they resolve beside your application's own pins.
The current installation/storage implementation targets local POSIX filesystems on macOS and Linux, not Windows or network filesystems.

## Inspect a local course

From a checkout of the Tutr repository:

```python
from pathlib import Path

from tutr.course import CourseError, open_course

try:
    course = open_course(Path("examples/reusable-prompt"))
except CourseError as error:
    print(error.code)
    for finding in error.findings:
        print(finding.code, finding.path, finding.message)
else:
    print(dict(course.summary))
    print(course.identity)
```

`open_course` is local and read-only; it neither installs nor executes authored code.
`summary` is catalogue-safe metadata.
The remaining definition contains tutor-only material, including private rubrics and quiz keys.
Do not send the entire definition to a learner or untrusted client.

## Install and reopen a session

```python
from pathlib import Path

from tutr.course import HOST_ATTESTED_01, install_course, open_installed_course
from tutr.session import Session

workspace = Path("learning")
workspace.mkdir(exist_ok=True)
installed = install_course(
    Path("examples/reusable-prompt"),
    workspace=workspace,
    context=HOST_ATTESTED_01,
)
name = installed.course.summary["name"]
retained = open_installed_course(name, workspace=workspace)
session = Session.open(workspace, name)
view = session.view()
print(retained.course.identity, view.revision, view.legal_actions)
```

For Git acquisition, `install_course` also accepts a supported source string such as `gh:owner/repository@v1.0.0#courses/my-course`.
Use [supported source syntax](course-sources.md), or a `Path` object for a local directory as shown above.
Reading an installation verifies the retained content without fetching a newer version.

This snippet opens a controller and reads state; it does not perform a tutoring conversation or award progress.
Use one controller during an active interaction and reopen it to resume committed history after restart.

For complete reader and project-preparation details, see the [course SDK reference](sdk.md).

## Connect the host, then drive actions

The [session SDK guide](sessions.md) covers typed actions, views, revisions, retries and the complete host contract.
Supply `HostServices` when opening a session for operations that need learner consent, evidence or judgement.
Drive only actions legal in the current view, using its revision and a fresh bounded request key.
Retry one intended action with the same key; do not generate a new action just because its response was lost.

| Host responsibility | Reference |
| --- | --- |
| Relay real learner replies and consent | [Session reports](sessions.md#supply-host-reports) |
| Present learner-safe views, not private teaching material | [Session guide](sessions.md) |
| Inspect saved work and report evidence honestly | [Observations](sessions.md#supply-host-reports) |
| Ask permission and execute authored command checks | [Command adapter](commands.md) |
| Pause all project-writing tools during explain-back | [Assessment controls](sessions.md#supply-host-reports) |
| Preview and explicitly accept content changes | [Course upgrades](upgrades.md) |

Missing capabilities refuse rather than silently becoming available.
The supported context is host-attested; operation bindings do not authenticate a human or create a sandbox.
See [Tutr and the host's different jobs](concepts.md#tutr-and-the-host-have-different-jobs).

This SDK does not ship a FastAPI/React tutor, hosted persistence adapters or a provider/model integration.
Build those application concerns around the documented host and session interfaces rather than assuming an equivalent API.
