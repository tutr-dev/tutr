"""The installed console script and module expose the same CLI shell."""


def test_help(consumers):
    consumer = consumers("wheel", "cli help mismatch")
    console = consumer.run(consumer.console, "--help")
    module = consumer.run(consumer.python, "-I", "-m", "tutr", "--help")
    empty = consumer.run(consumer.console)
    empty_module = consumer.run(consumer.python, "-I", "-m", "tutr")
    assert console.returncode == module.returncode == empty.returncode == 0
    assert empty_module.returncode == 0
    assert console.stdout == module.stdout == empty.stdout == empty_module.stdout
    assert (
        "Tutr: turn the AI you already use into a one-to-one tutor for Agent Courses."
        in console.stdout
    )
    assert "--help" in console.stdout and "--version" in console.stdout
    assert console.stderr == module.stderr == empty.stderr == empty_module.stderr == ""
    for command in ([consumer.console], [consumer.python, "-I", "-m", "tutr"]):
        version = consumer.run(*command, "--version")
        assert (version.returncode, version.stdout, version.stderr) == (
            0,
            "1.0.0rc1\n",
            "",
        )
        unknown = consumer.run(*command, "not-a-command")
        assert (unknown.returncode, unknown.stdout, unknown.stderr) == (
            2,
            "",
            "usage: tutr [-h] [--version]\n"
            "tutr: error: unrecognized arguments: not-a-command\n",
        )
