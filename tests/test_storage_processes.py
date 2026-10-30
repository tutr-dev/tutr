"""Exercise writer contention and process death across real OS boundaries."""

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from tutr._storage import Admission, CourseStore
from tutr.course import HOST_ATTESTED_RC1, install_course, open_course

FIXTURE = (
    Path(__file__).parent / "fixtures/contracts/host-attested-rc1/examples/minimal"
)

WRITER = """
import json
import sys
import time
from pathlib import Path
from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_RC1, CourseError

workspace, name, ready, gate, key, operation, source = sys.argv[1:]
store = CourseStore.open(Path(workspace), name)
Path(ready).touch()
deadline = time.monotonic() + 20
while not Path(gate).exists():
    if time.monotonic() > deadline:
        raise TimeoutError('writer gate was not released')
    time.sleep(0.01)
try:
    if operation == 'start':
        result = store.start(expected_revision=0, request_key=key)
    elif operation == 'upgrade':
        result = store.upgrade(Path(source), context=HOST_ATTESTED_RC1,
                               expected_revision=1, request_key=key)
    else:
        result = store.append({'kind': 'lesson-started', 'lesson': 'finish'},
                              expected_revision=1, request_key=key)
    print(json.dumps({'revision': result.revision, 'event': result.event}))
except CourseError as error:
    print(json.dumps({'error': error.code}))
"""

CRASH_WRITER = """
import os
import sys
from pathlib import Path
from tutr._storage import Admission, CourseStore
from tutr.course import HOST_ATTESTED_RC1

workspace = Path(sys.argv[1])
cut = sys.argv[2]
operation, argument = sys.argv[3:]
store = CourseStore.open(workspace, 'minimal')
events = workspace / '.agents/records/minimal/events.jsonl'
record = events.with_name('record.json')
real_fsync, real_replace = os.fsync, os.replace

def fsync(descriptor):
    real_fsync(descriptor)
    if cut == 'event-fsync' and events.exists():
        actual, expected = os.fstat(descriptor), events.stat()
        if (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino):
            os._exit(91)

def replace(source, destination, *args, **kwargs):
    is_record = Path(destination) == record
    if is_record and cut == 'record-before-replace':
        os._exit(91)
    result = real_replace(source, destination, *args, **kwargs)
    if is_record and cut == 'record-after-replace':
        os._exit(91)
    return result

os.fsync, os.replace = fsync, replace
if operation == 'upgrade':
    store.upgrade(Path(argument), context=HOST_ATTESTED_RC1,
                  expected_revision=2, request_key='crashing-upgrade')
elif operation == 'explain':
    store.submit(Admission(argument), {'met': 2, 'of': 2}, request_key='judgement')
else:
    store.append({'kind': 'step-entered', 'lesson': 'finish', 'step': 'check'},
                 expected_revision=2, request_key='crashing-step')
raise AssertionError('requested crash cut was not reached')
"""


def installed(tmp_path, name="minimal"):
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    source = tmp_path / "sources" / name
    shutil.copytree(FIXTURE, source)
    course = source / "COURSE.md"
    course.write_text(course.read_text().replace("name: minimal", f"name: {name}"))
    install_course(source, workspace=workspace, context=HOST_ATTESTED_RC1)
    return workspace


def _spawn(script, *args):
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    return subprocess.Popen(
        [sys.executable, "-c", script, *map(str, args)],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


@contextmanager
def concurrent_writers(
    tmp_path, workspace, names, keys, operation="lesson", sources=None
):
    gate = tmp_path / "release"
    children = []
    try:
        for index, (name, key) in enumerate(zip(names, keys, strict=True)):
            ready = tmp_path / f"ready-{index}"
            source = sources[index] if sources is not None else "-"
            child = _spawn(WRITER, workspace, name, ready, gate, key, operation, source)
            children.append((child, ready))
        deadline = time.monotonic() + 20
        while not all(ready.exists() for _, ready in children):
            for child, _ in children:
                assert child.poll() is None, child.communicate()
            assert time.monotonic() < deadline, "writers did not reach the gate"
            time.sleep(0.01)
        gate.touch()
        yield [child for child, _ in children]
    finally:
        for child, _ in children:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=10)


def outcomes(children):
    results = []
    for child in children:
        stdout, stderr = child.communicate(timeout=30)
        assert child.returncode == 0, (stdout, stderr)
        results.append(json.loads(stdout))
    return results


def event_lines(workspace, name="minimal"):
    return (
        (workspace / f".agents/records/{name}/events.jsonl").read_bytes().splitlines()
    )


def crash_writer(workspace, cut, operation="step", argument="-"):
    child = _spawn(CRASH_WRITER, workspace, cut, operation, argument)
    try:
        stdout, stderr = child.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate(timeout=10)
        raise
    assert child.returncode == 91, (stdout, stderr)


def test_processes_with_one_expected_revision_commit_only_one_event(tmp_path):
    workspace = installed(tmp_path)
    CourseStore.open(workspace, "minimal").start(
        expected_revision=0, request_key="start"
    )
    with concurrent_writers(
        tmp_path, workspace, ["minimal", "minimal"], ["writer-one", "writer-two"]
    ) as children:
        results = outcomes(children)
    assert sorted(result.get("error", "committed") for result in results) == [
        "committed",
        "stale_revision",
    ]
    committed = next(result for result in results if "event" in result)
    assert committed["revision"] == 2
    lines = event_lines(workspace)
    assert len(lines) == 2
    assert json.loads(lines[1]) == committed["event"]
    reopened = CourseStore.open(workspace, "minimal").read()
    assert reopened.revision == 2
    assert reopened.record["position"] == {"lesson": "finish", "step": "goal"}


def test_processes_retrying_one_request_return_the_same_committed_event(tmp_path):
    workspace = installed(tmp_path)
    CourseStore.open(workspace, "minimal").start(
        expected_revision=0, request_key="start"
    )
    with concurrent_writers(
        tmp_path, workspace, ["minimal", "minimal"], ["same-request", "same-request"]
    ) as children:
        results = outcomes(children)
    assert results[0] == results[1]
    assert results[0]["revision"] == 2
    assert len(event_lines(workspace)) == 2


def test_different_course_processes_preserve_both_shared_lock_entries(tmp_path):
    workspace = installed(tmp_path)
    installed(tmp_path, "second-minimal")
    lock = workspace / ".agents/courses.lock"
    expected_lock = json.loads(lock.read_bytes())
    assert [entry["name"] for entry in expected_lock["courses"]] == [
        "minimal",
        "second-minimal",
    ]
    with concurrent_writers(
        tmp_path,
        workspace,
        ["minimal", "second-minimal"],
        ["start-minimal", "start-second"],
        operation="start",
    ) as children:
        results = outcomes(children)
    assert [result["revision"] for result in results] == [1, 1]
    assert json.loads(lock.read_bytes()) == expected_lock
    for entry in expected_lock["courses"]:
        name = entry["name"]
        view = CourseStore.open(workspace, name).read()
        assert view.revision == 1
        assert view.record["generation"] == 1
        assert view.record["course"] == name
        assert view.record["snapshot"] == entry["identity"]
        assert len(event_lines(workspace, name)) == 1


def test_different_course_upgrades_preserve_both_changed_shared_pins(tmp_path):
    workspace = installed(tmp_path)
    installed(tmp_path, "second-minimal")
    lock = workspace / ".agents/courses.lock"
    before = json.loads(lock.read_bytes())
    expected = json.loads(lock.read_bytes())
    sources = []
    for entry in expected["courses"]:
        name = entry["name"]
        CourseStore.open(workspace, name).start(
            expected_revision=0, request_key=f"start-{name}"
        )
        source = tmp_path / "upgrades" / name
        shutil.copytree(tmp_path / "sources" / name, source)
        metadata = source / "COURSE.md"
        metadata.write_text(
            metadata.read_text().replace("version: 1.0.0", "version: 1.1.0")
        )
        definition = open_course(source, context=HOST_ATTESTED_RC1)
        entry.update(identity=definition.identity, version="1.1.0")
        sources.append(source)
    with concurrent_writers(
        tmp_path,
        workspace,
        ["minimal", "second-minimal"],
        ["upgrade-minimal", "upgrade-second"],
        operation="upgrade",
        sources=sources,
    ) as children:
        results = outcomes(children)
    assert [result["revision"] for result in results] == [2, 2]
    assert json.loads(lock.read_bytes()) == expected
    for previous, current in zip(before["courses"], expected["courses"], strict=True):
        name = current["name"]
        view = CourseStore.open(workspace, name).read()
        assert view.revision == 2
        assert view.record["generation"] == 2
        assert view.record["version"] == "1.1.0"
        assert view.record["snapshot"] == current["identity"]
        assert len(view.record["history"]) == 1
        assert view.record["history"][0]["snapshot"] == previous["identity"]
        assert view.record["history"][0]["generation"] == 1
        assert len(event_lines(workspace, name)) == 2


@pytest.mark.parametrize(
    "cut", ["event-fsync", "record-before-replace", "record-after-replace"]
)
def test_process_death_after_event_commit_recovers_exactly_once(tmp_path, cut):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    before = store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    prior_lines = event_lines(workspace)
    crash_writer(workspace, cut)
    committed_lines = event_lines(workspace)
    assert committed_lines[:2] == prior_lines
    assert len(committed_lines) == 3
    committed = json.loads(committed_lines[2])
    assert committed["kind"] == "step-entered"
    assert committed["step"] == "check"
    projection = workspace / ".agents/records/minimal/record.json"
    if cut != "record-after-replace":
        assert json.loads(projection.read_bytes()) == before.record
    resumed = CourseStore.open(workspace, "minimal")
    view = resumed.read()
    assert view.revision == 3
    assert view.record["generation"] == 1
    assert view.record["position"] == {"lesson": "finish", "step": "check"}
    retry = resumed.append(
        {"kind": "step-entered", "lesson": "finish", "step": "check"},
        expected_revision=2,
        request_key="crashing-step",
    )
    assert retry.event == committed
    assert retry.revision == 3
    assert resumed.read().record == view.record
    assert event_lines(workspace) == committed_lines
    assert json.loads(projection.read_bytes()) == view.record


@pytest.mark.parametrize(
    "cut", ["event-fsync", "record-before-replace", "record-after-replace"]
)
def test_upgrade_process_death_recovers_pin_and_generation_once(tmp_path, cut):
    workspace = installed(tmp_path)
    editable = workspace / "learner.txt"
    editable.write_bytes(b"learner-owned bytes\n")
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    previous = store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    source = tmp_path / "upgrade" / "minimal"
    shutil.copytree(FIXTURE, source)
    metadata = source / "COURSE.md"
    metadata.write_text(
        metadata.read_text().replace("version: 1.0.0", "version: 1.1.0")
    )
    target_identity = open_course(source, context=HOST_ATTESTED_RC1).identity
    prior_lines = event_lines(workspace)
    crash_writer(workspace, cut, "upgrade", source)
    committed_lines = event_lines(workspace)
    assert committed_lines[:2] == prior_lines
    assert len(committed_lines) == 3
    committed = json.loads(committed_lines[2])
    assert committed["kind"] == "course-upgraded"
    assert committed["to"] == target_identity
    resumed = CourseStore.open(workspace, "minimal")
    view = resumed.read()
    assert view.revision == 3
    assert view.record["generation"] == 2
    assert view.record["snapshot"] == target_identity
    assert view.record["version"] == "1.1.0"
    assert view.record["position"] is None
    assert view.record["lessons"] == {}
    assert len(view.record["history"]) == 1
    assert view.record["history"][0]["snapshot"] == previous.record["snapshot"]
    assert view.record["history"][0]["position"] == previous.record["position"]
    lock = json.loads((workspace / ".agents/courses.lock").read_bytes())
    assert lock["courses"][0]["identity"] == target_identity
    assert lock["courses"][0]["version"] == "1.1.0"
    retry = resumed.upgrade(
        source,
        context=HOST_ATTESTED_RC1,
        expected_revision=2,
        request_key="crashing-upgrade",
    )
    assert retry.event == committed
    assert retry.revision == 3
    assert resumed.read().record == view.record
    assert event_lines(workspace) == committed_lines
    assert editable.read_bytes() == b"learner-owned bytes\n"


def test_admission_submit_process_death_replays_and_retries_one_attempt(tmp_path):
    workspace = installed(tmp_path)
    store = CourseStore.open(workspace, "minimal")
    store.start(expected_revision=0, request_key="start")
    store.append(
        {"kind": "lesson-started", "lesson": "finish"},
        expected_revision=1,
        request_key="lesson",
    )
    store.append(
        {"kind": "step-entered", "lesson": "finish", "step": "explain-back"},
        expected_revision=2,
        request_key="explain-step",
    )
    admission = store.admit(
        "explain", lesson="finish", target="explain-back", expected_revision=3
    )
    prior_lines = event_lines(workspace)
    crash_writer(workspace, "event-fsync", "explain", admission.occurrence)
    committed_lines = event_lines(workspace)
    assert committed_lines[:3] == prior_lines
    assert len(committed_lines) == 4
    committed = json.loads(committed_lines[3])
    assert committed["kind"] == "explain-judged"
    resumed = CourseStore.open(workspace, "minimal")
    view = resumed.resume()
    assert view.revision == 4
    assert view.record["lessons"]["finish"]["explain"] == {
        "met": 2,
        "of": 2,
        "passed": True,
    }
    retry = resumed.submit(
        Admission(admission.occurrence), {"met": 2, "of": 2}, request_key="judgement"
    )
    assert retry.event == committed
    assert retry.revision == 4
    assert resumed.read().record == view.record
    assert event_lines(workspace) == committed_lines
