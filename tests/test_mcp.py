import json
import shutil
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, MCPError, StdioServerParameters, stdio_client, types
from test_upgrade import make_case, to_check

from tutr.cli import main
from tutr.course import install_course
from tutr.host import GateReport, HostServices
from tutr.session import Advance, RunCheck, Session, Start
from tutr.upgrade import AcceptUpgrade

COURSE = Path(__file__).parent / "fixtures/tutr/quickstart"
REUSABLE_PROMPT = Path(__file__).parents[1] / "examples/reusable-prompt"
RESOURCE = "tutr://courses/{course}/lesson"


def test_mcp_explains_optional_dependency(monkeypatch, capsys):
    monkeypatch.setattr("tutr._mcp.find_spec", lambda _name: None)
    assert main(["mcp", "serve", "--workspace", ".", "--course", "quickstart"]) == 2
    output = capsys.readouterr()
    assert output.out == "" and "tutr-dev[mcp]" in output.err


@asynccontextmanager
async def client(
    workspace, callback=None, *, course="quickstart"
) -> AsyncIterator[ClientSession]:
    process = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "tutr",
            "mcp",
            "serve",
            "--workspace",
            str(workspace),
            *(["--course", course] if course is not None else []),
        ],
    )
    with anyio.fail_after(15):
        async with stdio_client(process) as (read, write):
            async with ClientSession(
                read, write, elicitation_callback=callback
            ) as session:
                await session.initialize()
                yield session


async def action(session, name, revision, key, **arguments):
    result = await session.call_tool(
        "tutr_" + name,
        {"expected_revision": revision, "request_key": key, **arguments},
    )
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return result.structured_content


async def goal(session, **routing):
    started = await action(session, "start", 0, "start", **routing)
    assert started["legal_actions"] == ["tutr_choose_project"]
    chosen = await action(
        session,
        "choose_project",
        started["revision"],
        "choose-project",
        choice="own",
        **routing,
    )
    return await action(session, "advance", chosen["revision"], "enter-goal", **routing)


async def assert_tool_error(session, tool, code, **arguments):
    result = await session.call_tool("tutr_" + tool, arguments)
    assert result.is_error and code in str(result.content), result.content


def test_stdio_discovers_courses_installed_and_started_after_launch(tmp_path):
    async def scenario():
        async with client(tmp_path, course=None) as session:
            assert (
                await session.call_tool("tutr_list_courses")
            ).structured_content == {"courses": []}
            await assert_tool_error(session, "status", "no_courses")
            install_course(COURSE, workspace=tmp_path)
            status = await session.call_tool("tutr_status")
            assert status.structured_content["revision"] == 0
            Session.open(tmp_path, "quickstart").apply(
                Start(), expected_revision=0, request_key="external-start"
            )
            status = await session.call_tool("tutr_status")
            assert status.structured_content["revision"] > 0
            install_course(REUSABLE_PROMPT, workspace=tmp_path)
            discovered = (
                await session.call_tool("tutr_list_courses")
            ).structured_content
            assert {
                item["course"]: item["lesson_uri"] for item in discovered["courses"]
            } == {
                "quickstart": "tutr://courses/quickstart/lesson",
                "reusable-prompt": "tutr://courses/reusable-prompt/lesson",
            }
            await assert_tool_error(session, "status", "course_required")
            await assert_tool_error(
                session, "status", "unknown_course", course="../quickstart"
            )
            fresh = await action(session, "start", 0, "start", course="reusable-prompt")
            assert fresh["course"] == "reusable-prompt"

    anyio.run(scenario)


def test_stdio_pins_tools_and_resources_to_one_course(tmp_path):
    install_course(COURSE, workspace=tmp_path)
    install_course(REUSABLE_PROMPT, workspace=tmp_path)

    async def scenario():
        async with client(tmp_path) as session:
            discovered = (
                await session.call_tool("tutr_list_courses")
            ).structured_content
            assert [item["course"] for item in discovered["courses"]] == ["quickstart"]
            assert (await action(session, "start", 0, "start"))[
                "course"
            ] == "quickstart"
            await assert_tool_error(
                session, "status", "unknown_course", course="reusable-prompt"
            )
            with pytest.raises(MCPError, match="unknown_course"):
                await session.read_resource("tutr://courses/reusable-prompt/lesson")

    anyio.run(scenario)


def test_stdio_uses_distinct_cli_defaults_for_copied_projects(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    names = ("copy-one", "copy-two")
    for name in names:
        source = tmp_path / name
        shutil.copytree(COURSE, source)
        manifest = source / "COURSE.md"
        manifest.write_text(
            manifest.read_text()
            .replace("name: quickstart", f"name: {name}")
            .replace("- own", "- ./starter")
        )
        starter = source / "starter"
        starter.mkdir()
        (starter / "agent.py").write_text(name)
        install_course(source, workspace=workspace)

    async def accept(_context, _params):
        return types.ElicitResult(action="accept", content={"confirmed": True})

    async def scenario():
        async with client(workspace, accept, course=None) as session:
            for course in names:
                started = await action(session, "start", 0, "start", course=course)
                chosen = await action(
                    session,
                    "choose_project",
                    started["revision"],
                    "choose",
                    course=course,
                    choice="./starter",
                )
                assert (
                    workspace / f"{course}-project" / "agent.py"
                ).read_text() == course
                assert (
                    await action(
                        session,
                        "choose_project",
                        started["revision"],
                        "choose",
                        course=course,
                        choice="./starter",
                    )
                    == chosen
                )

    anyio.run(scenario)


@pytest.mark.parametrize("pin", [None, "quickstart"])
def test_stdio_reopens_a_course_after_an_external_upgrade(tmp_path, pin):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(COURSE, workspace=workspace)
    target = tmp_path / "target" / "quickstart"
    shutil.copytree(COURSE, target)
    lesson = target / "learn/intro/LESSON.md"
    lesson.write_text(
        lesson.read_text().replace("You can say what an agent tool is.", "A new goal.")
    )

    class Learner:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

    async def scenario():
        async with client(workspace, course=pin) as session:
            started = await action(session, "start", 0, "start")
            sdk = Session.open(
                workspace, "quickstart", HostServices(learner_input=Learner())
            )
            revision = started["revision"]
            upgrade = sdk.preview_upgrade(target, expected_revision=revision)
            sdk.apply(
                AcceptUpgrade(upgrade.base, upgrade.target),
                expected_revision=revision,
                request_key="external-upgrade",
            )
            reloaded = await session.call_tool("tutr_status")
            assert not reloaded.is_error, reloaded.content
            assert reloaded.structured_content["generation"] == 2
            assert reloaded.structured_content["snapshot"] != started["snapshot"]
            assert reloaded.structured_content["revision"] > revision
            await assert_tool_error(
                session,
                "choose_project",
                "stale_revision",
                expected_revision=revision,
                request_key="old-choice",
                choice="own",
            )

    anyio.run(scenario)


def test_stdio_upgrade_refresh_preserves_a_pending_check_in_the_new_generation(
    tmp_path,
):
    case = make_case(tmp_path)

    async def scenario():
        async with client(case.workspace, course="minimal") as session:
            initial = await session.call_tool("tutr_status")
            assert initial.structured_content["generation"] == 1
            case.accept(case.preview())
            case.do(Advance())
            to_check(case)

            async def read_during_check():
                status = await session.call_tool("tutr_status")
                assert not status.is_error, status.content
                assert status.structured_content["generation"] == 2
                assert status.structured_content["position"]["step"] == "check"

            def while_pending(request):
                assert request.binding.generation == 2
                anyio.from_thread.run(read_during_check)

            case.host.during_check = while_pending
            outcome = await anyio.to_thread.run_sync(case.do, RunCheck("work-ok"))
            assert outcome.checks[0].result == "pass"

    anyio.run(scenario)


def test_stdio_isolates_course_revisions_gates_resources_and_replay(tmp_path):
    install_course(COURSE, workspace=tmp_path)
    install_course(REUSABLE_PROMPT, workspace=tmp_path)
    gate_entered = anyio.Event()
    finish_gate = anyio.Event()
    prompts = []

    async def accept(_context, params):
        prompts.append(params.message)
        if len(prompts) == 3:
            gate_entered.set()
            await finish_gate.wait()
        return types.ElicitResult(action="accept", content={"confirmed": True})

    async def scenario():
        quick = {"course": "quickstart"}
        prompt = {"course": "reusable-prompt"}
        async with client(tmp_path, accept, course=None) as session:
            first = await goal(session, **quick)
            second = await goal(session, **prompt)
            for routing, current in ((quick, first), (prompt, second)):
                resource = (
                    await session.read_resource(RESOURCE.format(**routing))
                ).contents[0]
                assert current["course"] == routing["course"]
                assert isinstance(resource, types.TextResourceContents)
                assert json.loads(resource.text)["Goal"].startswith(
                    "You can say" if routing == quick else "You have chosen"
                )
            moved = {}

            async def leave_quick_goal():
                moved.update(
                    await action(
                        session, "advance", first["revision"], "leave-goal", **quick
                    )
                )

            async with anyio.create_task_group() as group:
                group.start_soon(leave_quick_goal)
                await gate_entered.wait()
                with anyio.fail_after(5):
                    await action(session, "start", 0, "start", **prompt)
                    other = await session.call_tool("tutr_status", prompt)
                    assert other.structured_content == second
                finish_gate.set()
            await assert_tool_error(
                session,
                "skip",
                "stale_revision",
                expected_revision=first["revision"],
                request_key="stale",
                **quick,
            )
        async with client(tmp_path, accept, course=None) as session:
            assert (
                await action(
                    session, "advance", first["revision"], "leave-goal", **quick
                )
                == moved
            )
            assert (
                await action(
                    session, "advance", second["revision"] - 1, "enter-goal", **prompt
                )
                == second
            )
            assert [message.split(":", 1)[0] for message in prompts] == [
                "quickstart",
                "reusable-prompt",
                "quickstart",
            ]

    anyio.run(scenario)


def test_stdio_discovers_teaches_and_replays_without_duplicate_consent(tmp_path):
    install_course(COURSE, workspace=tmp_path)
    prompts = []

    async def accept(_context, params):
        assert isinstance(params, types.ElicitRequestFormParams)
        assert params.requested_schema["properties"]["confirmed"]["type"] == "boolean"
        prompts.append(params.message)
        return types.ElicitResult(action="accept", content={"confirmed": True})

    async def scenario():
        async with client(tmp_path, accept) as session:
            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            assert {"tutr_status", "tutr_start", "tutr_advance"} <= names
            assert (
                not {"tutr_explain_back", "tutr_answer_call", "tutr_run_check"} & names
            )
            assert {
                item.uri_template
                for item in (await session.list_resource_templates()).resource_templates
            } == {RESOURCE}
            current = await goal(session)
            assert current["position"] == {"lesson": "intro", "step": "goal"}
            resource = (
                await session.read_resource(RESOURCE.format(course="quickstart"))
            ).contents[0]
            assert isinstance(resource, types.TextResourceContents)
            assert (
                json.loads(resource.text)["Goal"]
                == "You can say what an agent tool is."
            )
            assert "rubric" not in resource.text
            before = current["revision"]
            moved = await action(session, "advance", before, "leave-goal")
            stale = await session.call_tool(
                "tutr_skip", {"expected_revision": before, "request_key": "old"}
            )
            assert stale.is_error and "stale_revision" in str(stale.content)
            assert len(prompts) == 2  # project choice and leaving goal
        async with client(tmp_path, accept) as session:
            status = await session.call_tool("tutr_status")
            assert status.structured_content == moved
            assert await action(session, "advance", before, "leave-goal") == moved
            assert len(prompts) == 2

    anyio.run(scenario)


def test_stdio_elicits_consent_for_each_help_kind(tmp_path):
    install_course(REUSABLE_PROMPT, workspace=tmp_path)
    prompts = []

    async def accept(_context, params):
        prompts.append(params.message)
        return types.ElicitResult(action="accept", content={"confirmed": True})

    async def scenario():
        async with client(tmp_path, accept, course="reusable-prompt") as session:
            current = await goal(session)
            skipped = await action(session, "skip", current["revision"], "skip-choose")
            current = await action(
                session, "advance", skipped["revision"], "enter-write"
            )
            assert current["position"] == {"lesson": "write", "step": "goal"}
            prompts.clear()
            for level in range(1, 6):
                revision = current["revision"]
                current = await action(
                    session, "request_hint", revision, f"help-{level}", level=level
                )
                assert current["revision"] == revision + 1
                if level == 1:
                    resource = (
                        await session.read_resource(
                            RESOURCE.format(course="reusable-prompt")
                        )
                    ).contents[0]
                    assert isinstance(resource, types.TextResourceContents)
                    assert json.loads(resource.text)["hint"] == (
                        "Start from the last time you did this task by hand. "
                        "Write down what you asked for."
                    )
            assert prompts == [
                "reusable-prompt: Would you like the next hint?",
                "reusable-prompt: Would you like the next hint?",
                "reusable-prompt: Would you like the next hint?",
                "reusable-prompt: Would you like to go over this lesson again?",
                "reusable-prompt: Would you like a worked example?",
            ]

    anyio.run(scenario)


def test_stdio_advance_copies_lesson_starters_without_overwriting_on_retry(tmp_path):
    install_course(REUSABLE_PROMPT, workspace=tmp_path)
    prompt = tmp_path / "prompt.md"

    async def accept(_context, _params):
        return types.ElicitResult(action="accept", content={"confirmed": True})

    async def scenario():
        async with client(tmp_path, accept, course="reusable-prompt") as session:
            current = await goal(session)
            skipped = await action(session, "skip", current["revision"], "skip-choose")
            revision = skipped["revision"]
            assert not prompt.exists()
            entered = await action(session, "advance", revision, "enter-write")
            assert entered["position"] == {"lesson": "write", "step": "goal"}
            assert (
                prompt.read_bytes()
                == (REUSABLE_PROMPT / "write/starter/prompt.md").read_bytes()
            )
            prompt.write_text("My prompt", encoding="utf-8")
            assert await action(session, "advance", revision, "enter-write") == entered
            assert prompt.read_text(encoding="utf-8") == "My prompt"

    anyio.run(scenario)


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (None, "unsupported_capability"),
        (types.ElicitResult(action="decline"), "invalid_action"),
        (types.ElicitResult(action="cancel"), "invalid_action"),
        (
            types.ElicitResult(action="accept", content={"confirmed": False}),
            "invalid_action",
        ),
        (types.ElicitResult(action="accept", content={}), "invalid_action"),
        (
            types.ElicitResult(action="accept", content={"confirmed": "true"}),
            "invalid_action",
        ),
    ],
)
def test_stdio_project_gate_refuses_without_explicit_affirmative_form(
    tmp_path, response, code
):
    install_course(COURSE, workspace=tmp_path)
    prompts = []

    async def elicit(_context, params):
        prompts.append(params.message)
        return response

    async def scenario():
        async with client(
            tmp_path, elicit if response is not None else None
        ) as session:
            started = await action(session, "start", 0, "start")
            denied = await session.call_tool(
                "tutr_choose_project",
                {
                    "expected_revision": started["revision"],
                    "request_key": "refused",
                    "choice": "own",
                    "confirmed_by": "learner",
                },
            )
            assert denied.is_error and code in str(denied.content)
            status = await session.call_tool("tutr_status")
            assert status.structured_content == started
        assert len(prompts) == (response is not None)

    anyio.run(scenario)
