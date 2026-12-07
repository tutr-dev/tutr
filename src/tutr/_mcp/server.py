"""Reference MCP server for an already-installed, local course."""

import json
import logging
from pathlib import Path

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from pydantic import StrictInt

from tutr import __version__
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

RESOURCE = "tutr://session/lesson"
RESOURCE_LIMIT = 65_536
LOGGER = logging.getLogger(__name__)


class LocalSession:
    def __init__(self, workspace: Path, course: str) -> None:
        self.workspace = workspace
        self.course = course
        self.host = ElicitationHost()
        self.session = Session.open(
            workspace, course, HostServices(learner_input=self.host)
        )
        self.lock = anyio.Lock()

    def _apply(self, action: Action, revision: int, key: str) -> State:
        view = self.session.apply(action, expected_revision=revision, request_key=key)
        if (
            isinstance(action, Advance)
            and view.position is not None
            and view.position.step == "goal"
            and self.session.view().revision == view.revision
        ):
            _, warning = prepare_lesson_entry(self.course, self.workspace, view)
            if warning is not None:
                LOGGER.warning("Lesson starter files were not copied.")
        return state(view)

    async def apply(
        self, ctx: Context, action: Action, revision: int, key: str
    ) -> State:
        async with self.lock:
            attempt = GateAttempt(ctx)
            token = self.host.attempt.set(attempt)
            try:
                return await anyio.to_thread.run_sync(
                    self._apply, action, revision, key
                )
            except CourseError as error:
                code = (
                    "unsupported_capability" if attempt.form_unavailable else error.code
                )
                raise ToolError(code) from None
            finally:
                self.host.attempt.reset(token)

    async def status(self) -> State:
        async with self.lock:
            try:
                return state(await anyio.to_thread.run_sync(self.session.view))
            except CourseError as error:
                raise ToolError(error.code) from None

    def _lesson(self) -> str:
        view = self.session.view()
        if view.position is not None and view.position.step != "explain-back":
            view = self.session.view(audience="tutor")
        content = json.dumps(lesson_content(view))
        if len(content) > RESOURCE_LIMIT:
            raise ResourceError("content_too_large")
        return content

    async def lesson(self) -> str:
        async with self.lock:
            try:
                return await anyio.to_thread.run_sync(self._lesson)
            except CourseError as error:
                raise ResourceError(error.code) from None


def _register_step(
    server: MCPServer, local: LocalSession, action: Action, description: str
) -> None:
    async def step(
        ctx: Context, expected_revision: StrictInt, request_key: str
    ) -> State:
        return await local.apply(ctx, action, expected_revision, request_key)

    server.tool(name=TOOL_NAMES[type(action).__name__], description=description)(step)


def create_server(
    workspace: Path, course: str, *, destination: str | None = None
) -> MCPServer:
    local = LocalSession(workspace, course)
    server = MCPServer("Tutr", version=__version__)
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
        ctx: Context, expected_revision: StrictInt, request_key: str, choice: str
    ) -> State:
        """Select a declared local project. Remote projects are unavailable."""
        if choice != "own" and not choice.startswith("./"):
            raise ToolError("unsupported_capability")
        return await local.apply(
            ctx, ChooseProject(choice, destination), expected_revision, request_key
        )

    async def put_call(
        ctx: Context, expected_revision: StrictInt, request_key: str, call_id: str
    ) -> State:
        """Record that the tutor put a declared question to the learner."""
        return await local.apply(ctx, PutCall(call_id), expected_revision, request_key)

    async def request_hint(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        level: StrictInt = 1,
    ) -> State:
        """Request the next authored hint, then read the current lesson resource."""
        return await local.apply(
            ctx, RequestHint(level), expected_revision, request_key
        )

    async def answer_quiz(
        ctx: Context,
        expected_revision: StrictInt,
        request_key: str,
        question: StrictInt,
        answer: StrictInt,
    ) -> State:
        """Relay a learner's optional quiz choice using zero-based indexes."""
        return await local.apply(
            ctx, AnswerQuiz(question, answer), expected_revision, request_key
        )

    server.tool(name=TOOL_NAMES["ChooseProject"])(choose_project)
    server.tool(name=TOOL_NAMES["PutCall"])(put_call)
    server.tool(name=TOOL_NAMES["RequestHint"])(request_hint)
    server.tool(name=TOOL_NAMES["AnswerQuiz"])(answer_quiz)
    return server
