"""The learner command line that an agent drives to teach an installed course.

Each command writes one JSON envelope to standard output with ``--json`` and
human text to standard error. Importing this package loads nothing else, so the
top-level shell can check a command name cheaply before dispatching.
"""

COMMANDS = frozenset(
    {
        "course",
        "install",
        "list",
        "start",
        "next",
        "resume",
        "progress",
        "advance",
        "check",
    }
)
