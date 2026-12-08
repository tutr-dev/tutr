---
title: Host qualification
description: Which agent hosts Tutr is qualified on, and the recorded evidence a host needs before it is listed.
---

A host is the agent that teaches with Tutr: Claude Code, Codex, ChatGPT, or an application built on the SDK.
Tutr's tests prove the library. They do not prove that a host relays learner replies, respects the explain-back edit lock, or resumes after a restart.
A host is qualified only when a recorded run shows it doing those things.

## Status

| Host | Route | Status |
| --- | --- | --- |
| Claude Code | Tutr plugin and CLI | Not yet qualified |
| Codex | Tutr plugin and CLI | Not yet qualified |
| ChatGPT | MCP server | Not yet qualified |
| An application on the SDK | `tutr.session` with its own `tutr.host` services | Qualified by its own builder |

## What a qualification run shows

Each run uses a published `tutr-dev` release and the [reusable-prompt example](../examples/reusable-prompt/COURSE.md), and records the whole conversation.

| Behaviour | The run shows |
| --- | --- |
| Install | The course installs from its Git tag, and the host asks before starting. |
| Learner gates | The host waits for a real learner reply, and Tutr refuses with `confirmation_required` when the host skips it. |
| Refusals | The host follows a refusal's advice instead of retrying around it. |
| Checks | An observed check is reported from the learner's saved work; a command check runs only after the learner's permission. |
| Explain-back | Project editing stays off from entering explain-back until leaving it. |
| Restart | After the host restarts, `tutr resume` returns the learner to the same step. |
| Retry | Repeating an action with the same key carries a `replayed` warning and changes nothing. |
| Audiences | Tutor-only content, such as hints and rubrics, never reaches the learner as written. |

## Listing a host

A qualified host is added to the table above in a pull request.
The pull request links the recorded run, and names the Tutr release, the host version and the date.
A new Tutr major version, or a change to a host's tool permissions, needs a new run.
A host that fails a row stays unqualified, and the failure is recorded as a known limit in [the changelog](../CHANGELOG.md).
