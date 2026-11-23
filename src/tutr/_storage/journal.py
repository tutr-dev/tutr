"""Read and preserve the byte boundaries of the append-only journal."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tutr._course.install import sync_directory
from tutr._storage.events import decode, valid
from tutr.course import Finding


@dataclass
class Journal:
    events: list[dict[str, Any]]
    findings: list[Finding]
    unterminated: bool = False
    line_count: int = 0
    event_lines: list[int] = field(default_factory=list[int])

    @property
    def revision(self) -> int:
        # A damaged complete line retains its place in committed history.
        result = self.line_count
        for event in self.events:
            metadata = event.get("_tutr")
            if isinstance(metadata, dict):
                revision = event["_tutr"].get("revision")
                if type(revision) is int:
                    result = max(result, revision)
        return result


def read_journal(path: Path, *, current: bool) -> Journal:
    result = Journal([], [])
    if not path.exists():
        return result
    payload = path.read_bytes()
    offset = 0
    segments = payload.split(b"\n")
    for index, segment in enumerate(segments):
        terminated = index < len(segments) - 1
        if not segment and not terminated:
            break
        line = segment + (b"\n" if terminated else b"")
        if terminated:
            result.line_count += 1
        try:
            event = decode(segment)
            # Reserve the final LF even when it has not been written yet.
            if len(segment) + 1 > 4096 or not (
                valid(event, current=current) or valid(event, current=not current)
            ):
                raise ValueError("invalid event shape")
        except (ValueError, UnicodeError):
            if not terminated:
                preserve_tail(path, segment, offset)
                result.findings.append(
                    Finding(
                        "interrupted-write",
                        str(path.name),
                        "Preserved an interrupted append.",
                    )
                )
                break
            result.findings.append(
                Finding(
                    "invalid-event",
                    f"events.jsonl:{index + 1}",
                    "Invalid historical line preserved.",
                )
            )
        else:
            result.events.append(event)
            result.unterminated = not terminated
            if not terminated:
                result.line_count += 1
            result.event_lines.append(result.line_count)
        offset += len(line)
    return result


def preserve_tail(path: Path, tail: bytes, length: int) -> None:
    partial = path.with_name("events.partial")
    with partial.open("ab") as output:
        output.write(tail)
        output.flush()
        os.fsync(output.fileno())
    sync_directory(path.parent)
    with path.open("r+b") as output:
        output.truncate(length)
        output.flush()
        os.fsync(output.fileno())
    sync_directory(path.parent)


def append_bytes(path: Path, payload: bytes, *, unterminated: bool) -> None:
    descriptor = os.open(
        path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        if unterminated:
            if os.write(descriptor, b"\n") != 1:
                raise OSError("short final LF write")
            os.fsync(descriptor)
        if os.write(descriptor, payload) != len(payload):
            raise OSError("short event write")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    sync_directory(path.parent)
