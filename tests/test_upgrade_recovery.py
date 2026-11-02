"""Public upgrade acceptance recovers from process death using journal authority."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_upgrade import PRIVATE_FILE, events, make_case, portable, record

from tutr.session import Session
from tutr.upgrade import AcceptUpgrade, UpgradeBase, UpgradeProject, UpgradeTarget

WRITER = r"""
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from test_upgrade import Host
from tutr.session import Session
from tutr.upgrade import AcceptUpgrade

workspace, source, plan_file, cut = map(str, sys.argv[1:])
workspace = Path(workspace)
host = Host()
session = Session.open(workspace, 'minimal', host.services())
preview = session.preview_upgrade(
    Path(source), expected_revision=session.view().revision
)
Path(plan_file).write_text(json.dumps({
    'base': asdict(preview.base), 'target': asdict(preview.target)
}))
events = workspace / '.agents/records/minimal/events.jsonl'
record = events.with_name('record.json')
lock = workspace / '.agents/courses.lock'
portable = workspace / '.agents/courses/minimal/progress.json'
project_portable = workspace / 'my project/.agents/courses/minimal/progress.json'
real_fsync, real_replace = os.fsync, os.replace

def fsync(descriptor):
    real_fsync(descriptor)
    if cut == 'event-fsync' and events.exists():
        actual, expected = os.fstat(descriptor), events.stat()
        if (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino):
            os._exit(91)

def matches_destination(destination, expected, parent_descriptor):
    if expected is None:
        return False
    if destination.is_absolute():
        return destination == expected
    if destination != Path(expected.name) or type(parent_descriptor) is not int:
        return False
    actual = os.fstat(parent_descriptor)
    parent = expected.parent.stat()
    return (actual.st_dev, actual.st_ino) == (parent.st_dev, parent.st_ino)

def replace(source, destination, *args, **kwargs):
    destination = Path(destination)
    if cut == 'record-before-replace' and destination == record:
        os._exit(91)
    result = real_replace(source, destination, *args, **kwargs)
    match = {
        'lock-after-replace': lock,
        'record-after-replace': record,
        'portable-after-replace': portable,
        'project-portable-after-replace': project_portable,
    }.get(cut)
    if matches_destination(destination, match, kwargs.get('dst_dir_fd')):
        os._exit(91)
    return result

os.fsync, os.replace = fsync, replace
session.apply(
    AcceptUpgrade(preview.base, preview.target),
    expected_revision=preview.base.revision, request_key='crashing-public-upgrade'
)
raise AssertionError('Requested public upgrade crash cut was not reached')
"""


@pytest.mark.parametrize(
    "cut",
    [
        "event-fsync",
        "lock-after-replace",
        "record-before-replace",
        "record-after-replace",
        "portable-after-replace",
        "project-portable-after-replace",
    ],
)
def test_public_upgrade_process_death_recovers_one_generation_and_both_projections(
    tmp_path, cut
):
    case = make_case(tmp_path, copied=True)
    previous = record(case.workspace)
    prior_events = events(case.workspace)
    plan_file = tmp_path / "bounded-upgrade-plan.json"
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            WRITER,
            str(case.workspace),
            str(case.target),
            str(plan_file),
            cut,
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert child.returncode == 91, (child.stdout, child.stderr)
    committed = events(case.workspace)
    assert committed[:-1] == prior_events
    assert committed[-1]["kind"] == "course-upgraded"
    plan = json.loads(plan_file.read_text())
    project = UpgradeProject(**plan["base"].pop("project"))
    base = UpgradeBase(**plan["base"], project=project)
    target = UpgradeTarget(**plan["target"])
    shutil.rmtree(case.target)
    resumed = Session.open(case.workspace, "minimal")
    view = resumed.view()
    assert view.snapshot == target.snapshot
    assert view.generation == 2
    assert view.position is None
    assert view.progress.objectives == ()
    assert view.revision == len(committed)
    current = record(case.workspace)
    assert current["history"][0]["snapshot"] == previous["snapshot"]
    assert current["history"][0]["generation"] == 1
    assert current["history"][0]["profile"] == "host-attested"
    assert current["project"] == previous["project"]
    assert len(current["history"]) == 1
    lock = json.loads((case.workspace / ".agents/courses.lock").read_text())
    assert lock["courses"][0]["identity"] == target.snapshot
    workspace_progress = portable(case.workspace)
    project_progress = (
        case.project / ".agents/courses/minimal/progress.json"
    ).read_bytes()
    assert project_progress == workspace_progress
    assert json.loads(workspace_progress)["course"] == {
        "name": "minimal",
        "version": "2.0.0",
    }
    retried = resumed.apply(
        AcceptUpgrade(base, target),
        expected_revision=base.revision,
        request_key="crashing-public-upgrade",
    )
    assert retried.revision == view.revision
    assert retried.snapshot == target.snapshot
    assert retried.generation == 2
    assert events(case.workspace) == committed
    assert portable(case.workspace) == workspace_progress
    assert (case.project / "artifact.txt").read_bytes() == PRIVATE_FILE
    assert (case.project / "extra.txt").read_bytes() == b"another learner file\n"
