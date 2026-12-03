"""Resolve contract Git selectors without a shell, checkout filters or hooks."""

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Never

from jsonschema import Draft202012Validator  # type: ignore[reportMissingTypeStubs]

from tutr._course.identity import Entry, snapshot
from tutr._course.parse import SCHEMAS
from tutr._schemas import SCHEMAS as INTERNAL_SCHEMAS
from tutr.course import CourseError, Finding


@dataclass(frozen=True)
class ResolvedSource:
    entries: dict[str, Entry]
    name: str
    source: str
    commit: str | None
    git_metadata: dict[str, bytes] = field(default_factory=dict[str, bytes])
    git_directories: frozenset[str] = frozenset()


class GitReadError(CourseError):
    def __init__(
        self, message: str = "The pinned Git source could not be read."
    ) -> None:
        super().__init__(
            "source_unavailable", Finding("req-source-fetch", "<source>", message)
        )


def error(code: str, finding: str, message: str, path: str = "<source>") -> Never:
    raise CourseError(code, Finding(finding, path, message)) from None


def git_reference(source: str, *, project: bool = False) -> tuple[str, str, str]:
    schema = (
        SCHEMAS["course"]["$defs"]["projectOption"]
        if project
        else INTERNAL_SCHEMAS["common"]["$defs"]["source"]
    )
    validator: Any = Draft202012Validator(schema)
    if not validator.is_valid(source) or (
        project and not source.startswith("git+https://")
    ):
        error(
            "invalid_source",
            "req-source-reference",
            "Use a credential-free Git reference.",
        )
    repo_revision, _, folder = source.partition("#")
    repository, _, revision = repo_revision.partition("@")
    url = (
        "https://github.com/" + repository[3:] + ".git"
        if repository.startswith("gh:")
        else repository[4:]
    )
    selector = (
        revision
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision)
        else "refs/tags/" + revision
        if revision
        else "HEAD"
    )
    return url, selector, folder


def run_git(args: list[str], cwd: Path) -> bytes:
    env = os.environ.copy()
    # Inherited repository/config selectors must not redirect the temporary repo.
    for key in tuple(env):
        if key.startswith("GIT_"):
            del env[key]
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "/usr/bin/false",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    try:
        return subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "credential.interactive=false",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.https.allow=always",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "http.followRedirects=false",
                "-c",
                "init.templateDir=",
                "-c",
                "fetch.recurseSubmodules=false",
                "-c",
                "maintenance.auto=false",
                "-c",
                "gc.auto=0",
                *args,
            ],
            cwd=cwd,
            env=env,
            input=b"",
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise GitReadError() from None


def pinned_commit(url: str, selector: str, root: Path) -> str:
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", selector):
        return selector
    listing = run_git(
        ["ls-remote", "--exit-code", "--", url, selector, selector + "^{}"],
        root,
    ).decode("ascii")
    refs = [line.split() for line in listing.splitlines()]
    matches = {name: commit for commit, name in refs}
    commit = matches.get(selector + "^{}", matches.get(selector, ""))
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        error("source_unavailable", "req-source-fetch", "Git did not resolve a commit.")
    return commit


def git_entries(root: Path, commit: str, folder: str) -> dict[str, Entry]:
    from tutr._course.identity import excluded, valid_path, validate_link

    listing = run_git(["ls-tree", "-rz", "--full-tree", commit], root)
    entries: dict[str, Entry] = {}
    prefix = folder + "/" if folder else ""
    for item in listing.split(b"\0"):
        if not item:
            continue
        metadata, raw_path = item.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        try:
            path = raw_path.decode("utf-8")
        except UnicodeError:
            error("invalid_source", "invalid-path", "Git paths must be UTF-8.")
        if not path.startswith(prefix):
            continue
        path = path[len(prefix) :]
        if excluded(path):
            continue
        valid_path(path)
        if kind != "blob" or mode not in {"100644", "100755", "120000"}:
            error(
                "invalid_source",
                "special-file",
                "Git submodules and special entries are unsupported.",
            )
        payload = run_git(["cat-file", "blob", object_id], root)
        if mode == "120000":
            validate_link(payload, path)
        entries[path] = Entry(
            "l" if mode == "120000" else "f", payload, executable=mode == "100755"
        )
    return entries


def checkout_metadata(root: Path, url: str, commit: str) -> dict[str, bytes]:
    # This repository was created with an empty template. None of its config,
    # hooks or index comes from the course or the remote working tree.
    for arguments in (
        ["update-ref", "--no-deref", "HEAD", commit],
        ["config", "core.bare", "false"],
        ["config", "remote.origin.url", url],
        ["read-tree", commit],
    ):
        run_git(["--git-dir", str(root), *arguments], root)
    return {
        ".git/" + path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def fetch_git(source: str, *, project: bool = False) -> ResolvedSource:
    url, selector, folder = git_reference(source, project=project)
    with TemporaryDirectory(prefix="tutr-git-") as temporary:
        root = Path(temporary)
        commit = pinned_commit(url, selector, root)
        object_format = "sha256" if len(commit) == 64 else "sha1"
        run_git(["init", "--bare", "--quiet", "--object-format=" + object_format], root)
        run_git(["fetch", "--quiet", "--depth=1", "--no-tags", "--", url, commit], root)
        fetched = run_git(["rev-parse", "FETCH_HEAD^{commit}"], root).decode().strip()
        if fetched != commit:
            error(
                "source_unavailable",
                "req-source-fetch",
                "Git returned a different commit.",
            )
        entries = git_entries(root, commit, "" if project else folder)
        metadata = checkout_metadata(root, url, commit) if project else {}
        directories: frozenset[str] = (
            frozenset(
                ".git/" + path.relative_to(root).as_posix()
                for path in root.rglob("*")
                if path.is_dir()
            )
            if project
            else frozenset[str]()
        )
        name = (
            folder.rsplit("/", 1)[-1]
            if folder
            else url.rsplit("/", 1)[-1].removesuffix(".git")
        )
        return ResolvedSource(entries, name, source, commit, metadata, directories)


def local_directory(source: str | os.PathLike[str]) -> Path:
    raw = os.fspath(source)
    if isinstance(source, str) and raw.startswith("./"):
        schema = SCHEMAS["course"]["$defs"]["projectOption"]["anyOf"][1]
        validator: Any = Draft202012Validator(schema)
        if not validator.is_valid(raw):
            error(
                "invalid_source",
                "req-source-reference",
                "The local selector is malformed.",
            )
    if not raw or ":" in raw:
        error(
            "invalid_source",
            "req-source-reference",
            "A local directory or Git reference is required.",
        )
    path = Path(raw)
    try:
        resolved = path.resolve(strict=True)
        if not path.is_absolute() and not resolved.is_relative_to(Path.cwd().resolve()):
            # Direct Path arguments may name a sibling.
            # Explicit ./ selectors must remain in the invocation directory.
            if raw.startswith("./"):
                error(
                    "invalid_source",
                    "req-source-reference",
                    "A local selector escapes its invocation directory.",
                )
        return resolved
    except (OSError, RuntimeError):
        error(
            "invalid_source",
            "req-source-reference",
            "The local source could not be read.",
        )


def resolve(source: str | os.PathLike[str]) -> ResolvedSource:
    raw = os.fspath(source)
    if raw.startswith(("gh:", "git+")):
        return fetch_git(raw)
    directory = local_directory(source)
    return ResolvedSource(snapshot(directory), directory.name, "local", None)
