"""The one JSON envelope a learner command reports, and its exit code.

The envelope's ``content`` is the trusted tutor view. Human text never repeats
it, because standard error may be shown to the learner.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, TextIO

from tutr._course.install import InstalledPin
from tutr.course import CompanionVideo, CourseError, Finding, open_installed_course
from tutr.session import Progress, SessionView

VERSION = "0.1"
OK = "ok"
INVALID_ARGUMENTS = "invalid_arguments"

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_REFUSED = 3
EXIT_RUNTIME = 4

# These report failed work or damaged storage; every other code is a refusal.
RUNTIME_CODES = frozenset({"recovery_required", "host_error", "source_unavailable"})

# SDK action names, as the `tutr advance` verbs (or `tutr check`) that apply them.
# Start has no verb: `tutr start` applies it with the learner's confirmation.
VERBS = {
    "ChooseProject": "choose-project",
    "Advance": "advance",
    "Skip": "skip",
    "Revise": "revise",
    "PutCall": "put-call",
    "AnswerCall": "answer-call",
    "RequestHint": "hint",
    "AnswerQuiz": "answer-quiz",
    "ExplainBack": "explain-back",
    "RunCheck": "check",
}


@dataclass(frozen=True)
class Notice:
    """One warning: a stable code and a sentence for the agent."""

    code: str
    message: str


FEEDBACK_UNSUPPORTED = Notice(
    "feedback_unsupported",
    "This course asks for feedback, which this version of Tutr does not support: "
    "it asks no consent and sends nothing, so tell the learner none is collected.",
)


@dataclass(frozen=True)
class Envelope:
    code: str
    message: str
    advice: str
    course: str | None = None
    context: str | None = None
    revision: int | None = None
    position: Mapping[str, str] | None = None
    content: Mapping[str, str] = field(default_factory=dict[str, str])
    legal_actions: tuple[str, ...] = ()
    progress: Mapping[str, Any] | None = None
    warnings: tuple[Notice | Finding, ...] = ()
    findings: tuple[Finding, ...] | None = None
    summary: Mapping[str, str] | None = None
    identity: str | None = None
    invalid_input: bool = False
    courses: tuple[InstalledPin, ...] | None = None
    created: tuple[str, ...] = ()
    videos: Mapping[str, list[dict[str, str]]] | None = None

    @property
    def ok(self) -> bool:
        return self.code == OK

    @property
    def exit_code(self) -> int:
        if self.ok:
            return EXIT_OK
        if self.code == INVALID_ARGUMENTS or self.invalid_input:
            return EXIT_INVALID
        return EXIT_RUNTIME if self.code in RUNTIME_CODES else EXIT_REFUSED

    def to_json(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "tutr": VERSION,
            "ok": self.ok,
            "code": self.code,
            "message": self.message,
            "course": self.course,
            "context": self.context,
            "revision": self.revision,
            "position": None if self.position is None else dict(self.position),
            "content": dict(self.content),
            "legal_actions": list(self.legal_actions),
            "progress": None if self.progress is None else dict(self.progress),
            "warnings": [notice_json(item) for item in self.warnings],
            "advice": self.advice,
        }
        if self.created:
            value["created"] = list(self.created)
        if self.findings is not None:
            value["findings"] = [notice_json(item) for item in self.findings]
        if self.summary is not None:
            value["summary"] = dict(self.summary)
        if self.identity is not None:
            value["identity"] = self.identity
        if self.courses is not None:
            value["courses"] = list(self.courses)
        if self.videos is not None:
            value["videos"] = dict(self.videos)
        return value


def notice_json(item: Notice | Finding) -> dict[str, str]:
    value = {"code": item.code, "message": item.message}
    if isinstance(item, Finding):
        value["path"] = item.path
        if item.pointer is not None:
            value["pointer"] = item.pointer
    return value


def notice_text(item: Notice | Finding) -> str:
    if isinstance(item, Finding):
        location = item.path
        if item.pointer is not None:
            location += f" (pointer {item.pointer or 'at document root'})"
        return f"{location}: {item.code}: {item.message}"
    return item.message


def notices(findings: Sequence[Finding]) -> tuple[Notice, ...]:
    return tuple(Notice(item.code, item.message) for item in findings)


def with_feedback_notice(envelope: Envelope, *, workspace: str) -> Envelope:
    """Warn when the envelope's installed course declares feedback.

    Feedback consent and sending are deferred, so Tutr never sends feedback. The
    warning lets the agent tell the learner that none is collected. A course that
    cannot be opened adds no warning; any command that uses it refuses with why.
    """
    if envelope.course is None:
        return envelope
    try:
        installed = open_installed_course(envelope.course, workspace=workspace)
    except CourseError:
        return envelope
    if installed.course.feedback is None:
        return envelope
    return replace(envelope, warnings=(*envelope.warnings, FEEDBACK_UNSUPPORTED))


def progress_json(progress: Progress) -> dict[str, Any]:
    return {
        "passed": list(progress.passed),
        "skipped": list(progress.skipped),
        "remaining": list(progress.remaining),
        "streak": {
            "current_days": progress.streak.current_days,
            "longest_days": progress.streak.longest_days,
        },
        "badges": [{"id": item.id, "label": item.label} for item in progress.badges],
        "objectives": [
            {
                "id": item.id,
                "lesson": item.lesson,
                "evidence": item.evidence,
                "assurance": item.assurance,
            }
            for item in progress.objectives
        ],
        "total": progress.total,
        "complete": progress.complete,
        "assurance": progress.assurance,
    }


def video_json(video: CompanionVideo) -> dict[str, str]:
    return {
        key: value
        for key, value in (
            ("url", video.url),
            ("title", video.title),
            ("start", video.start),
            ("end", video.end),
            ("transcript", video.transcript),
            ("transcript_text", video.transcript_text),
        )
        if value is not None
    }


def from_view(
    view: SessionView,
    *,
    course: str,
    message: str,
    advice: str,
    content: bool,
    progress: bool,
    warnings: tuple[Notice, ...] = (),
) -> Envelope:
    """Report a session view, with tutor content and progress only on request."""
    return Envelope(
        code=OK,
        message=message,
        advice=advice,
        course=course,
        context=view.context.profile,
        revision=view.revision,
        position=None
        if view.position is None
        else {"lesson": view.position.lesson, "step": view.position.step},
        content=dict(view.content) if content else {},
        legal_actions=tuple(
            VERBS[name] for name in view.legal_actions if name in VERBS
        ),
        progress=progress_json(view.progress) if progress else None,
        warnings=notices(view.findings) + warnings,
        videos={
            "course": [video_json(video) for video in view.course_videos],
            "lesson": [video_json(video) for video in view.lesson_videos],
        }
        if content and (view.course_videos or view.lesson_videos)
        else None,
    )


def emit(
    envelope: Envelope,
    *,
    as_json: bool,
    out: TextIO,
    err: TextIO,
    human: str | None = None,
) -> int:
    """Write human text to ``err``, the envelope to ``out`` if asked, and exit."""
    if human is None:
        lead = (
            envelope.message
            if envelope.ok
            else f"tutr: {envelope.code}: {envelope.message}"
        )
        details = envelope.warnings if envelope.findings is None else envelope.findings
        cautions = "".join(f"{notice_text(item)}\n" for item in details)
        created = "".join(f"Created {path}\n" for path in envelope.created)
        human = f"{lead}\n{created}{cautions}{envelope.advice}\n"
    err.write(human)
    if as_json:
        out.write(json.dumps(envelope.to_json()) + "\n")
    return envelope.exit_code
