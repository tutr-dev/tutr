"""Present help and version, and dispatch the describe and learner commands."""

import argparse
import json
import sys
from collections.abc import Sequence
from importlib.resources import files

from tutr import __version__
from tutr._cli import COMMANDS


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI shell, displaying help when no arguments are supplied."""
    description = files("tutr").joinpath("resources", "cli-help.txt").read_text()
    parser = argparse.ArgumentParser(
        prog="tutr",
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=__version__)
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments and arguments[0] == "mcp":
        from tutr._mcp import run_mcp

        return run_mcp(arguments[1:])
    if arguments and arguments[0] in COMMANDS:
        from tutr._cli.commands import run

        return run(arguments)
    if arguments and arguments[0] == "describe":
        from tutr._course.describe import describe
        from tutr.course import CourseError, open_course

        adapter = argparse.ArgumentParser(prog="tutr describe")
        adapter.add_argument("course")
        supplied = adapter.parse_args(arguments[1:])
        try:
            result = describe(open_course(supplied.course))
        except CourseError as error:
            result = {"valid": False, "errors": [item.code for item in error.findings]}
        print(json.dumps(result))
        return 0
    if not arguments:
        parser.print_help()
        return 0
    parser.parse_args(arguments)
    return 0
