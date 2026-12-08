"""Validate and retain optional, pinned Tutr companion videos."""

from typing import Any, Never, cast
from urllib.parse import urlsplit

from tutr._course.parse import SCHEME, Tree, json_pointer, relative, schema_violation
from tutr.course import CompanionVideo, CourseError, Finding

KEY = ("metadata", "tutr", "videos")
CODE = "schema-videos"
TIMESTAMP = r"^(?:[0-9]{2}:)?[0-5][0-9]:[0-5][0-9]\Z"
SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["url", "title"],
        "properties": {
            "url": {"type": "string", "format": "uri"},
            "title": {"type": "string", "pattern": r"\S"},
            "start": {"type": "string", "pattern": TIMESTAMP},
            "end": {"type": "string", "pattern": TIMESTAMP},
            "transcript": {"type": "string", "pattern": r"\S"},
        },
    },
}


def https_url(url: str) -> bool:
    if any(char.isspace() for char in url):
        return False
    try:
        parts = urlsplit(url)
        _ = parts.port
        return (
            parts.scheme == "https"
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def seconds(timestamp: str) -> int:
    result = 0
    for part in timestamp.split(":"):
        result = result * 60 + int(part)
    return result


def refuse_video(path: str, index: int, field: str, message: str) -> Never:
    pointer = json_pointer((*KEY, index, field))
    raise CourseError("invalid_course", Finding(CODE, path, message, pointer)) from None


def transcript_text(tree: Tree, target: str, path: str, index: int) -> str:
    if target.startswith("/") or "\\" in target or SCHEME.match(target):
        refuse_video(path, index, "transcript", "Transcript must be a relative path.")
    try:
        return tree.text(relative(path, target), path, CODE)
    except CourseError:
        refuse_video(
            path,
            index,
            "transcript",
            "Transcript must be a local text file in the course.",
        )


def companion_video(
    item: dict[str, str], index: int, path: str, tree: Tree
) -> CompanionVideo:
    url, title = item["url"], item["title"]
    start, end, target = (item.get(key) for key in ("start", "end", "transcript"))
    if not https_url(url):
        refuse_video(
            path, index, "url", "Video needs an HTTPS URL without credentials."
        )
    if end is not None and seconds(end) <= (seconds(start) if start else 0):
        refuse_video(path, index, "end", "Video end must be later than its start.")
    text = transcript_text(tree, target, path, index) if target is not None else None
    return CompanionVideo(
        url=url,
        title=title,
        start=start,
        end=end,
        transcript=target,
        transcript_text=text,
    )


def videos_for(
    metadata: dict[str, Any], path: str, tree: Tree
) -> tuple[CompanionVideo, ...] | None:
    raw: object = metadata
    for key in KEY:
        if not isinstance(raw, dict) or key not in raw:
            return None
        raw = cast(dict[str, object], raw)[key]
    finding = schema_violation(
        raw, SCHEMA, path, CODE, prefix=KEY, redact="Video metadata"
    )
    if finding is not None:
        raise CourseError("invalid_course", finding) from None
    return tuple(
        companion_video(item, index, path, tree)
        for index, item in enumerate(cast(list[dict[str, str]], raw))
    )
