"""Reference MCP server for installed courses in one local workspace."""

import json
import logging
from pathlib import Path
from typing import TypedDict

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from pydantic import StrictInt

from tutr import __version__
from tutr._course.install import InstalledPin, installed_pins, workspace_root
from tutr._engine.starters import prepare_lesson_entry
from tutr._mcp.host import ElicitationHost, GateAttempt
from tutr._mcp.projection import TOOL_NAMES, State, lesson_content, state
from tutr.course import CourseError
from tutr.host import HostServices
from tutr.session import (
    Action,
    Advance,
    AnswerQuiz,
    ChooseProject,
    PutCall,
    RequestHint,
    Revise,
    Session,
    Skip,
    Start,
)

RESOURCE = "tutr://courses/{course}/lesson"
RESOURCE_LIMIT = 65_536
LOGGER = logging.getLogger(__name__)


class LocalSession:
    def __init__(self, workspace: Path, course: str) -> None:
        self.workspace = workspace
        self.course = course
        self.host = ElicitationHost()
        self._session: Session | None = None
        self._snapshot: str | None = None
        self.lock = anyio.Lock()

    def open(self, snapshot: str | None = None) -> Session:
        session = self._session
        if session is None:
            session = Session.open(
                self.workspace, self.course, HostServices(learner_input=self.host)
            )
        elif snapshot is not None and snapshot != self._snapshot:
            session.refresh_course()
        else:
            return session
        self._snapshot = session.view().snapshot
        self._session = session
        return session

    def _apply(self, action: Action, revision: int, key: str, snapshot: str) -> State:
        session = self.open(snapshot)
        view = session.apply(action, expected_revision=revision, request_key=key)
        if (
            isinstance(action, Advance)
            and view.position is not None
            and view.position.step == "goal"
            and session.view().revision == view.revision
        ):
            _, warning = prepare_lesson_entry(self.course, self.workspace, view)
            if warning is not None:
                LOGGER.warning("Lesson starter files were not copied.")
        return state(self.course, view)

    async def apply(
        self, ctx: Context, action: Action, revision: int, key: str, snapshot: str
    ) -> State:
        async with self.lock:
            attempt = GateAttempt(ctx)
            token = self.host.attempt.set(attempt)
            try:
                return await anyio.to_thread.run_sync(
                    self._apply, action, revision, key, snapshot
                )
            except CourseError as error:
                code = (
                    "unsupported_capability" if attempt.form_unavailable else error.code
                )
                raise ToolError(code) from None
            finally:
                self.host.attempt.reset(token)

    async def status(self, snapshot: str) -> State:
        async with self.lock:
            try:
                return await anyio.to_thread.run_sync(self._status, snapshot)
            except CourseError as error:
                raise ToolError(error.code) from None

    def _status(self, snapshot: str) -> State:
        return state(self.course, self.open(snapshot).view())

    def _lesson(self, snapshot: str) -> str:
        session = self.open(snapshot)
        view = session.view()
        if view.position is not None and view.position.step != "explain-back":
            view = session.view(audience="tutor")
        content = json.dumps(lesson_content(view))
        if len(content) > RESOURCE_LIMIT:
            raise ResourceError("content_too_large")
        return content

    async def lesson(self, snapshot: str) -> str:
        async with self.lock:
            try:
                return await anyio.to_thread.run_sync(self._lesson, snapshot)
            except CourseError as error:
                raise ResourceError(error.code) from None


class CourseEntry(TypedDict):
    course: str
    version: str | None
    lesson_uri: str


class CourseList(TypedDict):
    courses: list[CourseEntry]


class WorkspaceSessions:
    def __init__(self, workspace: Path, pin: str | None) -> None:
        self.workspace = workspace_root(workspace)
        self.pin = pin
        self.sessions: dict[str, LocalSession] = {}
        if pin is not None:
            pinned = LocalSession(self.workspace, pin)
            pinned.open()
            self.sessions[pin] = pinned

    def _pins(self) -> tuple[InstalledPin, ...]:
        return tuple(
            item
            for item in installed_pins(self.workspace)
            if self.pin is None or item["name"] == self.pin
        )

    async def _catalogue(self) -> tuple[InstalledPin, ...]:
        try:
            return await anyio.to_thread.run_sync(self._pins)
        except CourseError as error:
            raise ToolError(error.code) from None

    async def list_courses(self) -> CourseList:
        return {
            "courses": [
                {
                    "course": item["name"],
                    "version": item["version"],
                    "lesson_uri": RESOURCE.format(course=item["name"]),
                }
                for item in await self._catalogue()
            ]
        }

    async def select(self, course: str | None) -> tuple[LocalSession, str]:
        snapshots = {item["name"]: item["identity"] for item in await self._catalogue()}
        if course is None:
            if not snapshots:
                raise ToolError("no_courses")
            if len(snapshots) != 1:
                raise ToolError("course_required")
            (course,) = snapshots
        elif course not in snapshots:
            raise ToolError("unknown_course")
        if course not in self.sessions:
            self.sessions[course] = LocalSession(self.workspace, course)
        return self.sessions[course], snapshots[course]

    async def apply(
        self, ctx: Context, action: Action, revision: int, key: str, course: str | None
    ) -> State:
        local, snapshot = await self.select(course)
        return await local.apply(ctx, action, revision, key, snapshot)

    async def status(self, course: str | None = None) -> State:
        local, snapshot = await self.select(course)
        return await local.status(snapshot)

    async def lesson(self, course: str) -> str:
        try:
            local, snapshot = await self.select(course)
        except ToolError as error:
            raise ResourceError(str(error)) from None
        return await local.lesson(snapshot)


def _register_step(
    server: MCPServer, local: WorkspaceSessions, action: Action, description: str
) -> None:
    async def step(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        course: str | None = None,
    ) -> State:
        return await local.apply(ctx, action, expected_revision, request_key, course)

    server.tool(name=TOOL_NAMES[type(action).__name__], description=description)(step)


def create_server(
    workspace: Path, course: str | None = None, *, destination: str | None = None
) -> MCPServer:
    local = WorkspaceSessions(workspace, course)
    server = MCPServer("Tutr", version=__version__)
    server.tool(
        name="tutr_list_courses",
        description="Discover installed courses and their lesson URIs.",
    )(local.list_courses)
    server.tool(name="tutr_status", description="Read the current Tutr session.")(
        local.status
    )
    server.resource(RESOURCE, name="Current lesson", mime_type="application/json")(
        local.lesson
    )
    _register_step(server, local, Start(), "Start the installed course.")
    _register_step(server, local, Advance(), "Take the next legal teaching step.")
    _register_step(
        server, local, Revise(), "Return to revise a lesson, with learner consent."
    )
    _register_step(server, local, Skip(), "Skip a lesson, with learner consent.")

    async def choose_project(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        choice: str,
        course: str | None = None,
    ) -> State:
        """Select a declared local project. Remote projects are unavailable."""
        if choice != "own" and not choice.startswith("./"):
            raise ToolError("unsupported_capability")
        selected, snapshot = await local.select(course)
        target = destination
        if target is None and choice != "own":
            target = f"{selected.course}-project"
        return await selected.apply(
            ctx,
            ChooseProject(choice, target),
            expected_revision,
            request_key,
            snapshot,
        )

    async def put_call(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        call_id: str,
        course: str | None = None,
    ) -> State:
        """Record that the tutor put a declared question to the learner."""
        return await local.apply(
            ctx, PutCall(call_id), expected_revision, request_key, course
        )

    async def request_hint(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        level: StrictInt = 1,
        course: str | None = None,
    ) -> State:
        """Request the next authored hint, then read the current lesson resource."""
        return await local.apply(
            ctx, RequestHint(level), expected_revision, request_key, course
        )

    async def answer_quiz(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        question: StrictInt,
        answer: StrictInt,
        course: str | None = None,
    ) -> State:
        """Relay a learner's optional quiz choice using zero-based indexes."""
        return await local.apply(
            ctx, AnswerQuiz(question, answer), expected_revision, request_key, course
        )

    server.tool(name=TOOL_NAMES["ChooseProject"])(choose_project)
    server.tool(name=TOOL_NAMES["PutCall"])(put_call)
    server.tool(name=TOOL_NAMES["RequestHint"])(request_hint)
    server.tool(name=TOOL_NAMES["AnswerQuiz"])(answer_quiz)
    return server
