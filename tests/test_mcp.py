import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client, types

from tutr.cli import main
from tutr.course import install_course

COURSE = Path(__file__).parent / "fixtures/tutr/quickstart"
REUSABLE_PROMPT = Path(__file__).parents[1] / "examples/reusable-prompt"
RESOURCE = "tutr://session/lesson"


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
            "--course",
            course,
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


async def goal(session):
    started = await action(session, "start", 0, "start")
    assert started["legal_actions"] == ["tutr_choose_project"]
    chosen = await action(
        session, "choose_project", started["revision"], "choose-project", choice="own"
    )
    return await action(session, "advance", chosen["revision"], "enter-goal")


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
                str(item.uri) for item in (await session.list_resources()).resources
            } == {str(RESOURCE)}
            current = await goal(session)
            assert current["position"] == {"lesson": "intro", "step": "goal"}
            resource = (await session.read_resource(RESOURCE)).contents[0]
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
                    resource = (await session.read_resource(RESOURCE)).contents[0]
                    assert isinstance(resource, types.TextResourceContents)
                    assert json.loads(resource.text)["hint"] == (
                        "Start from the last time you did this task by hand. "
                        "Write down what you asked for."
                    )
            assert prompts == [
                "Would you like the next hint?",
                "Would you like the next hint?",
                "Would you like the next hint?",
                "Would you like to go over this lesson again?",
                "Would you like a worked example?",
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
