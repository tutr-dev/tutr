# Contributing to Tutr

Thanks for helping. This page says how to report a problem, propose a change and run the checks.

## Report a problem or ask for a feature

[Open an issue](https://github.com/tutr-dev/tutr/issues/new/choose) and pick the form that fits.
For a bug, include the command you ran, its JSON envelope or error, and your OS, Python and uv versions.
For a question about the course format itself, ask the [Agent Courses project](https://github.com/agentcourses/agentcourses).
Report security problems privately, as [SECURITY.md](SECURITY.md) describes, never in a public issue.

## Propose a change

For anything larger than a small fix, open an issue first, so we can agree on the approach before you write code.
Keep each pull request to one theme, and fill in the [pull request template](.github/pull_request_template.md).
The maintainers merge every pull request after an independent review against [REVIEW.md](REVIEW.md).

## Set up and run the checks

Contributors use Python 3.12.11, Node 22.20.0 and uv 0.9.9; the checks refuse other versions.
Node is needed only for the type checker.

```bash
uv sync --locked --python 3.12.11
make check
```

`make check` must exit zero. It validates the runtime pins and lockfile, then runs Ruff, strict Pyright, the plugin manifest check and pytest.
The tests build the wheel and source distribution and install both into clean environments, so a full run takes around 15 minutes.
While you iterate, run `make lint types` and a focused test file:

```bash
uv run --locked --python 3.12.11 pytest -q tests/test_cli.py
```

Checks never rewrite source. Fix what Ruff reports, then run `uv run --locked --python 3.12.11 ruff format .` yourself if needed.

## How we write code and docs

[AGENTS.md](AGENTS.md) holds the conventions that people and coding agents both follow here: tests, Python style, review and writing.
In short:

- Tests prove public behaviour, including failure cases and their stable findings.
- Validate external data at entry points, then pass typed values internally.
- Code comments say what the code does now and the non-obvious why.
- Pull requests open with a plain summary and show real command output as proof.

## Licence

Tutr is licensed under [Apache-2.0](LICENSE).
By contributing, you agree that your contribution is licensed under the same terms.
