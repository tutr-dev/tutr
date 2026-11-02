"""Parse learner commands, apply them through the SDK and report one envelope."""

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from functools import partial
from typing import Literal, NoReturn

from tutr._cli.envelope import (
    INVALID_ARGUMENTS,
    Envelope,
    Notice,
    emit,
    from_view,
    notices,
)
from tutr._cli.host import CliHost, request_key
from tutr.course import CourseError
from tutr.session import Action, Advance, ChooseProject, Session, SessionView, Start

KEY = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
NO_REPLY = "this needs no learner reply"
LEARNER_REPLY = "this needs the learner's reply"

STEP_ADVICE = {
    "goal": f"Teach the goal, then advance once the learner says they are ready; "
    f"{LEARNER_REPLY}.",
    "build": f"Guide the learner through the build, then advance when they have "
    f"finished; {LEARNER_REPLY}.",
    "calls": f"Put each call to the learner and record their own answer with "
    f"answer-call; {LEARNER_REPLY}.",
    "check": f"Run `tutr check` once the learner is ready for their work to be "
    f"checked; {LEARNER_REPLY}.",
    "review": f"Review the work with the learner, then advance once they confirm; "
    f"{LEARNER_REPLY}.",
    "explain-back": f"Ask the explain-back question and submit the learner's own "
    f"answer with explain-back; {LEARNER_REPLY}.",
}
# A project refusal leaves the course started; the same key finishes the start.
PROJECT_CODES = frozenset({"invalid_destination", "choice_required"})
PROJECT_ADVICE = (
    "Ask the learner which project option and destination to use, then rerun "
    f"`tutr start` with the same key; {LEARNER_REPLY}."
)
# These mean the learner's state moved on, or the key already names an action.
INSPECT_CODES = frozenset(
    {
        "host_error",
        "invalid_action",
        "invalid_admission",
        "invalid_context",
        "request_conflict",
        "stale_revision",
    }
)

Handler = Callable[[argparse.Namespace, CliHost], Envelope]
Mode = Literal["next", "resume", "progress"]


class UsageError(Exception):
    def __init__(self, usage: str, prog: str, message: str) -> None:
        super().__init__(message)
        self.message = message
        self.text = f"{usage}{prog}: error: {message}\n"


class Parser(argparse.ArgumentParser):
    """Raise usage errors, so a JSON caller still receives an envelope."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(self.format_usage(), self.prog, message)


def key(value: str) -> str:
    if not KEY.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "use 1 to 100 letters, digits, hyphens or underscores"
        )
    return value


def parser() -> Parser:
    common = Parser(add_help=False)
    common.add_argument(
        "--workspace",
        default=".",
        metavar="DIR",
        help="the learner's workspace (default: the current folder)",
    )
    common.add_argument(
        "--json", action="store_true", help="write one JSON envelope to stdout"
    )
    common.add_argument(
        "--attest-no-edits",
        action="store_true",
        help="attest that project editing is off during explain-back",
    )
    root = Parser(prog="tutr")
    commands = root.add_subparsers(dest="command", required=True)
    course = commands.add_parser("course", help="manage installed courses")
    add = course.add_subparsers(dest="action", required=True).add_parser(
        "add", parents=[common], help="install a course into the workspace"
    )
    add.add_argument("source", metavar="SOURCE")
    add.set_defaults(handler=add_course)
    start = commands.add_parser(
        "start", parents=[common], help="start a course with the learner's yes"
    )
    start.add_argument("course", metavar="COURSE")
    start.add_argument(
        "--project",
        required=True,
        metavar="CHOICE",
        help="a project option the course declares, such as own or ./starter",
    )
    start.add_argument(
        "--destination", metavar="DIR", help="where to put a copied project"
    )
    start.add_argument(
        "--confirmed-by",
        metavar="WHO",
        help="learner, only after the learner has said yes to starting",
    )
    start.add_argument(
        "--key", required=True, type=key, help="a fresh key, reused only to retry"
    )
    start.set_defaults(handler=start_course)
    readers: tuple[tuple[Mode, str], ...] = (
        ("next", "show the current step without changing it"),
        ("resume", "show the current step and a progress summary"),
        ("progress", "show passed, skipped, objectives and assurance"),
    )
    for mode, text in readers:
        reader = commands.add_parser(mode, parents=[common], help=text)
        reader.add_argument("course", metavar="COURSE")
        reader.set_defaults(handler=partial(show, mode=mode))
    return root


def run(arguments: Sequence[str]) -> int:
    """Run one learner command and return its exit code."""
    try:
        options = parser().parse_args(list(arguments))
    except UsageError as error:
        invalid = Envelope(
            code=INVALID_ARGUMENTS,
            message=error.message,
            advice=f"Fix the arguments as the usage shows, then rerun; {NO_REPLY}.",
        )
        return emit(
            invalid,
            as_json="--json" in arguments,
            out=sys.stdout,
            err=sys.stderr,
            human=error.text,
        )
    host = CliHost(
        confirmed_by=getattr(options, "confirmed_by", None),
        attest_no_edits=options.attest_no_edits,
    )
    handler: Handler = options.handler
    return emit(
        handler(options, host), as_json=options.json, out=sys.stdout, err=sys.stderr
    )


def add_course(options: argparse.Namespace, host: CliHost) -> Envelope:
    workspace: str = options.workspace
    try:
        installed = host.install(options.source, workspace=workspace)
    except CourseError as error:
        return refused(error, course=None)
    name = installed.course.summary["name"]
    try:
        view = host.open(name, workspace=workspace).view()
    except CourseError as error:
        return refused(error, course=name)
    return from_view(
        view,
        course=name,
        message=f"Added course {name}.",
        advice=advice(name, view, installed.course.project),
        content=False,
        progress=False,
        warnings=notices(installed.course.warnings),
    )


def start_course(options: argparse.Namespace, host: CliHost) -> Envelope:
    """Apply Start, the project choice and Advance, each under its own key."""
    course: str = options.course
    if not host.confirmed:
        return Envelope(
            code="confirmation_required",
            message="Starting needs the learner's own yes; nothing was written.",
            advice=f"Ask the learner whether to start {course} and which project to "
            f"use, then rerun with --confirmed-by learner; {LEARNER_REPLY}.",
            course=course,
        )
    steps: tuple[tuple[str, Action], ...] = (
        ("start", Start()),
        ("project", ChooseProject(options.project, options.destination)),
        ("advance", Advance()),
    )
    try:
        session = host.open(course, workspace=options.workspace)
    except CourseError as error:
        return refused(error, course=course)
    replayed: list[str] = []
    for step, action in steps:
        try:
            if replays(session, action, request_key(f"{options.key}.{step}")):
                replayed.append(step)
        except CourseError as error:
            project = step == "project" and error.code in PROJECT_CODES
            return refused(
                error, course=course, advice=PROJECT_ADVICE if project else None
            )
    try:
        view = session.view(audience="tutor")
    except CourseError as error:
        return refused(error, course=course)
    warnings = (
        (Notice("replayed", "Already applied under this key: " + ", ".join(replayed)),)
        if replayed
        else ()
    )
    return from_view(
        view,
        course=course,
        message=f"Started {course}, which {where(view)}.",
        advice=advice(course, view),
        content=True,
        progress=True,
        warnings=warnings,
    )


def replays(session: Session, action: Action, sdk_key: str) -> bool:
    """Apply one action, returning whether its key had already applied it."""
    before = session.view().revision
    after = session.apply(action, expected_revision=before, request_key=sdk_key)
    # A replay returns the original outcome, never a newer revision.
    return after.revision <= before


def show(
    options: argparse.Namespace,
    host: CliHost,
    *,
    mode: Mode,
) -> Envelope:
    """Read the current state; only progress omits the tutor view."""
    course: str = options.course
    try:
        session = host.open(course, workspace=options.workspace)
        view = session.view(audience="learner" if mode == "progress" else "tutor")
    except CourseError as error:
        return refused(error, course=course)
    progress = view.progress
    tally = (
        f"{len(progress.passed)} of {progress.total} lessons passed, "
        f"{len(progress.skipped)} skipped"
    )
    message = {
        "next": f"{course} {where(view)}.",
        "resume": f"Resuming {course}, which {where(view)}; {tally}.",
        "progress": f"{course}: {tally}; {len(progress.objectives)} objectives "
        f"evidenced, {progress.assurance} assurance.",
    }[mode]
    return from_view(
        view,
        course=course,
        message=message,
        advice=advice(course, view),
        content=mode != "progress",
        progress=mode != "next",
    )


def where(view: SessionView) -> str:
    if view.generation == 0:
        return "has not started"
    if view.position is None:
        return "has started, before its first lesson"
    return f"is at lesson {view.position.lesson}, step {view.position.step}"


def advice(course: str, view: SessionView, options: Sequence[str] = ()) -> str:
    """Name the next step and whose reply it needs, in one sentence."""
    choices = f" ({', '.join(options)})" if options else ""
    legal = view.legal_actions
    if view.generation == 0:
        return (
            f"Ask the learner whether to start {course} and which project to use"
            f"{choices}; `tutr start` needs their reply."
        )
    if "ChooseProject" in legal:
        return (
            f"Ask the learner which project to use{choices}, then finish with "
            f"`tutr start` and its first key; {LEARNER_REPLY}."
        )
    if not legal:
        return f"{course} is complete, so tell the learner; {NO_REPLY}."
    if view.position is None or legal == ("Advance",):
        return f"Advance to the next lesson of {course}; {NO_REPLY}."
    return STEP_ADVICE[view.position.step]


def refused(
    error: CourseError, *, course: str | None, advice: str | None = None
) -> Envelope:
    finding = error.findings[0]
    return Envelope(
        code=error.code,
        message=finding.message,
        advice=advice or refusal_advice(error, course),
        course=course,
    )


def refusal_advice(error: CourseError, course: str | None) -> str:
    name = course or "the course"
    finding = error.findings[0].code
    if error.code == "recovery_required":
        return (
            f"Stop and tell the learner that {name}'s records need inspection "
            f"before anything else; {LEARNER_REPLY}."
        )
    if error.code == "invalid_source" and finding in {
        "req-course-pin",
        "req-course-name",
    }:
        return f"Add {name} with `tutr course add SOURCE`, then rerun; {NO_REPLY}."
    if error.code in INSPECT_CODES:
        return (
            f"Run `tutr resume {name}` to see the committed state before trying "
            f"a fresh key; {NO_REPLY}."
        )
    return f"Fix what the message names, then rerun; {NO_REPLY}."
