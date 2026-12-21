# Releasing Tutr

A release publishes the `tutr-dev` wheel and source distribution to PyPI, tags `v<version>`, and creates a GitHub release with both files attached.
[The release workflow](.github/workflows/release.yml) does all of it from a tag push, through PyPI trusted publishing.
No one uploads by hand, and no PyPI token exists.

## One-time setup

A repository administrator does these once, before the first release.

1. **PyPI trusted publisher.** On PyPI, add a pending publisher for project `tutr-dev`: owner `tutr-dev`, repository `tutr`, workflow `release.yml`, environment `pypi`.
2. **TestPyPI trusted publisher.** On TestPyPI, add the same pending publisher with environment `testpypi`.
3. **GitHub environments.** Create `pypi` and `testpypi` under Settings → Environments. Give both a required reviewer. Limit `pypi` to tags matching `v*`. Let `testpypi` deploy from the `main` branch, because the rehearsal runs there; otherwise GitHub rejects it at the approval gate.
4. **Tag protection.** Add a ruleset for tags matching `v*`: only maintainers create them, and nobody updates or deletes them.

## Cut a release

1. **Prepare the version in one pull request.** Set the version in all of these:
   - `pyproject.toml` and `src/tutr/__init__.py`;
   - both plugin manifests and both marketplaces, which `make plugin` checks;
   - the launcher default in `plugins/tutr/skills/learn/scripts/tutr`;
   - the `gh:tutr-dev/tutr@v<version>` command in `plugins/tutr/skills/learn/SKILL.md`;
   - the `## <version> - YYYY-MM-DD` heading in `CHANGELOG.md`.
   - the expected version in the tests, which name it literally so a wrong bump fails them.

   `make check` fails while the version, plugin, launcher or skill disagree, or while a page names another release. The release workflow checks the changelog heading.
2. **Merge it** after review. `make check` must pass on `main`.
3. **Rehearse on TestPyPI.** Run the release workflow by hand on `main`, with `target: testpypi`. It builds, installs both files on macOS and Linux at Python 3.12, 3.13 and 3.14, publishes to TestPyPI, then downloads the wheel back from there, checks it matches the built one, and installs and runs it.
   TestPyPI never accepts the same version twice, so rehearse each version once.
4. **Tag the merge commit and push the tag:**

   ```bash
   git tag -s v<version> -m "Tutr <version>"
   git push origin v<version>
   ```

5. **Approve the `pypi` deployment** when the workflow asks. It refuses a tag that differs from the package version, or a changelog entry still marked unreleased.
6. **Watch it finish.** After publishing, it installs `tutr-dev==<version>` back from PyPI on macOS and Linux and runs the plugin skill's first command against the new tag. Only once both install-backs pass does it create the GitHub release. A version with `a`, `b`, `rc` or `dev` is marked as a prerelease.

## When something goes wrong

- **Before the PyPI upload:** fix it on `main`, delete the unpublished tag, and tag again.
- **After the PyPI upload:** PyPI never accepts a version twice. Yank the broken release on PyPI, and release the next version, such as `1.0.0rc2` after `1.0.0rc1`.
- **The install-back job fails:** PyPI can take minutes to serve a new file, so the job retries for six minutes. If it still fails, the published release is broken: yank it and release the next version.
