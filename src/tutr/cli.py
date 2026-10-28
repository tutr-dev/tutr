"""Present the installed foundation's help and version."""

import argparse
import sys
from collections.abc import Sequence
from importlib.resources import files

from tutr import __version__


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
    if not arguments:
        parser.print_help()
        return 0
    parser.parse_args(arguments)
    return 0
