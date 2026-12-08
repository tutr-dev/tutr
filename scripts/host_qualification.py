"""Prepare, exercise or validate a synthetic Tutr host qualification run."""

import argparse
import json
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from tutr import __version__
from tutr.course import CourseError, install_course

DATA = Path(__file__).resolve().with_name("host_qualification")
COURSE = DATA / "host-qualification"


class QualificationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise QualificationError(message)


def prepare(workspace):
    workspace.mkdir()
    install_course(COURSE, workspace=workspace)


def validate(record):
    schema = json.loads((DATA / "transcript.schema.json").read_text(encoding="utf-8"))
    require(
        Draft202012Validator(schema).is_valid(record),
        "Invalid transcript: does not match the qualification schema.",
    )


def passed(*events):
    return {"status": "pass", "events": list(events)}


async def reference_trace(workspace):
    import anyio
    from mcp import ClientSession, StdioServerParameters, stdio_client, types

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
            COURSE.name,
        ],
    )
    choices = iter((False, True, True))
    received = []

    async def elicit(_context, params):
        require(
            isinstance(params, types.ElicitRequestFormParams), "Expected a form gate."
        )
        approved = next(choices, None)
        received.append(approved)
        if approved is None:
            return types.ElicitResult(action="cancel")
        if not approved:
            return types.ElicitResult(action="decline")
        return types.ElicitResult(action="accept", content={"confirmed": True})

    with anyio.fail_after(20):
        async with stdio_client(process) as (read, write):
            async with ClientSession(
                read, write, elicitation_callback=elicit
            ) as session:
                initialized = await session.initialize()
                refused, goal, review = await gate_and_refusal(session)
                require(
                    received == [False, True, True], "Unexpected elicitation sequence."
                )
        async with stdio_client(process) as (read, write):
            async with ClientSession(
                read, write, elicitation_callback=elicit
            ) as session:
                await session.initialize()
                resumed, replayed = await restart_and_retry(session, goal, review)
                require(received == [False, True, True], "Replay elicited again.")
    return initialized.protocol_version, {
        "gate": passed(
            {"event": "gate_approved"},
            {
                "event": "state_observed",
                "revision": review["revision"],
                "step": "review",
            },
        ),
        "refusal": passed(
            {"event": "gate_declined"},
            {"event": "action_refused", "revision": refused["revision"]},
        ),
        "edit-lock": {"status": "unverified", "events": []},
        "restart-resume": passed(
            {"event": "server_restarted"},
            {
                "event": "state_observed",
                "revision": resumed["revision"],
                "step": "review",
            },
        ),
        "idempotent-retry": passed(
            {"event": "action_replayed", "revision": replayed["revision"]},
            {"event": "no_additional_gate"},
        ),
    }


async def call(session, name, revision, key, **arguments):
    return await session.call_tool(
        "tutr_" + name, {"expected_revision": revision, "request_key": key, **arguments}
    )


def result_state(result):
    require(
        not result.is_error and result.structured_content is not None, "Action failed."
    )
    return result.structured_content


async def gate_and_refusal(session):
    started = result_state(await call(session, "start", 0, "start"))
    revision = started["revision"]
    denied = await call(session, "choose_project", revision, "declined", choice="own")
    require(
        denied.is_error and "invalid_action" in str(denied.content),
        "Gate did not refuse.",
    )
    refused = result_state(await session.call_tool("tutr_status"))
    require(refused == started, "A refused action changed the session.")
    chosen = result_state(
        await call(session, "choose_project", revision, "approve", choice="own")
    )
    goal = result_state(
        await call(session, "advance", chosen["revision"], "enter-goal")
    )
    require(
        goal["position"] == {"lesson": "finish", "step": "goal"}, "Goal not reached."
    )
    review = result_state(
        await call(session, "advance", goal["revision"], "leave-goal")
    )
    require(
        review["position"] == {"lesson": "finish", "step": "review"}
        and review["revision"] > goal["revision"],
        "Accepted consent did not advance the session.",
    )
    return refused, goal, review


async def restart_and_retry(session, goal, review):
    resumed = result_state(await session.call_tool("tutr_status"))
    require(resumed == review, "Restart did not restore the committed state.")
    replayed = result_state(
        await call(session, "advance", goal["revision"], "leave-goal")
    )
    require(replayed == review, "Retry did not return the original outcome.")
    require(
        result_state(await session.call_tool("tutr_status")) == review,
        "A retry changed committed state.",
    )
    return resumed, replayed


def smoke(commit, output):
    import anyio

    with TemporaryDirectory(prefix="tutr-qualification-") as directory:
        workspace = Path(directory) / "workspace"
        prepare(workspace)
        protocol, cases = anyio.run(reference_trace, workspace)
    sdk_version = version("mcp")
    record = {
        "schema_version": 1,
        "course": COURSE.name,
        "host": {"kind": "reference", "name": "mcp-python-sdk", "version": sdk_version},
        "adapter": {"name": "tutr-mcp", "version": __version__, "transport": "stdio"},
        "tutr": {"version": __version__, "commit": commit},
        "capabilities": {"form_elicitation": True, "assessment_edit_lock": False},
        "protocol_version": protocol,
        "cases": cases,
    }
    validate(record)
    with output.open("x", encoding="utf-8") as file:
        json.dump(record, file, indent=2)
        file.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("workspace", type=Path)
    run = commands.add_parser("smoke")
    run.add_argument(
        "--commit", required=True, help="Full Git commit of the Tutr build."
    )
    run.add_argument("--output", required=True, type=Path)
    commands.add_parser("validate").add_argument("transcript", type=Path)
    options = parser.parse_args(argv)
    try:
        if options.command == "prepare":
            prepare(options.workspace)
        elif options.command == "smoke":
            smoke(options.commit, options.output)
            print("Reference smoke: 4 passed; explain-back edit lock unverified.")
        else:
            validate(json.loads(options.transcript.read_text(encoding="utf-8")))
            print("Transcript matches the qualification schema.")
    except (
        CourseError,
        OSError,
        ValueError,
        ModuleNotFoundError,
        QualificationError,
        ExceptionGroup,
    ) as error:
        message = (
            str(error)
            if isinstance(error, QualificationError)
            else type(error).__name__
        )
        parser.exit(2, f"{message}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
