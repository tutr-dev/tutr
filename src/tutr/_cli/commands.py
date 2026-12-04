"""Parse learner commands, apply them through the SDK and report one envelope."""

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal, NoReturn
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tutr._cli.envelope import (
    INVALID_ARGUMENTS,
    OK,
    Envelope,
    Notice,
    emit,
    from_view,
    notices,
    with_feedback_notice,
)
from tutr._cli.host import CliHost, request_key
from tutr._cli.registry import git_source, install_source
from tutr._course.install import install_for_local_start, installed_pins
from tutr._course.reader import StrictValidationError, is_remote_source
from tutr._course.scaffold import ScaffoldInputError, scaffold_course
from tutr._engine.checks import valid_observed_detail
from tutr.course import (
    HOST_ATTESTED_01,
    CourseError,
    Finding,
    open_course,
    open_installed_course,
    prepare_lesson,
)
from tutr.session import (
    Action,
    Advance,
    AnswerCall,
    AnswerQuiz,
    ChooseProject,
    ExplainBack,
    PutCall,
    RequestHint,
    Revise,
    RunCheck,
    Session,
    SessionView,
    Skip,
    Start,
)

KEY = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
NO_REPLY = "this needs no learner reply"
LEARNER_REPLY = "this needs the learner's reply"


@dataclass(frozen=True)
class Verb:
    """One `tutr advance` verb: the value options it needs and its SDK action."""

    needs: tuple[str, ...]
    action: Callable[[argparse.Namespace], Action]
    may: tuple[str, ...] = ()


ADVANCE_VERBS: dict[str, Verb] = {
    "choose-project": Verb(
        ("project",),
        lambda o: ChooseProject(o.project, o.destination),
        ("destination",),
    ),
    "advance": Verb((), lambda _: Advance()),
    "skip": Verb((), lambda _: Skip()),
    "revise": Verb((), lambda _: Revise()),
    "put-call": Verb(("call",), lambda o: PutCall(o.call)),
    "answer-call": Verb(("call", "reply"), lambda o: AnswerCall(o.call, o.reply)),
    "hint": Verb(("level",), lambda o: RequestHint(o.level)),
    "answer-quiz": Verb(
        ("question", "answer"), lambda o: AnswerQuiz(o.question, o.answer)
    ),
    "explain-back": Verb(
        ("submission", "met", "of"), lambda o: ExplainBack(o.submission)
    ),
}
VALUE_OPTIONS = (
    "project",
    "destination",
    "call",
    "reply",
    "level",
    "question",
    "answer",
    "submission",
    "met",
    "of",
)

STEP_ADVICE = {
    "goal": "State the goal as written and offer a brief orientation or use `hint` "
    "if the learner asks for help; advancing needs the learner's reply.",
    "build": f"Guide the learner through the build, then advance when they have "
    f"finished; {LEARNER_REPLY}.",
    "calls": f"Put each call to the learner and record their own answer with "
    f"answer-call; {LEARNER_REPLY}.",
    "check": f"Run `tutr check` once the learner is ready for their work to be "
    f"checked; {LEARNER_REPLY}.",
    "review": f"Review the work with the learner, then advance once they confirm; "
    f"{LEARNER_REPLY}.",
    "explain-back": f"Keep project editing off and pass --attest-no-edits until "
    f"explain-back ends; ask its question and submit the learner's own answer with "
    f"explain-back; {LEARNER_REPLY}.",
}
EXPLAIN_RETRY_ADVICE = (
    "The explanation did not pass. Pick one tutor-only rubric criterion it "
    "missed, say what it already got right, and ask one focused question about "
    "that criterion without revealing the rubric. If the earlier explanation is "
    "not in this conversation, ask the explain-back question again instead. "
    "Then submit the learner's whole revised explanation with explain-back; "
    f"{LEARNER_REPLY}."
)
GATE_ADVICE = (
    "Ask the learner, then rerun with --confirmed-by learner and the same key "
    f"once they say yes; {LEARNER_REPLY}."
)
CONTROLS_ADVICE = (
    "Stop editing the project, then rerun with --attest-no-edits and pass it on "
    f"every command until explain-back ends; {NO_REPLY}."
)
COMMAND_CHECK_ADVICE = (
    "The command line reports only observed checks and cannot run this command "
    f"check, so tell the learner and ask whether to skip the lesson; {LEARNER_REPLY}."
)
UNCREDITED = Notice(
    "uncredited",
    "Recorded without --confirmed-by learner, so the answer earns the learner "
    "no credit.",
)
HOST_ATTESTED = Notice(
    "host_attested",
    "Editing is off on the agent's own word (--attest-no-edits); Tutr cannot "
    "verify it, so explain-back is host-attested.",
)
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


def timezone(value: str) -> ZoneInfo:
    try:
        return ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise argparse.ArgumentTypeError(
            "use an IANA timezone such as Europe/Paris"
        ) from error


def whole(value: str, *, least: int = 0) -> int:
    if not value.isdecimal() or int(value) < least:
        raise argparse.ArgumentTypeError(f"use a whole number of {least} or more")
    return int(value)


def nonempty_path(value: str) -> str:
    if not value:
        raise argparse.ArgumentTypeError("supply a non-empty course path")
    return value


def submission(path: str) -> str:
    """Read the learner's explain-back answer, which never enters any record."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise argparse.ArgumentTypeError(f"cannot read {path}: {error}") from None


def lesson_options(command: Parser) -> None:
    """Add the options `advance` and `check` share: a revision, key and reply."""
    command.add_argument("course", metavar="COURSE")
    command.add_argument(
        "--revision",
        required=True,
        type=whole,
        metavar="N",
        help="the revision this command was decided at, from the last envelope",
    )
    command.add_argument(
        "--key", required=True, type=key, help="a fresh key, reused only to retry"
    )
    command.add_argument(
        "--confirmed-by",
        metavar="WHO",
        help="learner, only when relaying the learner's own reply",
    )


def add_advance(advance: Parser) -> None:
    lesson_options(advance)
    advance.add_argument("verb", metavar="VERB", choices=tuple(ADVANCE_VERBS))
    values = advance.add_argument_group("values some verbs need")
    values.add_argument("--project", metavar="CHOICE", help="for choose-project")
    values.add_argument("--destination", metavar="DIR", help="for choose-project")
    values.add_argument("--call", metavar="ID", help="for put-call and answer-call")
    values.add_argument(
        "--reply", metavar="TEXT", help="the learner's own reply, for answer-call"
    )
    values.add_argument(
        "--level",
        type=partial(whole, least=1),
        metavar="N",
        help="the next help level, for hint",
    )
    for name in ("question", "answer"):
        values.add_argument(
            f"--{name}", type=whole, metavar="N", help="for answer-quiz, from 0"
        )
    values.add_argument(
        "--submission",
        type=submission,
        metavar="FILE",
        help="a file holding the learner's own answer, for explain-back",
    )
    values.add_argument(
        "--met", type=whole, metavar="N", help="rubric criteria met, for explain-back"
    )
    values.add_argument(
        "--of", type=whole, metavar="N", help="rubric criteria in all, for explain-back"
    )
    advance.set_defaults(
        handler=advance_course, validate=partial(verb_options, advance)
    )


def verb_options(command: Parser, options: argparse.Namespace) -> None:
    """Refuse a verb missing a value it needs, or given one it never uses."""
    verb = ADVANCE_VERBS[options.verb]
    missing = [name for name in verb.needs if getattr(options, name) is None]
    if missing:
        command.error(f"{options.verb} needs " + ", ".join(f"--{n}" for n in missing))
    unused = [
        name
        for name in VALUE_OPTIONS
        if name not in (*verb.needs, *verb.may) and getattr(options, name) is not None
    ]
    if unused:
        command.error(
            f"{options.verb} does not take " + ", ".join(f"--{n}" for n in unused)
        )


def add_check(check: Parser) -> None:
    lesson_options(check)
    check.add_argument("check", metavar="CHECK")
    check.add_argument(
        "--result",
        required=True,
        choices=("pass", "fail", "error"),
        help="what the agent observed in the learner's saved work",
    )
    check.add_argument(
        "--detail", help="short, non-sensitive observation about a failed check"
    )
    check.set_defaults(validate=partial(check_options, check))
    check.set_defaults(handler=check_course)


def check_options(command: Parser, options: argparse.Namespace) -> None:
    if not valid_observed_detail(
        options.detail, failed_observation=options.result == "fail"
    ):
        command.error("--detail needs --result fail and 1–240 printable characters")


def start_options(command: Parser, options: argparse.Namespace) -> None:
    explicit = (options.project, options.destination, options.confirmed_by, options.key)
    if any(value is not None for value in explicit) and (
        options.project is None or options.key is None
    ):
        command.error("an explicit start requires both --project and --key")


def parser() -> Parser:
    output = Parser(add_help=False)
    output.add_argument(
        "--json", action="store_true", help="write one JSON envelope to stdout"
    )
    common = Parser(add_help=False, parents=[output])
    common.add_argument(
        "--workspace",
        default=".",
        metavar="DIR",
        help="the learner's workspace (default: the current folder)",
    )
    common.add_argument(
        "--attest-no-edits",
        action="store_true",
        help="attest that project editing is off during explain-back",
    )
    root = Parser(prog="tutr")
    commands = root.add_subparsers(dest="command", required=True)
    course = commands.add_parser("course", help="create, validate or install courses")
    actions = course.add_subparsers(dest="action", required=True)
    init = actions.add_parser(
        "init", parents=[output], help="scaffold a minimal course in a directory"
    )
    init.add_argument("directory", metavar="DIR")
    init.add_argument("--name", help="course ID; must match the directory name")
    init.add_argument(
        "--title", help="course heading; defaults from the directory name"
    )
    init.set_defaults(standalone_handler=init_course)
    validate = actions.add_parser(
        "validate",
        parents=[output],
        help="validate a local course without installing it",
    )
    validate.add_argument("path", type=nonempty_path, metavar="PATH")
    validate.add_argument(
        "--strict", action="store_true", help="treat warnings as validation failures"
    )
    validate.set_defaults(standalone_handler=validate_course)
    add = actions.add_parser(
        "add", parents=[common], help="install a course into the workspace"
    )
    add.add_argument("source", metavar="SOURCE")
    add.set_defaults(handler=add_course)
    install = commands.add_parser(
        "install", parents=[common], help="install a course by Git URL or registry name"
    )
    install.add_argument("source", metavar="SOURCE")
    install.set_defaults(handler=partial(add_course, resolve_input=install_source))
    commands.add_parser(
        "list", parents=[common], help="list the courses installed in the workspace"
    ).set_defaults(handler=list_courses)
    start = commands.add_parser(
        "start",
        parents=[common],
        help="start or resume a course by name, local path or Git source",
    )
    start.add_argument(
        "course",
        metavar="COURSE",
        help="an installed name, local path or Git source (e.g. gh:owner/repo)",
    )
    start.add_argument(
        "--project",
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
    start.add_argument("--key", type=key, help="a fresh key, reused only to retry")
    start.set_defaults(handler=start_course, validate=partial(start_options, start))
    readers: tuple[tuple[Mode, str], ...] = (
        ("next", "show the current step without changing it"),
        ("resume", "show the current step and a progress summary"),
        ("progress", "show current position, lessons left and evidence"),
    )
    for mode, text in readers:
        reader = commands.add_parser(mode, parents=[common], help=text)
        reader.add_argument("course", metavar="COURSE")
        if mode == "progress":
            reader.add_argument(
                "--timezone",
                metavar="ZONE",
                type=timezone,
                help="IANA timezone for streak dates (default: system local time)",
            )
        reader.set_defaults(handler=partial(show, mode=mode))
    add_advance(
        commands.add_parser(
            "advance", parents=[common], help="take one teaching step in a lesson"
        )
    )
    add_check(
        commands.add_parser(
            "check", parents=[common], help="report an observed check's result"
        )
    )
    return root


def run(arguments: Sequence[str]) -> int:
    """Run one learner command and return its exit code."""
    try:
        options = parser().parse_args(list(arguments))
        validate: Callable[[argparse.Namespace], None] | None = getattr(
            options, "validate", None
        )
        if validate is not None:
            validate(options)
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
    standalone: Callable[[argparse.Namespace], Envelope] | None = getattr(
        options, "standalone_handler", None
    )
    if standalone is not None:
        envelope = standalone(options)
    else:
        host = CliHost(
            confirmed_by=getattr(options, "confirmed_by", None),
            attest_no_edits=options.attest_no_edits,
        )
        handler: Handler = options.handler
        envelope = with_feedback_notice(
            handler(options, host), workspace=options.workspace
        )
    return emit(envelope, as_json=options.json, out=sys.stdout, err=sys.stderr)


def init_course(options: argparse.Namespace) -> Envelope:
    try:
        directory: str = options.directory
        if not directory:
            raise ScaffoldInputError("Supply a course directory.")
        name, files = scaffold_course(
            Path(directory), name=options.name, title=options.title
        )
    except (ScaffoldInputError, CourseError) as error:
        message = (
            error.findings[0].message if isinstance(error, CourseError) else str(error)
        )
        return Envelope(
            code=INVALID_ARGUMENTS,
            message=message,
            advice=f"Correct the directory or options, then rerun; {NO_REPLY}.",
        )
    except OSError:
        return Envelope(
            code="host_error",
            message="The course scaffold could not be written.",
            advice=f"Check permissions and free space, then rerun; {NO_REPLY}.",
        )
    return Envelope(
        code=OK,
        message=f"Scaffolded course {name}.",
        advice=f"Edit the placeholders to describe your course; {NO_REPLY}.",
        course=name,
        created=files,
    )


def validate_course(options: argparse.Namespace) -> Envelope:
    fix_advice = f"Fix the reported findings, then rerun; {NO_REPLY}."
    path: str = options.path
    source = path if is_remote_source(path) else Path(path)
    try:
        course = open_course(source, context=HOST_ATTESTED_01, strict=options.strict)
    except StrictValidationError as error:
        return Envelope(
            code=error.code,
            message=str(error),
            advice=fix_advice,
            course=error.course_name,
            context=error.profile,
            warnings=error.findings,
            findings=error.findings,
            invalid_input=True,
        )
    except CourseError as error:
        return Envelope(
            code=error.code,
            message="Course validation failed.",
            advice=fix_advice,
            findings=error.findings,
            invalid_input=True,
        )
    name = course.summary["name"]
    return Envelope(
        code=OK,
        message=f"Course {name} is valid.",
        advice=f"Review any warnings before using the course; {NO_REPLY}.",
        course=name,
        context=course.context.profile,
        warnings=course.warnings,
        summary=course.summary,
        identity=course.identity,
    )


def add_course(
    options: argparse.Namespace,
    host: CliHost,
    *,
    resolve_input: Callable[[str], str] = str,
) -> Envelope:
    workspace: str = options.workspace
    try:
        installed = host.install(resolve_input(options.source), workspace=workspace)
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


def list_courses(options: argparse.Namespace, _host: CliHost) -> Envelope:
    try:
        pins = installed_pins(options.workspace)
    except CourseError as error:
        return refused(error, course=None)
    rows = [
        f"{pin['name']}  {pin['version'] or 'unversioned'}  "
        f"{pin['identity']}  {pin['source']}"
        for pin in pins
    ]
    return Envelope(
        code="ok",
        message="Installed courses:\n" + "\n".join(rows)
        if rows
        else "No courses installed in this workspace.",
        advice=f"Tell the learner to run `tutr start COURSE` themselves; {NO_REPLY}."
        if rows
        else f"Run `tutr install SOURCE` to install a course; {NO_REPLY}.",
        courses=pins,
    )


def learner_course_name(course: str, workspace: str, host: CliHost) -> str:
    source = f"https://{course}" if course.startswith("github.com/") else course
    if is_remote_source(source):
        installed = host.install(git_source(source), workspace=workspace)
    elif "/" in source or source in {".", ".."}:
        installed = install_for_local_start(
            source.rstrip("/") or "/", workspace=workspace
        )
    else:
        return course
    return installed.course.summary["name"]


def start_course(options: argparse.Namespace, host: CliHost) -> Envelope:
    """Start directly, or relay the learner's choice under explicit retry keys."""
    course: str = options.course
    workspace: str = options.workspace
    if options.key is None:
        try:
            name = learner_course_name(course, workspace, host)
        except CourseError as error:
            return refused(error, course=None)
        return start_for_learner(name, workspace, host)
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
        started = session.view().generation == 1
    except CourseError as error:
        return refused(error, course=course)
    replayed: list[str] = []
    for step, action in steps:
        try:
            if replays(session, action, request_key(f"{options.key}.{step}")):
                replayed.append(step)
        except CourseError as error:
            if step == "start" and started and error.code == "invalid_action":
                # Start was already committed, but not under this explicit key.
                continue
            project = step == "project" and error.code in PROJECT_CODES
            return refused(
                error, course=course, advice=PROJECT_ADVICE if project else None
            )
    try:
        view = session.view(audience="tutor")
        starter, kept = enter_lesson(course, options.workspace, view)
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
        message=f"Started {course}, which {where(view)}.{starter}",
        advice=advice(course, view),
        content=True,
        progress=True,
        warnings=warnings + kept,
    )


def learner_start_actions(
    course: str, workspace: str, view: SessionView
) -> list[tuple[str, Action]]:
    steps: list[tuple[str, Action]] = []
    if view.generation == 0:
        steps.append(("start", Start()))
    if view.generation == 0 or "ChooseProject" in view.legal_actions:
        choices = open_installed_course(course, workspace=workspace).course.project
        if "own" in choices:
            steps.append(("project", ChooseProject("own")))
        elif len(choices) == 1:
            steps.append(("project", ChooseProject(choices[0], f"{course}-project")))
        else:
            raise CourseError(
                "choice_required",
                Finding(
                    "req-project-choice",
                    "COURSE.md",
                    "Choose a project with --project, --destination, --key and "
                    "--confirmed-by learner. Options: " + ", ".join(choices) + ".",
                ),
            )
    steps.append(("advance", Advance()))
    return steps


def start_for_learner(course: str, workspace: str, host: CliHost) -> Envelope:
    """A direct learner invocation starts at the goal or reads committed state."""
    host.confirmed_by = "learner"
    starter = ""
    warnings: tuple[Notice, ...] = ()
    try:
        session = host.open(course, workspace=workspace)
        current = session.view()
        resumed = current.position is not None or current.progress.complete
        if not resumed:
            for step, action in learner_start_actions(course, workspace, current):
                current = session.apply(
                    action,
                    expected_revision=current.revision,
                    request_key=request_key(
                        f"learner-start.{course}.{current.generation}.{step}"
                    ),
                )
            starter, warnings = enter_lesson(course, workspace, current)
    except CourseError as error:
        retry = (
            "Retry with --project, a different --destination, --key and "
            "--confirmed-by learner."
            if error.code in {"copy_conflict", "invalid_destination"}
            else None
        )
        return refused(error, course=course, advice=retry, host=host)
    status = "Resuming" if resumed else "Started"
    goal = "".join(
        c for c in current.content.get("Goal", "") if c.isprintable() or c in "\n\t"
    )
    message = f"{status} {course}, which {where(current)}.{starter}"
    return from_view(
        current,
        course=course,
        message=f"{message}\n\n{goal}" if goal else message,
        advice=advice(course, current),
        content=True,
        progress=True,
        warnings=warnings + host_notices(host),
    )


def replays(
    session: Session, action: Action, sdk_key: str, *, revision: int | None = None
) -> bool:
    """Apply one action, returning whether its key had already applied it.

    ``revision`` is the caller's expected revision; by default, the current one.
    """
    before = session.view().revision
    after = session.apply(
        action,
        expected_revision=before if revision is None else revision,
        request_key=sdk_key,
    )
    if isinstance(action, AnswerQuiz):
        return after.feedback.get("replayed") is True
    # Evidence actions advance the journal; quizzes use separate delivery state.
    return after.revision <= before


def enter_lesson(
    course: str, workspace: str, view: SessionView
) -> tuple[str, tuple[Notice, ...]]:
    """Copy the starter files of a lesson just entered, never overwriting any.

    Only entering a lesson leaves it at its goal step. Starter files already in
    place mean a retry; if only some are, none are copied and the learner's stay.
    Returns a sentence naming what was copied, and any warning.
    """
    if view.position is None or view.position.step != "goal":
        return "", ()
    installed = open_installed_course(course, workspace=workspace)
    lesson = next(
        (i for i in installed.course.lessons if i.id == view.position.lesson), None
    )
    if lesson is None or not lesson.starter:
        return "", ()
    project = CliHost.project(installed)
    if project is None or all((project.root / n).exists() for n in lesson.starter):
        return "", ()
    try:
        copied = prepare_lesson(installed, project, lesson.id)
    except CourseError as error:
        # The lesson has started either way, so a failed copy only warns.
        kept = (
            "Some starter files are already in the project, so none were copied "
            "and nothing was overwritten."
            if error.code == "copy_conflict"
            else f"No starter files were copied: {error.findings[0].message}"
        )
        return "", (Notice("starter_not_copied", kept),)
    return f" Copied {', '.join(copied)} into the project.", ()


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
        if mode == "progress":
            view = session.view(timezone=options.timezone)
        else:
            view = session.view(audience="tutor")
    except CourseError as error:
        return refused(error, course=course, host=host)
    progress = view.progress
    tally = (
        f"{len(progress.passed)} of {progress.total} lessons passed, "
        f"{len(progress.skipped)} skipped"
    )
    if mode == "progress":
        message = progress_message(course, view, tally)
    elif mode == "resume":
        message = f"Resuming {course}, which {where(view)}; {tally}."
    else:
        message = f"{course} {where(view)}."
    return from_view(
        view,
        course=course,
        message=message,
        advice=advice(course, view),
        content=mode != "progress",
        progress=mode != "next",
        warnings=host_notices(host),
    )


def progress_message(course: str, view: SessionView, tally: str) -> str:
    progress = view.progress
    position = where(view)
    if view.generation != 0:
        if progress.complete:
            position = "is complete"
        elif (
            view.position is not None and view.position.lesson not in progress.remaining
        ):
            position = f"is between lessons, after {view.position.lesson}"
    remaining = ", ".join(progress.remaining) or "none"
    current = progress.streak.current_days
    days = "day" if current == 1 else "days"
    badges = ", ".join(badge.label for badge in progress.badges) or "none"
    return (
        f"{course} {position}; {tally}, {len(progress.remaining)} left ({remaining}); "
        f"{len(progress.objectives)} objectives evidenced, "
        f"{progress.assurance} assurance; current streak: {current} {days}. "
        f"Earned badges: {badges}."
    )


def advance_course(options: argparse.Namespace, host: CliHost) -> Envelope:
    """Apply one `tutr advance` verb under the caller's revision and key."""
    course: str = options.course
    verb: str = options.verb
    if verb == "explain-back":
        host.judged = (options.met, options.of)
    try:
        session = host.open(course, workspace=options.workspace)
        replayed = replays(
            session,
            ADVANCE_VERBS[verb].action(options),
            request_key(options.key),
            revision=options.revision,
        )
        view = session.view(audience="tutor")
        starter, kept = (
            enter_lesson(course, options.workspace, view)
            if verb == "advance"
            else ("", ())
        )
    except CourseError as error:
        return refused(error, course=course, host=host)
    warnings = (Notice("replayed", f"Already applied under this key: {verb}"),)
    return from_view(
        view,
        course=course,
        message=outcome(verb, options, view, host) + starter,
        advice=advice(course, view),
        content=True,
        progress=True,
        warnings=(warnings if replayed else ()) + kept + host_notices(host),
    )


def outcome(
    verb: str, options: argparse.Namespace, view: SessionView, host: CliHost
) -> str:
    """Say in one sentence what a verb did."""
    if verb == "answer-call":
        credit = "an uncredited" if host.uncredited_calls else "the learner's"
        return f"Recorded {credit} answer to call {options.call}."
    if verb == "put-call":
        return f"Put call {options.call} to the learner."
    if verb == "hint" and view.help is not None:
        return f"Gave help level {view.help.level} ({view.help.kind})."
    if verb == "answer-quiz" and view.quiz is not None:
        result = "right" if view.quiz.correct else "wrong"
        if view.quiz.revisit:
            result += ", so revisit it"
        return f"Quiz question {view.quiz.question} was answered {result}."
    if verb == "explain-back":
        lesson = None if view.position is None else view.position.lesson
        judged = [item for item in view.judgements if item.lesson == lesson]
        if judged:
            result = "passed" if judged[-1].passed else "did not pass"
            return (
                f"Recorded the explain-back judgement, {judged[-1].met} of "
                f"{judged[-1].of} criteria met, which {result}."
            )
    done = {
        "choose-project": "Chose the project",
        "skip": "Skipped the lesson",
        "revise": "Went back to revise",
    }
    return f"{done.get(verb, 'Moved on')}; {options.course} {where(view)}."


def check_course(options: argparse.Namespace, host: CliHost) -> Envelope:
    """Report the agent's observation of the learner's saved work."""
    course: str = options.course
    try:
        installed = open_installed_course(course, workspace=options.workspace)
    except CourseError as error:
        return refused(error, course=course)
    # Only observed checks take the agent's report. A command check finds no
    # evidence service, so the session refuses it before any gate or admission.
    observed = any(
        check.id == options.check and check.kind == "observe"
        for lesson in installed.course.lessons
        for check in lesson.checks
    )
    host.observed = options.result if observed else None
    host.observed_detail = options.detail if observed else None
    try:
        session = host.open(course, workspace=options.workspace)
        replayed = replays(
            session,
            RunCheck(options.check),
            request_key(options.key),
            revision=options.revision,
        )
        view = session.view(audience="tutor")
    except CourseError as error:
        command = not observed and error.code == "unsupported_capability"
        return refused(
            error,
            course=course,
            host=host,
            advice=COMMAND_CHECK_ADVICE if command else None,
        )
    warnings = (Notice("replayed", "Already applied under this key: check"),)
    detail = view.content.get(f"observed-{options.check}") if not replayed else None
    return from_view(
        view,
        course=course,
        message=f"Reported check {options.check} as {options.result}; "
        f"{course} {where(view)}." + (f" Observed: {detail}" if detail else ""),
        advice=advice(course, view),
        content=True,
        progress=True,
        warnings=(warnings if replayed else ()) + host_notices(host),
    )


def host_notices(host: CliHost) -> tuple[Notice, ...]:
    """Disclose what rests on the agent's word alone."""
    return ((HOST_ATTESTED,) if host.attested_controls else ()) + (
        (UNCREDITED,) if host.uncredited_calls else ()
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
    if view.feedback.get("quiz_retry"):
        return (
            "Reteach from the lesson content and any quiz-feedback or quiz-reteach "
            "guidance, "
            f"then retry the same question; {LEARNER_REPLY}."
        )
    if view.feedback.get("explain_retry") and "ExplainBack" in legal:
        return EXPLAIN_RETRY_ADVICE
    if view.feedback.get("ready_to_advance"):
        if view.position.step == "check":
            return (
                f"All required checks passed. Run `tutr advance {course} advance` "
                "to enter review; "
                f"{NO_REPLY} until review."
            )
        finish = "the course" if len(view.progress.remaining) == 1 else "the lesson"
        return (
            f"Explain-back passed. Run `tutr advance {course} advance` with "
            f"--attest-no-edits to finish {finish}; {NO_REPLY}."
        )
    help = view.help
    if (
        view.position.step == "goal"
        and help is not None
        and (help.lesson, help.snapshot, help.generation)
        == (view.position.lesson, view.snapshot, view.generation)
    ):
        guidance = (
            "Adapt the hint for the learner and wait until they are ready"
            if help.hint
            else "Give a brief orientation from the goal and any build outline"
        )
        return f"{guidance}; advancing needs the learner's reply."
    return STEP_ADVICE[view.position.step]


def refused(
    error: CourseError,
    *,
    course: str | None,
    advice: str | None = None,
    host: CliHost | None = None,
) -> Envelope:
    """Report a refusal, naming the missing word when the host's reports caused it.

    A gate the agent did not confirm refuses at once, before anything is
    written. Assessment controls the agent did not attest refuse explain-back.
    """
    if host is not None and host.unconfirmed_gates and error.code == "invalid_action":
        return Envelope(
            code="confirmation_required",
            message=f"The {host.unconfirmed_gates[-1]} gate needs the learner's own "
            "yes; nothing was written.",
            advice=GATE_ADVICE,
            course=course,
        )
    controls = (
        host is not None
        and host.unattested_controls
        and error.code == "unsupported_capability"
    )
    finding = error.findings[0]
    return Envelope(
        code=error.code,
        message="Explain-back needs project editing off, and this command did not "
        "attest that."
        if controls
        else finding.message,
        advice=CONTROLS_ADVICE if controls else advice or refusal_advice(error, course),
        course=course,
    )


def refusal_advice(error: CourseError, course: str | None) -> str:
    name = course or "the course"
    finding = error.findings[0].code
    if finding == "required-checks-pending":
        return (
            "Use the requirement and any observation to name the smallest fix. "
            f"With the learner's go-ahead, run `tutr advance {name} revise`, "
            "then return to check and rerun only "
            f"the outstanding checks before advancing; {LEARNER_REPLY}."
        )
    if error.code == "recovery_required":
        return (
            f"Stop and tell the learner that {name}'s records need inspection "
            f"before anything else; {LEARNER_REPLY}."
        )
    if error.code == "invalid_source" and finding == "req-course-pin":
        return (
            f"Add {name} here with `tutr course add SOURCE --workspace DIR` "
            "using the workspace shown above, or rerun with "
            f"`--workspace DIR` pointing to where it was installed; {NO_REPLY}."
        )
    if error.code == "invalid_source" and finding == "req-course-name":
        return f"Add {name} with `tutr course add SOURCE`, then rerun; {NO_REPLY}."
    if error.code in INSPECT_CODES:
        return (
            f"Run `tutr resume {name}` to see the committed state before trying "
            f"a fresh key; {NO_REPLY}."
        )
    return f"Fix what the message names, then rerun; {NO_REPLY}."
