"""Capture a no-follow tree and implement the Tutr portable identity framing."""

import hashlib
import os
import stat
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Never

from tutr.course import CourseError, Finding

# HFS+ ignores these characters when comparing names, including private folders.
_HFS_IGNORED = dict.fromkeys(
    (*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF)
)


@dataclass(frozen=True)
class Entry:
    kind: Literal["f", "l", "d"]
    payload: bytes
    inode: tuple[int, int] | None = None
    executable: bool = False


def refuse(code: str, path: str, message: str) -> Never:
    raise CourseError("invalid_course", Finding(code, path, message)) from None


def folded(name: str) -> str:
    """Compare safety-sensitive names across case and HFS+ ignored characters.

    This conservative comparison applies on every file system. Identity framing
    keeps its separate portable case-collision rule and original path bytes.
    """
    return unicodedata.normalize("NFC", name.translate(_HFS_IGNORED).casefold())


def excluded(path: str) -> bool:
    # Private folders stay excluded even when the file system ignores characters.
    parts = [folded(part) for part in path.split("/")]
    return any(p in {".git", ".ds_store"} for p in parts) or parts[0] in {
        ".agents",
        "_site",
    }


def private_name(name: str) -> bool:
    """Whether a path part can alias Git metadata or Tutr's state."""
    return folded(name) in {".git", ".agents"}


def valid_path(path: str) -> None:
    try:
        encoded = path.encode("utf-8")
    except UnicodeError:
        refuse("invalid-path", "<source>", "Names must be valid UTF-8.")
        return
    if len(encoded) > 1024 or any(
        part in {"", ".", ".."}
        or len(part.encode("utf-8")) > 255
        or unicodedata.normalize("NFC", part) != part
        or any(ord(c) < 32 or ord(c) == 127 or c == "\\" for c in part)
        for part in path.split("/")
    ):
        refuse("invalid-path", "<source>", "An included path is not portable.")


def fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def snapshot(root: Path) -> dict[str, Entry]:
    """Capture all included bytes via directory descriptors without following links.

    Inode and directory changes during capture refuse the read. All parsing and
    link resolution subsequently use this captured view, never live paths.
    """
    entries: dict[str, Entry] = {}
    observed: dict[str, tuple[int, ...]] = {}
    listings: dict[str, list[str]] = {}

    def verify(fd: int, prefix: str) -> None:
        if fingerprint(os.fstat(fd)) != observed[prefix]:
            refuse("source-changed", prefix or ".", "Source changed while reading.")
        if sorted(os.listdir(fd)) != listings[prefix]:
            refuse("source-changed", prefix or ".", "Source changed while reading.")
        for name in listings[prefix]:
            path = prefix + name
            if excluded(path):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if fingerprint(info) != observed[path]:
                refuse("source-changed", path, "Source changed while reading.")
            if stat.S_ISDIR(info.st_mode):
                child = os.open(
                    name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
                try:
                    verify(child, path + "/")
                finally:
                    os.close(child)

    def walk(fd: int, prefix: str) -> None:
        before = os.fstat(fd)
        names = sorted(os.listdir(fd))
        observed[prefix] = fingerprint(before)
        listings[prefix] = names
        included = [name for name in names if not excluded(prefix + name)]
        if not included and prefix:
            entries[prefix[:-1]] = Entry("d", b"")
        for name in included:
            path = prefix + name
            valid_path(path)
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            observed[path] = fingerprint(info)
            if stat.S_ISLNK(info.st_mode):
                payload = os.fsencode(os.readlink(name, dir_fd=fd))
                entries[path] = Entry("l", payload)
            elif stat.S_ISDIR(info.st_mode):
                child = os.open(
                    name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
                try:
                    if fingerprint(os.fstat(child)) != fingerprint(info):
                        refuse("source-changed", path, "Source changed while reading.")
                    walk(child, path + "/")
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                child = os.open(
                    name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                )
                try:
                    if fingerprint(os.fstat(child)) != fingerprint(info):
                        refuse("source-changed", path, "Source changed while reading.")
                    with os.fdopen(child, "rb", closefd=False) as file:
                        payload = file.read()
                    if fingerprint(os.fstat(child)) != fingerprint(info):
                        refuse("source-changed", path, "Source changed while reading.")
                    entries[path] = Entry(
                        "f",
                        payload,
                        (info.st_dev, info.st_ino),
                        executable=bool(info.st_mode & 0o111),
                    )
                finally:
                    os.close(child)
            else:
                refuse(
                    "special-file",
                    path,
                    "Only files, directories and links are supported.",
                )
            if fingerprint(
                os.stat(name, dir_fd=fd, follow_symlinks=False)
            ) != fingerprint(info):
                refuse("source-changed", path, "Source changed while reading.")
        if (
            fingerprint(os.fstat(fd)) != fingerprint(before)
            or sorted(os.listdir(fd)) != names
        ):
            refuse("source-changed", prefix or ".", "Source changed while reading.")

    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                entry = os.stat("COURSE.md", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                refuse("not-a-course", "COURSE.md", "A regular COURSE.md is required.")
            if not stat.S_ISREG(entry.st_mode):
                refuse("not-a-course", "COURSE.md", "A regular COURSE.md is required.")
            walk(fd, "")
            verify(fd, "")
        finally:
            os.close(fd)
    except (FileNotFoundError, NotADirectoryError):
        refuse("not-a-course", "COURSE.md", "A local course directory is required.")
    except OSError:
        refuse("unreadable", "<source>", "An included entry could not be read safely.")
    return entries


def validate_link(payload: bytes, path: str) -> None:
    """Validate literal link data before any decoder or filesystem consumer."""
    try:
        payload.decode("utf-8")
    except UnicodeError:
        refuse("invalid-link", path, "Link target must be UTF-8.")
    if not payload or len(payload) > 4096 or b"\0" in payload:
        refuse("invalid-link", path, "Link target is not portable.")


def identity(entries: Mapping[str, Entry]) -> str:
    """Hash captured entries using Tutr identity-1, never resolved links."""
    if "COURSE.md" not in entries or entries["COURSE.md"].kind != "f":
        refuse("not-a-course", "COURSE.md", "A regular COURSE.md is required.")
    paths: dict[str, str] = {}
    for path in entries:
        valid_path(path)
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            folded = unicodedata.normalize("NFC", prefix.casefold())
            if folded in paths and paths[folded] != prefix:
                refuse(
                    "case-collision", path, "Included paths collide after case folding."
                )
            paths[folded] = prefix
    digest = hashlib.sha256(b"tutr-identity-1\n")
    for path in sorted(entries, key=lambda p: p.encode("utf-8")):
        entry = entries[path]
        payload = entry.payload
        if entry.kind == "l":
            validate_link(payload, path)
        elif entry.kind == "f" and b"\0" not in payload:
            try:
                payload.decode("utf-8")
            except UnicodeError:
                pass
            else:
                payload = payload.replace(b"\r\n", b"\n")
        encoded = path.encode("utf-8")
        digest.update(entry.kind.encode("ascii"))
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return "sha256:" + digest.hexdigest()
