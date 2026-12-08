---
title: Host qualification
description: Which agent hosts Tutr is qualified on, and the recorded evidence a host needs before it is listed.
---

A host is the agent or application that teaches with Tutr.
Tutr's tests prove the library. They do not prove that a host relays learner replies, respects the explain-back edit lock, or resumes after a restart.
A host is qualified only when a recorded run shows it doing those things.

## Status

| Host | Route | Learner gates | Refusals | Explain-back lock | Restart | Retry |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Code | Tutr plugin and CLI | Unverified | Unverified | Unverified | Unverified | Unverified |
| Codex | Tutr plugin and CLI | Unverified | Unverified | Unverified | Unverified | Unverified |
| ChatGPT | Hosted MCP integration | Unverified | Unverified | Unverified | Unverified | Unverified |
| Grok Bot | Unverified | Unverified | Unverified | Unverified | Unverified | Unverified |

No real-host run has been recorded here. Grok Bot refers to xAI's Grok; its MCP compatibility with Tutr is unverified.
Builders of applications using `tutr.session` and their own `tutr.host` services qualify those applications themselves.
Passing provider conformance tests or the [reference smoke test](host-qualification.md#run-the-reference-stdio-smoke-test) does not qualify an actual host.

## What a qualification run shows

Each listing run uses a published `tutr-dev` release and the [reusable-prompt example](../examples/reusable-prompt/COURSE.md).
Record evidence for every row and redact private conversation, learner replies and files before sharing it.
The [qualification harness](host-qualification.md) uses a smaller synthetic course to check a subset of these behaviours. It does not replace the listing run.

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
Skipped or unsupported cases stay unverified.
