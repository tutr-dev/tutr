---
title: Preview and accept course upgrades
description: Upgrade pinned courses while preserving learner files and truthful progress.
---

An upgrade starts a new course generation from the exact authored bytes shown in a preview.
It keeps the selected project, learner files and earlier progress with its original attribution.
The ordinary SDK supports the host-attested profile.

## Prepare a preview

Use the existing session and its current revision:

```python
from pathlib import Path

from tutr.session import AcceptUpgrade

preview = session.preview_upgrade(
    Path("next/minimal"), expected_revision=session.view().revision,
)
print(preview.base.snapshot, preview.target.snapshot)
print(preview.base.profile, preview.target.profile, preview.next_generation)
print(preview.resets, preview.findings)
```

`UpgradePreview` and its immutable identity values are available from `tutr.upgrade`.
The base binds the course, snapshot, generation, profile, revision and selected project.
The target includes its snapshot, optional version, source, resolved Git commit and profile.
An omitted context inherits the current retained profile.
Version text does not decide whether bytes changed or whether an upgrade is acceptable.
A changed snapshot can keep its version, omit a version or restore an older authored course.

A healthy preview does not retain a target or change the installation pin, events, progress, project files or pending evidence.
Remote sources use the existing temporary Git resolver without executing authored code.
Normal reads may repair projections for earlier committed events before a preview succeeds.

A preview with `can_accept=False` reports bounded findings.
Examples include an already active snapshot, a different course name, an incompatible selected project or an unsupported protected target.
It cannot silently choose or copy a replacement project.

## Ask for explicit learner acceptance

```python
if preview.can_accept:
    upgraded = session.apply(
        AcceptUpgrade(preview.base, preview.target),
        expected_revision=preview.base.revision,
        request_key="upgrade-to-next-snapshot",
    )
```

Supply a learner-input service through `HostServices` when opening the session.
Its `confirm_gate` receives a `GateRequest` with `gate="upgrade"` and the complete preview in `upgrade`.
Show those consequences to the learner and wait for an explicit reply.
Return `GateReport(request.binding, "learner")` only after actual acceptance.
A typed `AcceptUpgrade` action alone grants no learner permission.
A missing service refuses with `unsupported_capability`.
A decline or non-learner report refuses with `invalid_action` and leaves the preview available for a fresh request.

Acceptance uses the captured authored bytes even if the original source changes or disappears.
It checks the complete base again after the gate and under the storage writer lock.
Current position, lesson checks and judgements, calls and objectives restart in one new generation.
The earlier generation remains archived with its original snapshot, profile and evidence attribution.
Consent, declines and selected project identity remain unchanged.
Existing learner files are not copied or overwritten.
Pending evidence from an earlier generation cannot add credit after acceptance, including after returning to the same snapshot.

Preview remains available during explain-back without changing its editing controls.
Fresh acceptance refuses until an explicit `Revise`, `Skip` or `Advance` departure has committed.
Existing assessment controls remain responsible for continuity and confirmed release.

## Retry and recover

An uncommitted preview belongs to the session that prepared it.
Reopening expires that in-memory plan; prepare it again before fresh acceptance.
Unprepared or altered identities refuse with `invalid_admission`.
Stale revisions or changed base bindings refuse with `stale_revision`.
Request keys remain bounded operation identifiers; never include learner content or its hash.

After a committed acceptance, repeat the same action, original base revision and request key to recover its original outcome.
This works after restart without a preview cache, source directory, source fetch or another learner gate.
Reusing the key with another payload refuses with `request_conflict`.
A historical retry leaves the latest pin and portable progress current and makes no assessment-control call.

The event journal remains authoritative if a later pin, record or portable write fails.
Reopen the session to recover committed state, then retry the original action and key.
An interrupted operation must not be interpreted as permission to replace retained material or rewrite history.
