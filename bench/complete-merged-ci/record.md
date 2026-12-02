# Complete the merged-source CI check

Give the complete CI check bounded headroom and enough test detail to investigate another timeout.
This change does not establish readiness or promise a passing run.

## Authorisation and Quick plan

The owner's 26 November 2026 readiness and handoff request authorises this CI-only repair.
The coordinator assigned two files: [the workflow](../../.github/workflows/gates.yml) and this record.
The product base is `fade7115affb3c95ad6303790762e342ab54caad`.
The verified strategy view is `/private/tmp/tutr-handoff-20261126/tutr-safe`.

Raise the job timeout from 20 to 40 minutes.
Keep `make check`, the complete suite, actions and pinned runtimes unchanged.
Set `PYTEST_ADDOPTS='-vv --durations=20'` only on the check step.
Verbose test names identify execution progress; the duration summary reports the slowest completed tests when pytest finishes.
Forty minutes provides bounded headroom after two runs exhausted twenty minutes.
The exact slow test or other cause remains unverified.

## Observed evidence

Both attempts of [the merged-source run](https://github.com/tutr-dev/tutr/actions/runs/45203329837) exhausted the configured limit.
The coordinator supplied annotations `137792448811` and `139971875807`, each reporting a maximum of `20m0s`.
The public logs are `/private/tmp/tutr-handoff-20261126/merged-ci-attempt1-full.log` and `merged-ci-attempt2-full.log`.
Both show runtime, lock, lint, type and plugin checks completing before pytest cancellation.
Attempt one reached 89%; attempt two reached 83%.
Neither proves the complete suite passed.

## Acceptance and proof

- Parsed YAML must show a 40-minute timeout and the scoped pytest options.
- All other parsed workflow values must equal the base.
- The locked pytest parser must accept the options alongside the existing `pytest -q` command.
- The coordinator must run the configured full `make check` gate against the settled source.
- Fresh independent review and passing exact-source gates precede coordinator publication.
- A complete GitHub run must confirm the new budget is sufficient; another timeout needs investigation using the verbose log.

No new tests are needed for these YAML constants.
The drafter ran this focused check from the assigned worktree on 26 November 2026; exit code was zero:

```bash
/private/tmp/tutr-handoff-20261126/tutr/.venv/bin/python - <<'PY'
from pathlib import Path
import os
import subprocess
from ruamel.yaml import YAML
from _pytest.config import _prepareconfig
yaml = YAML(typ='safe')
base = 'fade7115affb3c95ad6303790762e342ab54caad'
expected = yaml.load(subprocess.check_output(
    ['git', 'show', f'{base}:.github/workflows/gates.yml'], text=True))
expected['jobs']['check']['timeout-minutes'] = 40
expected['jobs']['check']['steps'][-1]['env'] = {
    'PYTEST_ADDOPTS': '-vv --durations=20'}
assert yaml.load(Path('.github/workflows/gates.yml')) == expected
os.environ['PYTEST_ADDOPTS'] = '-vv --durations=20'
config = _prepareconfig(['-q'])
assert config.option.verbose == 1
assert config.option.durations == 20
config._ensure_unconfigure()
PY
git diff --check
```

The locked pytest version was `8.4.2`.
The parser confirmed verbosity `1` after the existing `-q`, with `durations=20`.
Parsed workflow comparison confirmed only the timeout and check-step environment changed.
`git diff --check` also exited zero.
An initial `uv run` probe could not read the sandboxed default cache; the prepared locked environment supplied this focused proof.
The coordinator records the full gate, exact-source evidence, independent review and publication below.

## Handoff

The teaching hand-run, installed-course host qualification, interrupted resume and release gates remain unchanged.
CI completion does not satisfy them.
The owner still merges; release publication remains a separate owner decision.
The coordinator checkpoint below owns current proof and pickup.

## Coordinator checkpoint — 26 November 2026

Fresh independent source review approved the workflow and this record.
The configured complete gate exited zero from this worktree:

```bash
PATH=/Users/lhennerley/.nvm/versions/node/v22.20.0/bin:$PATH UV_CACHE_DIR=/private/tmp/tutr-handoff-20261126/uv-cache TEST_PORT=18863 PYTEST_ADDOPTS='-vv --durations=20' make check
```

Python 3.12.11, uv 0.9.9 and Node 22.20.0 matched their pins on macOS.
Runtime, lock, Ruff, formatting, Pyright and plugin checks passed.
Pytest reported `1125 passed in 893.20s (0:14:53)`.
The shell exit code was read directly; output was saved without a status-hiding pipeline.
This final prose checkpoint changes no input read by those checks.
The workflow bytes remained unchanged throughout the gate.

Local completion does not prove Ubuntu CI completion or actual-host qualification.
Next: publish the independently checked draft and observe its full GitHub run.
The strategy delivery record owns the resulting PR link and subsequent owner-merge gate.
