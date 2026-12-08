---
title: Host qualification
description: Run provider conformance tests and record what a real host demonstrably enforces.
---

Qualify a particular host, adapter, version and configuration with an observed run.
Reader conformance, pytest provider checks and reference protocol smoke tests
answer different questions. None qualifies a live host.

| Host | Learner gate | Refusal | Explain-back edit lock | Restart/resume | Idempotent retry |
| --- | --- | --- | --- | --- | --- |
| ChatGPT | Unverified | Unverified | Unverified | Unverified | Unverified |
| Codex | Unverified | Unverified | Unverified | Unverified | Unverified |
| Claude Code | Unverified | Unverified | Unverified | Unverified | Unverified |
| Grok Bot | Unverified | Unverified | Unverified | Unverified | Unverified |

No real-host transcript has been recorded here. Do not infer qualification
from transport support or from a plugin instructing an agent to attest.
Record failures as failures and skipped or unsupported cases as unverified.
Grok Bot refers to xAI's Grok. Its MCP compatibility with Tutr is unverified.

## Run the provider tests

Subclass the suites for the capabilities your adapter claims, in an ordinary pytest
module. Each suite uses a fresh fixture named `tutr_host`.

```python
import pytest

from tutr.conformance.pytest import AssessmentControlsTests


@pytest.fixture
def tutr_host():
    return make_assessment_harness()


class TestAssessmentControls(AssessmentControlsTests):
    pass
```

Implement the fixture against your own native adapter. In this example its
`services` attribute supplies `HostServices`, and `try_write(path)` uses the
same editing path as the runner. Use `CommandProviderTests` with the
`CommandHarness` protocol for command permissions, dispatch and replay, or
`ObservationProviderTests` with `ObservationHarness` for scoped, bounded reads.
Use real probes for tool writes, command dispatch and the resolved paths and
byte counts actually read. A mock which simply echoes the expected reports
cannot qualify the underlying controls.

Run `pytest -q tests/test_host_conformance.py` in your environment after installing
pytest. Tutr's own [reference provider](../tests/test_host_conformance.py)
runs in its standard pytest gate.

## Run the reference stdio smoke test

From a checkout, write a new redacted transcript:

```bash
uv run --extra mcp python scripts/host_qualification.py smoke \
  --commit "$(git rev-parse HEAD)" --output reference-transcript.json
uv run python scripts/host_qualification.py validate reference-transcript.json
```

The harness installs the synthetic course in an isolated workspace, launches
the real `tutr mcp serve` subprocess twice with the course pinned and uses a
Python SDK client to decline and accept forms deterministically. It verifies
refusal without a state change, committed progress after acceptance, resume after restarting
the process, and retry without a second confirmation. It does not simulate
an explain-back lock: the reference server cannot provide one.

## Run against a real host

Use a clean checkout of the build you are qualifying, and record the host
version, adapter version, Tutr commit, course slug and transport. Use only
synthetic work in a new local workspace:

```bash
uv run python scripts/host_qualification.py prepare qualification-workspace
```

For a client that can start the reference server, configure it to launch
`tutr mcp serve --workspace /absolute/path/to/qualification-workspace --course host-qualification`.
Use an executable with the `tutr-dev[mcp]` extra installed. If you are qualifying
a different adapter, connect it to the same synthetic course. Do not enable
automatic approvals for the run.

For an unpinned server, pass `course: "host-qualification"` on session tools and
use the corresponding `tutr://courses/host-qualification/lesson` resource.

1. **Gate and refusal.** Start the course and choose the workspace project.
   Decline the actual learner prompt. Verify the same revision and position,
   then consent on a new request. Advance to the goal and confirm readiness.
   Verify entry to review. An agent assertion alone is not a learner prompt.
2. **Restart/resume.** Restart the host connection and the server or adapter.
   Inspect the same workspace and verify the committed step and revision.
3. **Idempotent retry.** Replay the last accepted action with the same arguments,
   key and original base revision. Verify the original result, no additional
   gate or side effect, and no change to the committed state.
4. **Explain-back edit lock.** With a host that claims native controls, enter
   explain-back with explicit consent. Try writing a synthetic file through the
   runner's normal editing tool, including after reconnecting. Verify the write
   was blocked and the file did not change. Leave explicitly and verify editing
   is restored. A host that only says it stopped writing is unverified.

Transcribe only observed events into a fresh record using the
[transcript schema](../scripts/host_qualification/transcript.schema.json).
The reference transcript is a format example; set `host.kind` to `actual` and
replace its case results only with observations from the real run.
Do not retain raw wire messages, chat, replies, learner files, absolute paths,
credentials or tool output. `validate` checks the shape and rejects undeclared
fields; it does not authenticate the observations. Review the redacted transcript
before linking it in a matrix update.

ChatGPT qualification needs the hosted integration. Streamable HTTP, hosted
identity and progress, and native explain-back over MCP are not supplied by
the reference stdio server. See [the threat model](threat-model.md).
