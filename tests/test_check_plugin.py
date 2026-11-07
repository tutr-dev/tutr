"""Check the plugin manifests and marketplaces with the release checker."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import tutr

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_plugin.py"
ROOT_MANIFEST = Path("plugins/tutr/plugin.json")
CLAUDE_MANIFEST = Path("plugins/tutr/.claude-plugin/plugin.json")
CLAUDE_MARKETPLACE = Path(".claude-plugin/marketplace.json")
CODEX_MARKETPLACE = Path(".agents/plugins/marketplace.json")
VERSION = json.dumps(tutr.__version__)


def check(*args):
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def copy_plugin(tmp_path):
    """Copy the plugin and both marketplaces into a fresh checkout-shaped folder."""
    root = tmp_path / "checkout"
    for path in (ROOT_MANIFEST.parent, CLAUDE_MARKETPLACE, CODEX_MARKETPLACE):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / path).is_dir():
            shutil.copytree(ROOT / path, target)
        else:
            shutil.copyfile(ROOT / path, target)
    return root


def edit(root, path, change):
    document = json.loads((root / path).read_text())
    change(document)
    (root / path).write_text(json.dumps(document))


def test_check_plugin_rejects_mismatch_and_accepts_real(tmp_path):
    real = check()
    assert real.returncode == 0, real.stderr
    assert real.stderr == ""

    mismatched = copy_plugin(tmp_path)
    edit(mismatched, ROOT_MANIFEST, lambda manifest: manifest.update(version="9.9.9"))

    result = check("--root", str(mismatched))

    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f'plugins/tutr/plugin.json: version is "9.9.9", expected {VERSION}',
    ]


def test_check_plugin_reports_every_failure(tmp_path):
    root = copy_plugin(tmp_path)
    edit(root, ROOT_MANIFEST, lambda manifest: manifest.update(skills="./skills"))
    edit(root, CLAUDE_MANIFEST, lambda manifest: manifest.update(name="tutor"))
    edit(root, CODEX_MARKETPLACE, lambda market: market.update(name="tutr"))
    edit(
        root,
        CLAUDE_MARKETPLACE,
        lambda market: market["plugins"][0].update(source="./plugins/missing"),
    )

    result = check("--root", str(root))

    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "plugins/tutr/plugin.json: does not match Agent Plugins 1.0.0 at $: "
        "Additional properties are not allowed ('skills' was unexpected)",
        'plugins/tutr/.claude-plugin/plugin.json: name is "tutor", expected "tutr"',
        '.claude-plugin/marketplace.json: plugin source is "./plugins/missing", '
        'expected "./plugins/tutr"',
        '.claude-plugin/marketplace.json: plugin source "./plugins/missing" '
        "is not a folder",
        '.agents/plugins/marketplace.json: marketplace name is "tutr", '
        'expected "tutr-dev"',
    ]
