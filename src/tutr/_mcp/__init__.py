"""CLI entry point for the optional MCP server."""

import argparse
import sys
from collections.abc import Sequence
from importlib.util import find_spec
from pathlib import Path

from tutr.course import CourseError


def run_mcp(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="tutr mcp")
    commands = parser.add_subparsers(required=True)
    serve = commands.add_parser(
        "serve", help="Serve installed workspace courses over stdio."
    )
    serve.add_argument("--workspace", type=Path, required=True)
    serve.add_argument("--course", help="Pin the server to one installed course.")
    serve.add_argument(
        "--project-destination", help="Project path inside the workspace."
    )
    options = parser.parse_args(arguments)
    if find_spec("mcp") is None:
        print("Install 'tutr-dev[mcp]' to use the MCP server.", file=sys.stderr)
        return 2
    from tutr._mcp.server import create_server

    try:
        server = create_server(
            options.workspace, options.course, destination=options.project_destination
        )
    except CourseError as error:
        print(
            f"Cannot open the workspace or pinned course: {error.code}", file=sys.stderr
        )
        return 2
    server.run(transport="stdio")
    return 0
