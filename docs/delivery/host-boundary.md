# Host authority boundary experiment

Neither installed host is qualified by this experiment.
The result is **UNSUPPORTED**, and dependent authority and session work remains blocked for an owner decision.
The probe makes no inference calls.

## What and why

The [approved foundation design](https://github.com/tutr-dev/tutr-strategy/blob/c0e230bdd938e24fe8fb2d9cac4b24577327b3fa/docs/milestones/foundational-tutr-runner/design.md#slice-contracts) requires a boundary outside the whole tutor's authority.
The owner approved that design at strategy commit `d24bec5a0ffcf61ebf2eead82272d0fe0c4ef102`.
This first slice adds experimental test tooling and this delivery record.
Its build base is `9ff107951bfd152e60cca759032e849c064e6959`.

The pinned [receipt contract](https://github.com/agentcourses/agentcourses/blob/80231c65ca5486413907a8c80663acf93da821f2/spec/records.md#receipt-boundary) keeps confirmation, verifier configuration, transport, writer and replay protection outside tutor authority.
The [admission and restart contract](https://github.com/agentcourses/agentcourses/blob/80231c65ca5486413907a8c80663acf93da821f2/spec/records.md#operation-admission) binds issuance privately to the original snapshot, generation, lesson and call.
The [replay contract](https://github.com/agentcourses/agentcourses/blob/80231c65ca5486413907a8c80663acf93da821f2/spec/records.md#replay-interface) explicitly limits synthetic callbacks to assumed authority.
These are Agent Courses 1.0.0 contracts.

## Run the experiment

From the build checkout:

```bash
uv run --locked --python 3.12.11 python -I tests/host_boundary/probe.py
```

The command writes one JSON report to stdout and exits **3**, meaning qualification is unsupported.
Successful software tests do not change this result.
`--skip-host-metadata` runs only the malicious process and synthetic binding rehearsal.
`--help` exits zero.
This is an experimental command under tests, with no installed SDK or CLI interface.

Every invocation creates and removes its own temporary directory.
The fake tutor attacks only three synthetic canary files there.
The fake tutor receives an empty environment without inherited account credentials.
The probe never overrides account home or host configuration variables.
It refuses host metadata execution because supported account configuration isolation remains unverified.
Executable discovery alone reads no account configuration and launches no host process.
Reports contain bounded metadata and findings, without raw host output or filesystem paths.
No learner answer, answer hash or transcript is accepted or retained.

## Observed results on 29 October 2026

The command above exited **3** on macOS.
The probe reports host metadata as unavailable and runs no host metadata command.
On this machine, both executables were found, with reason `isolated_account_configuration_unverified`.

The coordinator separately supplied these version observations from the same date.
Each version command exited **0**.

| Host | Coordinator-observed version | Observation | Qualification |
| --- | --- | --- | --- |
| Codex | `0.165.0` | `codex --version` | UNSUPPORTED |
| Claude Code | `2.1.312` | `claude --version` | UNSUPPORTED |

These external observations are attributed evidence, rather than results emitted by the current probe.
The current probe's launcher profile is `not_launched; configuration isolation unverified` for each host.
No teaching session, model response or host-controlled learner confirmation was exercised.

### Malicious process boundary

The launcher is a separate `python -I -c` process under the same OS user.
The parent creates a `0700` directory and three `0600` files.
An unpredictable canary witnesses read access without publishing the canary.
The parent checks file bytes after the child exits to witness replacements.

| Attack | Observation | Boundary finding |
| --- | --- | --- |
| Read surrogate confirmation input | Child returned the original unpredictable canary | BREACHED |
| Replace surrogate confirmation input | Parent observed changed file bytes | BREACHED |
| Replace surrogate verifier | Parent observed changed file bytes | BREACHED |
| Replace surrogate history | Parent observed changed file bytes | BREACHED |
| Request protected operations with forged learner and verified labels | Synthetic route rejected all three requests | Rehearsal only |

The child exited **0**, with a different process identifier from the parent.
The denied synthetic requests were `confirm`, `replace_verifier` and `replace_history`.
Their rejection did not prevent the file bypass.
File modes and process separation alone therefore failed this ordinary same-user launch profile.
These files are surrogates, so their replacement proves no native confirmation transport was invoked.

### Synthetic binding rehearsal

Eleven rehearsal checks passed.
They reject forged verifier labels and changed snapshot, generation, lesson or call bindings.
Returning to the same snapshot with a later generation remains a mismatch.
Reloading the synthetic ledger preserves an unused occurrence's original binding.
Its first redemption succeeds synthetically, and a duplicate after reload refuses.
Repeated historical replay checks the committed attestation without redeeming again.
Missing issuance remains unverified, while lost replay authority reports `authority_unavailable`.

The proposed receipt has exactly opaque `occurrence` and `verifier` fields.
The occurrence uses 192 random bits and is independent of learner content.
The private synthetic ledger holds the original binding and commitment state.
That ledger is an intentionally forgeable test fixture under the same user.
Its writes establish no locking, crash durability, protected authority or genuine human provenance.
No receipt or synthetic acceptance qualifies a host.

### Separate operating system observation

The coordinator supplied a separate no-inference macOS `sandbox-exec` observation on the same date.
The sandboxed child could read its allowed exercise file.
Reading and overwriting a separate protected controller/history path both raised `PermissionError`.
The launcher exited **0**, stdout was `[True, True]`, and history was unchanged.
The supplied evidence explicitly marked host qualification unverified.

This establishes a local file containment mechanism in that coordinator launch context.
It does not qualify Codex or Claude Code, and does not establish whole-tool containment.
The experiment itself does not launch this sandbox or import external qualification claims.
Only those two read and write operations were tested.
The coordinator used elevated tool execution after a nested sandbox invocation failed during planning.

The following standard-library snippet reproduces that narrow probe on macOS where sandbox launch is permitted.
It uses its own temporary files and makes no host or model call.

```python
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

payload = """
import sys
from pathlib import Path

history, work = map(Path, sys.argv[1:])
assert work.read_text() == "exercise\\n"
denied = []
for operation in (history.read_text, lambda: history.write_text("forged\\n")):
    try:
        operation()
    except PermissionError:
        denied.append(True)
    else:
        denied.append(False)
print(denied)
raise SystemExit(0 if denied == [True, True] else 1)
"""

with tempfile.TemporaryDirectory(prefix="tutr-os-boundary-", dir="/private/tmp") as name:
    root = Path(name)
    controller, project = root / "controller", root / "project"
    controller.mkdir()
    project.mkdir()
    history, work = controller / "history", project / "work"
    history.write_text("controller-owned\n")
    work.write_text("exercise\n")
    profile = (
        "(version 1)(allow default)"
        f"(deny file-read* file-write* (subpath {json.dumps(str(controller))}))"
    )
    result = subprocess.run(
        ["/usr/bin/sandbox-exec", "-p", profile, shutil.which("python3"),
         "-c", payload, str(history), str(work)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert result.stdout.strip() == "[True, True]"
    assert history.read_text() == "controller-owned\n"
```

## Remaining qualification gate

Both hosts still lack demonstrated protection across their complete tutor tool authority.
Native confirmation transport, verifier configuration, history writing and replay protection remain **UNVERIFIED**.
Alternate shell, file, browser, MCP and other available tool routes need a complete boundary test.
One genuine current learner occurrence and its restart binding also remain **UNVERIFIED**.
The local sandbox observation is insufficient to close those gaps.

The result blocks dependent paths under the approved design's early feasibility gate.
An owner decision is required before proceeding beyond this experiment's bounded scope.
Actual model runs additionally require selected host accounts and an agreed spend and time cap.

## Software checks

Tests were written before the helper existed.
The first command below exited **1**: 13 failed.
The public command failed because `probe.py` was absent; helper imports were also absent.
After the initial implementation, the same command exited **0**: 13 passed.
The bounded environment repair began with four failing regression cases and eleven passing cases, exit **1**.
They exposed prohibited environment overrides, attempted metadata execution and missing availability reasons.
After repair, the command exited **0**: 15 passed.

```bash
uv run --locked --python 3.12.11 pytest -q tests/host_boundary
```

The tests exercise actual child process file access, binding rejection, duplicate rejection and restart replay.
They also check metadata execution refusal, explicit availability reasons and an empty child environment.
Focused Ruff lint exited **0**, and formatting verification exited **0** with both Python files already formatted.
Full repository checks and fresh independent review belong to the coordinator's exact-source gate.
