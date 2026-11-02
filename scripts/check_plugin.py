"""Check that the Tutr plugin's manifests and marketplaces agree with the package.

Codex reads the Agent Plugins 1.0.0 manifest at plugins/tutr/plugin.json and
the marketplace at .agents/plugins/marketplace.json. Claude Code reads
plugins/tutr/.claude-plugin/plugin.json and .claude-plugin/marketplace.json.
Both manifests must name the plugin `tutr` at `tutr.__version__`, and both
marketplaces must list only that plugin, from its folder, as `tutr-dev`.

The root manifest is validated against the Agent Plugins 1.0.0 schema vendored
byte for byte from https://agent-plugins.org/schemas/1.0.0/plugin.schema.json,
because clients must never fetch a schema while loading a plugin.

Each failure is printed on its own line on stderr, and the exit code is 1.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from jsonschema import Draft202012Validator

from tutr import __version__

REPOSITORY = Path(__file__).resolve().parents[1]
SCHEMA = REPOSITORY / "tests/fixtures/agent-plugins/1.0.0/plugin.schema.json"
PLUGIN_NAME = "tutr"
PLUGIN_SOURCE = "./plugins/tutr"
MARKETPLACE_NAME = "tutr-dev"
ROOT_MANIFEST = "plugins/tutr/plugin.json"
CLAUDE_MANIFEST = "plugins/tutr/.claude-plugin/plugin.json"
MARKETPLACES = (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")
MISSING = object()


def load(root: Path, relative: str, failures: list[str]) -> object:
    """Read one JSON file, recording why it could not be read."""
    try:
        text = (root / relative).read_text(encoding="utf-8")
    except FileNotFoundError:
        failures.append(f"{relative}: missing")
        return MISSING
    except OSError as error:
        failures.append(f"{relative}: cannot be read ({error.strerror})")
        return MISSING
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        failures.append(f"{relative}: not valid JSON ({error})")
        return MISSING


def expect(
    relative: str, label: str, actual: object, wanted: str, failures: list[str]
) -> None:
    """Record a failure unless a field holds exactly the wanted value."""
    expected = f"expected {json.dumps(wanted)}"
    if actual is MISSING:
        failures.append(f"{relative}: {label} is missing, {expected}")
    elif actual != wanted:
        failures.append(f"{relative}: {label} is {json.dumps(actual)}, {expected}")


def check_schema(document: object, failures: list[str]) -> None:
    """Validate the root manifest against the vendored Agent Plugins schema."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    errors = Draft202012Validator(schema).iter_errors(document)
    for error in sorted(errors, key=lambda item: (item.json_path, item.message)):
        failures.append(
            f"{ROOT_MANIFEST}: does not match Agent Plugins 1.0.0 at "
            f"{error.json_path}: {error.message}"
        )


def check_manifest(relative: str, document: object, failures: list[str]) -> None:
    """Require a manifest to name the plugin at the package's version."""
    if not isinstance(document, dict):
        failures.append(f"{relative}: must hold a JSON object")
        return
    expect(relative, "name", document.get("name", MISSING), PLUGIN_NAME, failures)
    expect(relative, "version", document.get("version", MISSING), __version__, failures)


def check_marketplace(
    root: Path, relative: str, document: object, failures: list[str]
) -> None:
    """Require a marketplace to list only the plugin, from an existing folder."""
    if not isinstance(document, dict):
        failures.append(f"{relative}: must hold a JSON object")
        return
    name = document.get("name", MISSING)
    expect(relative, "marketplace name", name, MARKETPLACE_NAME, failures)
    plugins = document.get("plugins", MISSING)
    if not isinstance(plugins, list):
        failures.append(f"{relative}: plugins must be a list")
        return
    if len(plugins) != 1:
        failures.append(f"{relative}: lists {len(plugins)} plugins, expected one")
        return
    entry = plugins[0]
    if not isinstance(entry, dict):
        failures.append(f"{relative}: the plugin entry must be a JSON object")
        return
    expect(relative, "plugin name", entry.get("name", MISSING), PLUGIN_NAME, failures)
    source = entry.get("source", MISSING)
    expect(relative, "plugin source", source, PLUGIN_SOURCE, failures)
    if isinstance(source, str) and not (root / source).is_dir():
        quoted = json.dumps(source)
        failures.append(f"{relative}: plugin source {quoted} is not a folder")
    if "version" in entry:
        expect(relative, "plugin version", entry["version"], __version__, failures)


def check(root: Path) -> list[str]:
    """Return every failure found in the plugin files under one checkout."""
    failures: list[str] = []
    manifest = load(root, ROOT_MANIFEST, failures)
    if manifest is not MISSING:
        check_schema(manifest, failures)
        check_manifest(ROOT_MANIFEST, manifest, failures)
    claude = load(root, CLAUDE_MANIFEST, failures)
    if claude is not MISSING:
        check_manifest(CLAUDE_MANIFEST, claude, failures)
    for relative in MARKETPLACES:
        marketplace = load(root, relative, failures)
        if marketplace is not MISSING:
            check_marketplace(root, relative, marketplace, failures)
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=REPOSITORY,
        help="the checkout to check (default: this repository)",
    )
    arguments = parser.parse_args(argv)
    failures = check(arguments.root)
    for failure in failures:
        print(failure, file=sys.stderr)
    if failures:
        return 1
    print(f"Plugin manifests and marketplaces agree on tutr {__version__}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
