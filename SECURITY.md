# Security policy

## Supported versions

Security fixes go into the latest release of `tutr-dev` and the Tutr plugin.

## Report a vulnerability

Please report it privately through [GitHub's private vulnerability reporting](https://github.com/tutr-dev/tutr/security/advisories/new).
Do not open a public issue, pull request or discussion about it.

Include what you found, how to reproduce it and the impact you expect.
We aim to acknowledge a report within three working days, and to agree a disclosure date with you once we understand it.

## What is in scope

- The `tutr-dev` package: course reading, installation, Git sources, project preparation, sessions and the CLI.
- The Tutr plugin and its launcher in `plugins/tutr`.
- The release workflow that publishes to PyPI.

Tutr's `host-attested` profile trusts the host agent to report checks and learner replies honestly.
A host that reports falsely is outside Tutr's guarantees, as the [session guide](docs/sessions.md) and the [threat model](docs/threat-model.md) explain.
Escaping that trust, such as a course that writes outside its project or runs authored code during installation, is in scope.
