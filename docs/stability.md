---
title: Stability and versioning
description: What each Tutr release promises to keep working, how changes are announced, and which platforms are supported.
---

Tutr follows [Semantic Versioning](https://semver.org/) from 1.0.0.
Within one major version, code and courses that work with one release keep working with every later release.
This page says exactly what that covers, and what it does not.

## Four separate versions

Each of these changes on its own schedule.

| Version | Example | Who sets it | What it versions |
| --- | --- | --- | --- |
| Course format | `spec: "0.1"` | [Agent Courses](https://agentcourses.org) | The folder format a course is written in. |
| Course version | `version: 1.2.0` | The course author | One course's content. |
| Tutr release | `tutr-dev 1.0.0` | Tutr's maintainers | The SDK, the CLI and the storage format below. |
| Envelope and storage versions | `"tutr": "0.1"`, `schemas/storage/0.1/` | Tutr's maintainers | The CLI's JSON envelope and Tutr's records on disk. |

A Tutr release names the course formats it reads.
Supporting a new course format is a minor release.
Dropping one is a major release.

## What a release keeps compatible

**SDK.** The public API is every name in `__all__` in `tutr.course`, `tutr.session` and `tutr.upgrade`, and every name in `tutr.host` that does not begin with an underscore.
Modules and names that begin with an underscore are private, and can change in any release.
Within a major version, public names keep their meaning and signatures.
A minor release can add names, optional parameters, optional host services and new enum members.

**CLI.** Commands, options, exit codes and envelope fields keep their meaning within a major version.
A minor release can add commands, options, envelope fields, warning codes and refusal codes.
Read the envelope by field name, and ignore fields and warning codes you do not recognise.
The envelope's `tutr` field changes only with an incompatible envelope change, and only in a major release.
The published [CLI schema](https://tutr.dev/schemas/cli/0.1/cli.schema.json) describes the current envelope.

**Storage.** Tutr reads every workspace an earlier release of the same major version wrote, including `.agents/courses.lock`, retained snapshots and session records.
A newer release may upgrade records in place, but never so that the release that wrote them can no longer read them within the same major version.
The portable progress files Tutr writes beside a project keep their fields and meaning within a major version.
The [storage schemas](https://tutr.dev/schemas/storage/0.1/record.schema.json) describe the records.

**Findings and codes.** Finding codes, refusal codes and warning codes are stable identifiers.
Their messages are for people and can change in any release.

## How changes are announced

A deprecated name, option or field keeps working for at least one minor release and six months, whichever is longer.
Deprecated SDK names raise `DeprecationWarning`; deprecated CLI behaviour adds an envelope warning.
Removal happens only in the next major release.
[The changelog](../CHANGELOG.md) records every addition, deprecation and removal.
A security fix can break compatibility in a minor or patch release when there is no safe alternative; the changelog says so.

## Release candidates

`1.0.0rc1` and later candidates are previews of 1.0.0.
Between candidates, only changes needed to fix a problem found in a candidate land, and each is in the changelog.
The guarantees on this page start at 1.0.0.

## Supported platforms

| Platform | Support |
| --- | --- |
| macOS and Linux, on a local filesystem | Supported and tested on every pull request. |
| Windows | Not supported. Tutr's installation lock uses POSIX file locking. |
| Network filesystems, such as NFS or SMB | Not supported. Atomic replace and locking are not reliable there. |

Tutr is tested on CPython 3.12, 3.13 and 3.14.
Each CPython version stays supported until its upstream end of life.
Dropping a Python version is a minor release, announced in the changelog first.

Tutr's runtime dependencies declare minimum versions only, so an application can resolve them beside its own.
Raising a minimum is a minor release.
`uv.lock` pins the versions Tutr's own checks use; a separate check runs the tests at the declared minimums.
