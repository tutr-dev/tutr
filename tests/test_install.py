"""Install and prepare through the public SDK without running authored code."""

import json
import shutil
import subprocess
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tutr.cli import main
from tutr.course import (
    CourseError,
    install_course,
    open_course,
    open_installed_course,
    prepare_lesson,
    prepare_project,
)

FIXTURE = Path(__file__).parent / "fixtures/tutr/starter-extension"


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source" / "starter-extension"
    shutil.copytree(FIXTURE, path)
    return path


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "workspace"
    path.mkdir()
    return path


@contextmanager
def fails(code, finding):
    with pytest.raises(CourseError) as caught:
        yield caught
    assert caught.value.code == code
    assert [item.code for item in caught.value.findings] == [finding]


def test_local_pin_retains_bytes_and_context(source, workspace):
    (source / "empty").mkdir()
    (source / "alias").symlink_to("assets/starter/agent.py")
    installed = install_course(source, workspace=workspace)
    name = "starter-extension"
    assert installed.snapshot == (
        workspace / ".agents/course-snapshots" / installed.course.identity[7:] / name
    )
    assert (installed.snapshot / "empty").is_dir()
    assert (installed.snapshot / "alias").readlink() == Path("assets/starter/agent.py")
    lock = json.loads((workspace / ".agents/courses.lock").read_text())
    assert lock == {
        "format": 1,
        "courses": [
            {
                "name": name,
                "version": "1.0.0",
                "source": "local",
                "identity": installed.course.identity,
                "profile": "host-attested",
            }
        ],
    }
    (source / "assets/starter/agent.py").write_text("changed\n")
    reopened = open_installed_course(name, workspace=workspace)
    assert reopened.course.identity == installed.course.identity
    assert (reopened.snapshot / "assets/starter/agent.py").read_text() != "changed\n"
    with fails("pin_conflict", "req-course-pin"):
        install_course(source, workspace=workspace)
    assert json.loads((workspace / ".agents/courses.lock").read_text()) == lock


def test_cli_resumes_an_existing_pin_with_a_legacy_directory_link(
    source, workspace, monkeypatch, capsys
):
    from tutr._course import install
    from tutr._course.reader import read_entries

    manifest = source / "COURSE.md"
    manifest.write_text(manifest.read_text() + "\n[Project assets](assets/)\n")
    args = ["--workspace", str(workspace), "--json"]
    with monkeypatch.context() as legacy:
        legacy.setattr(
            install,
            "read_entries",
            lambda entries, name, **options: read_entries(
                entries, name, **{**options, "retained": True}
            ),
        )
        assert main(["start", str(source), *args]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["position"]["step"] == "goal"

    with fails("invalid_course", "req-course-links"):
        open_course(source)
    with fails("invalid_course", "req-course-links"):
        install_course(source, workspace=workspace)
    assert main(["start", source.name, *args]) == 0
    resumed = json.loads(capsys.readouterr().out)
    assert (resumed["position"], resumed["revision"]) == (
        first["position"],
        first["revision"],
    )


def test_explicit_choice_and_preflight_collision(source, workspace):
    installed = install_course(source, workspace=workspace)
    before = sorted(workspace.rglob("*"))
    with fails("choice_required", "req-project-choice"):
        prepare_project(installed)
    with fails("choice_required", "req-project-choice"):
        prepare_project(installed, choice="other")
    assert sorted(workspace.rglob("*")) == before
    project = prepare_project(installed, choice="own")
    (workspace / "plan").mkdir()
    (workspace / "plan/README.md").write_text("learner\n")
    with fails("copy_conflict", "req-starter-files"):
        prepare_lesson(installed, project, "make")
    assert (workspace / "plan/README.md").read_text() == "learner\n"
    (workspace / "plan/README.md").unlink()
    assert prepare_lesson(installed, project, "make") == ("plan/README.md",)
    assert prepare_lesson(installed, project, "intro") == ()


def test_starter_and_lesson_bases_are_distinct(source, workspace):
    installed = install_course(source, workspace=workspace)
    project = prepare_project(
        installed, choice="./assets/starter", destination="work/app"
    )
    assert project.kind == "local" and project.path == "work/app"
    assert (project.root / "agent.py").is_file()
    assert (project.root / "plan/README.md").read_bytes() == (
        installed.snapshot / "assets/starter/plan/README.md"
    ).read_bytes()
    with fails("copy_conflict", "req-starter-files"):
        prepare_lesson(installed, project, "make")
    with fails("copy_conflict", "req-project-source"):
        prepare_project(installed, choice="./assets/starter", destination="work/app")


def test_every_target_is_checked_before_writing(source, workspace):
    for name in ("a.txt", "z.txt"):
        (source / "make/starter" / name).write_text(name)
    installed = install_course(source, workspace=workspace)
    project = prepare_project(installed, choice="own")
    (workspace / "z.txt").write_text("existing")
    with fails("copy_conflict", "req-starter-files"):
        prepare_lesson(installed, project, "make")
    assert not (workspace / "a.txt").exists()
    assert (workspace / "z.txt").read_text() == "existing"


def test_destination_alias_escape_refuses_without_writes(source, workspace, tmp_path):
    installed = install_course(source, workspace=workspace)
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "plan").symlink_to(outside, target_is_directory=True)
    project = prepare_project(installed, choice="own")
    with fails("invalid_destination", "req-starter-files"):
        prepare_lesson(installed, project, "make")
    assert list(outside.iterdir()) == []


def test_tamper_and_missing_installation_context_refuse(source, workspace):
    installed = install_course(source, workspace=workspace)
    (installed.snapshot / "assets/starter/agent.py").write_text("tampered")
    with fails("pin_conflict", "req-course-pin"):
        open_installed_course("starter-extension", workspace=workspace)


def test_git_excludes_preserve_existing_entries(source, workspace):
    subprocess.run(["git", "init", "-q", workspace], check=True)
    exclude = workspace / ".git/info/exclude"
    exclude.write_text("# personal\nprivate.txt\n")
    install_course(source, workspace=workspace)
    before = exclude.read_bytes()
    install_course(source, workspace=workspace)
    assert exclude.read_bytes() == before
    assert before == (
        b"# personal\nprivate.txt\n.agents/records/\n.agents/course-snapshots/\n"
        b".agents/course-installations/\n.agents/courses.lock.mutex\n.agents/courses/\n"
    )


def test_invalid_credentials_and_fetch_failure_write_nothing(workspace):
    with fails("invalid_source", "req-source-reference"):
        install_course("git+https://user:secret@example.com/repo", workspace=workspace)
    assert list(workspace.iterdir()) == []


def test_local_project_materialises_contained_aliases(source, workspace):
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter", "project: ./example"
        )
    )
    local = source / "example"
    local.mkdir()
    (local / "README.md").write_text("one\ntwo\n")
    (local / "alias.md").symlink_to("README.md")
    (local / "empty").mkdir()
    installed = install_course(source, workspace=workspace)
    prepared = prepare_project(installed, destination="work/local")
    assert prepared.kind == "local" and prepared.source == "./example"
    assert prepared.commit is None and prepared.path == "work/local"
    assert (prepared.root / "alias.md").read_bytes() == b"one\ntwo\n"
    assert not (prepared.root / "alias.md").is_symlink()
    assert (prepared.root / "empty").is_dir()
    (prepared.root / "README.md").write_text("learner edits")
    with fails("copy_conflict", "req-project-source"):
        prepare_project(installed, destination="work/local")
    assert (prepared.root / "README.md").read_text() == "learner edits"


def test_missing_context_stops_before_authored_metadata(source, workspace):
    installed = install_course(source, workspace=workspace)
    context = next((workspace / ".agents/course-installations").rglob("*.json"))
    context.unlink()
    (installed.snapshot / "COURSE.md").write_text("invalid content")
    with fails("recovery_required", "req-record-replay-data"):
        open_installed_course("starter-extension", workspace=workspace)


def test_private_hardlink_alias_is_not_relabelled_during_install(source, workspace):
    import os

    private = source / "finish/tutor/rubric.md"
    target = source / "make/starter/private.md"
    os.link(private, target)
    with fails("invalid_course", "req-resource-roles"):
        install_course(source, workspace=workspace)
    assert list(workspace.iterdir()) == []


def make_git_remote(source, tmp_path, monkeypatch, *, project=False):
    """Use real Git objects locally; replace only the HTTPS transport in the test."""
    from tutr._course import sources

    remote = tmp_path / "remote"
    remote.mkdir()
    if project:
        shutil.copytree(source / "assets/starter", remote, dirs_exist_ok=True)
    else:
        shutil.copytree(source, remote / "starter-extension")
    subprocess.run(["git", "init", "-q", remote], check=True)
    subprocess.run(["git", "-C", remote, "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            remote,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    subprocess.run(["git", "-C", remote, "tag", "v1"], check=True)
    commit = subprocess.check_output(
        ["git", "-C", remote, "rev-parse", "HEAD"], text=True
    ).strip()
    original = sources.run_git
    calls = []

    def local_transport(args, cwd):
        calls.append(args)
        if args[0] in {"fetch", "ls-remote"}:
            args = [
                str(remote) if item.startswith("https://") else item for item in args
            ]
            # The production runner permits HTTPS only. This fixture substitutes
            # a local Git transport, while exercising fetch and object parsing.
            try:
                return subprocess.check_output(
                    ["git", *args], cwd=cwd, stderr=subprocess.PIPE
                )
            except subprocess.CalledProcessError:
                sources.error(
                    "source_unavailable", "req-source-fetch", "Fixture fetch failed."
                )
        return original(args, cwd)

    monkeypatch.setattr(sources, "run_git", local_transport)
    return remote, commit, calls


@pytest.fixture
def git_remote(source, tmp_path, monkeypatch):
    return make_git_remote(source, tmp_path, monkeypatch)


@pytest.fixture
def git_project_remote(source, tmp_path, monkeypatch):
    return make_git_remote(source, tmp_path, monkeypatch, project=True)


@pytest.mark.parametrize("by_name", [False, True])
def test_cli_install_by_url_or_registry_name(
    by_name, git_remote, workspace, tmp_path, monkeypatch, capsys
):
    remote, commit, _ = git_remote
    url = "https://example.invalid/courses.git#starter-extension"
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"starter": url}))
    monkeypatch.setenv("TUTR_COURSE_REGISTRY", str(registry))
    assert (
        main(
            [
                "install",
                "starter" if by_name else url,
                "--workspace",
                str(workspace),
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["course"] == "starter-extension"
    shutil.rmtree(remote)
    installed = open_installed_course("starter-extension", workspace=workspace)
    assert (installed.snapshot / "COURSE.md").is_file()
    lock = json.loads((workspace / ".agents/courses.lock").read_text())
    assert lock["courses"][0]["commit"] == commit
    assert lock["courses"][0]["source"] == "git+" + url


def test_cli_install_refuses_unknown_registry_name(workspace, monkeypatch, capsys):
    monkeypatch.delenv("TUTR_COURSE_REGISTRY", raising=False)
    assert main(["install", "missing", "--workspace", str(workspace), "--json"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["code"] == "invalid_source"
    assert "TUTR_COURSE_REGISTRY" in result["message"]
    assert list(workspace.iterdir()) == []


def test_cli_list_empty_workspace(workspace, monkeypatch, capsys):
    monkeypatch.chdir(workspace)
    assert main(["list", "--json"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["courses"] == []
    assert "No courses installed" in output.err
    assert not (workspace / ".agents").exists()


def test_cli_list_reports_installed_pins_offline(git_remote, workspace, capsys):
    remote, _, _ = git_remote
    url = "https://example.invalid/courses.git#starter-extension"
    assert main(["install", url, "--workspace", str(workspace)]) == 0
    shutil.rmtree(remote)
    local = install_course(FIXTURE.parent / "minimal", workspace=workspace)
    fetched = open_installed_course("starter-extension", workspace=workspace)
    expected = [
        {
            "name": installed.course.summary["name"],
            "version": installed.course.summary.get("version"),
            "identity": installed.course.identity,
            "source": pinned_source,
        }
        for installed, pinned_source in ((local, "local"), (fetched, "git+" + url))
    ]
    capsys.readouterr()
    assert main(["list", "--workspace", str(workspace), "--json"]) == 0
    output = capsys.readouterr()
    envelope = json.loads(output.out)
    schema = files("tutr").joinpath("resources", "tutr", "schemas", "cli.schema.json")
    Draft202012Validator(json.loads(schema.read_text())).validate(envelope)
    assert envelope["courses"] == expected
    assert "minimal" in output.err
    assert expected[1]["identity"] in output.err
    assert "git+" + url in output.err


def test_cli_start_local_path_matches_add_then_start(
    source, workspace, tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(source.parent)
    name = source.name
    path = f"./{name}"
    options = ["--workspace", str(workspace), "--json"]
    assert main(["start", path, *options]) == 0
    first = capsys.readouterr()
    started = json.loads(first.out)
    assert started["course"] == name
    assert started["position"] == {"lesson": "intro", "step": "goal"}
    assert started["content"]["Goal"] == "You can say what an agent tool is."
    assert started["content"]["Goal"] in first.err

    separate = tmp_path / "separate"
    separate.mkdir()
    separate_options = ["--workspace", str(separate), "--json"]
    assert main(["course", "add", path, *separate_options]) == 0
    capsys.readouterr()
    assert main(["start", name, *separate_options]) == 0
    assert capsys.readouterr() == first

    assert main(["start", path, *options]) == 0
    second = capsys.readouterr()
    resumed = json.loads(second.out)
    assert resumed["revision"] == started["revision"]
    assert resumed["position"] == started["position"]
    assert "Resuming" in second.err

    (source / "assets/starter/agent.py").write_text("changed\n")
    assert main(["start", path, *options]) == 3
    assert json.loads(capsys.readouterr().out)["code"] == "pin_conflict"
    assert main(["start", name, *options]) == 0
    assert capsys.readouterr() == second


def test_cli_start_names_the_workspace_searched(source, workspace, monkeypatch, capsys):
    install_course(source, workspace=workspace)
    other = workspace.parent / "other workspace"
    other.mkdir()
    monkeypatch.chdir(other)

    assert main(["start", source.name, "--json"]) == 3
    output = capsys.readouterr()
    refusal = json.loads(output.out)
    assert refusal["code"] == "invalid_source"
    assert str(other.resolve()) in refusal["message"]
    assert "tutr course add SOURCE --workspace DIR" in refusal["advice"]
    assert "rerun with `--workspace DIR`" in refusal["advice"]
    assert refusal["message"] in output.err
    assert refusal["advice"] in output.err

    assert main(["start", source.name, "--workspace", str(workspace), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["course"] == source.name


def test_sdk_names_resolved_empty_workspace(workspace, monkeypatch):
    monkeypatch.chdir(workspace.parent)

    with fails("invalid_source", "req-course-pin") as failure:
        open_installed_course("minimal", workspace=workspace.name)

    message = failure.value.findings[0].message
    assert str(workspace.resolve()) in message
    assert "Install it here or use the workspace where it was installed." in message


@pytest.mark.parametrize("nested_workspace", [False, True])
def test_cli_start_resumes_when_workspace_is_inside_source(
    source, nested_workspace, monkeypatch, capsys
):
    lesson = source / "intro" / "LESSON.md"
    lesson.write_text(
        lesson.read_text().replace(
            "stage: understand", "stage: understand\nstarter: ./starter"
        )
    )
    starter = lesson.parent / "starter"
    starter.mkdir()
    (starter / "welcome.txt").write_text("Welcome\n")
    workspace = source / "work" if nested_workspace else source
    workspace.mkdir(exist_ok=True)
    monkeypatch.chdir(source)
    command = ["start", ".", "--json"]
    if nested_workspace:
        command.extend(("--workspace", str(workspace)))

    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["position"] == {"lesson": "intro", "step": "goal"}
    assert (workspace / "welcome.txt").read_text() == "Welcome\n"
    assert main(command) == 0
    second = capsys.readouterr()
    assert "Resuming" in second.err
    assert json.loads(second.out)["revision"] == first["revision"]


def test_cli_start_accepts_trailing_slash(source, workspace, monkeypatch, capsys):
    monkeypatch.chdir(source.parent)
    command = ["start", f"./{source.name}/", "--workspace", str(workspace), "--json"]
    assert main(command) == 0
    assert json.loads(capsys.readouterr().out)["position"] == {
        "lesson": "intro",
        "step": "goal",
    }


@pytest.mark.parametrize(
    "reference",
    [
        "github.com/example/courses",
        "https://github.com/example/courses",
        "https://github.com/example/courses.git",
        "git+https://github.com/example/courses.git@v1",
        "gh:example/courses@v1",
    ],
)
def test_cli_start_from_github_resumes_offline(
    reference, git_remote, workspace, monkeypatch, capsys
):
    remote, commit, calls = git_remote
    monkeypatch.chdir(workspace)
    command = ["start", reference + "#starter-extension", "--json"]
    assert main(command) == 0
    first = capsys.readouterr()
    started = json.loads(first.out)
    assert started["course"] == "starter-extension"
    assert started["position"] == {"lesson": "intro", "step": "goal"}
    assert "You can say what an agent tool is." in first.err
    lock = json.loads((workspace / ".agents/courses.lock").read_text())
    assert lock["courses"][0]["commit"] == commit
    expected_url = (
        "https://github.com/example/courses.git"
        if ".git" in reference or reference.startswith("gh:")
        else "https://github.com/example/courses"
    )
    expected_ref = "refs/tags/v1" if "@v1" in reference else "HEAD"
    assert [
        "ls-remote",
        "--exit-code",
        "--",
        expected_url,
        expected_ref,
        f"{expected_ref}^{{}}",
    ] in calls

    shutil.rmtree(remote)
    calls.clear()
    assert main(command) == 0
    second = capsys.readouterr()
    resumed = json.loads(second.out)
    assert resumed["revision"] == started["revision"]
    assert resumed["position"] == started["position"]
    assert "Resuming starter-extension" in second.err
    assert calls == []


def test_cli_start_from_github_refuses_to_replace_a_pin(
    git_remote, workspace, monkeypatch, capsys
):
    remote, _, _ = git_remote
    monkeypatch.chdir(workspace)
    assert main(["start", "gh:example/courses@v1#starter-extension"]) == 0
    capsys.readouterr()
    lock = workspace / ".agents/courses.lock"
    before = lock.read_bytes()

    (remote / "starter-extension/assets/starter/agent.py").write_text("changed\n")
    subprocess.run(
        [
            "git",
            "-C",
            remote,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qam",
            "changed fixture",
        ],
        check=True,
    )
    assert main(["start", "gh:example/courses#starter-extension", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["code"] == "pin_conflict"
    assert lock.read_bytes() == before


def test_cli_start_distinguishes_first_fetch_from_pinned_project_failure(
    source, workspace, monkeypatch, capsys
):
    from tutr._course import sources

    original = subprocess.run

    def unavailable(args, **kwargs):
        if "ls-remote" in args or "fetch" in args:
            raise subprocess.CalledProcessError(128, args)
        return original(args, **kwargs)

    monkeypatch.setattr(sources.subprocess, "run", unavailable)
    monkeypatch.chdir(workspace)
    assert main(["start", "gh:example/courses#starter-extension", "--json"]) == 4
    unpinned = json.loads(capsys.readouterr().out)
    assert unpinned["code"] == "source_unavailable"
    assert unpinned["message"] == (
        "The Git source could not be fetched; check the URL and your access."
    )
    assert not (workspace / ".agents/courses.lock").exists()

    project = "git+https://github.com/example/project@" + "a" * 40
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter", f"project: {project}"
        )
    )
    install_course(source, workspace=workspace)
    assert main(["start", "starter-extension", "--json"]) == 4
    pinned = json.loads(capsys.readouterr().out)
    assert pinned["code"] == "source_unavailable"
    assert pinned["message"] == "The pinned Git source could not be read."


def test_cli_install_and_start_then_resume(git_remote, workspace, monkeypatch, capsys):
    remote, _, _ = git_remote
    monkeypatch.chdir(workspace)
    url = "https://example.invalid/courses.git#starter-extension"
    assert main(["install", url]) == 0
    capsys.readouterr()
    shutil.rmtree(remote)

    course = "starter-extension"
    assert main(["start", course]) == 0
    first = capsys.readouterr()
    assert first.out == ""
    assert "lesson intro, step goal" in first.err
    assert "You can say what an agent tool is." in first.err

    assert (
        main(
            [
                "advance",
                course,
                "advance",
                "--revision",
                "3",
                "--key",
                "next-step",
                "--confirmed-by",
                "learner",
                "--json",
            ]
        )
        == 0
    )
    advanced = json.loads(capsys.readouterr().out)
    assert advanced["position"] == {"lesson": "intro", "step": "calls"}
    assert main(["start", course, "--json"]) == 0
    resumed = capsys.readouterr()
    result = json.loads(resumed.out)
    assert result["position"] == advanced["position"]
    assert result["revision"] == advanced["revision"]
    assert "Resuming starter-extension" in resumed.err


@pytest.mark.parametrize("occupied", [False, True])
def test_cli_start_prepares_a_required_starter(
    occupied, source, workspace, monkeypatch, capsys
):
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter", "project: ./assets/starter"
        )
    )
    install_course(source, workspace=workspace)
    monkeypatch.chdir(workspace)
    default = workspace / "starter-extension-project"
    command = ["start", "starter-extension", "--json"]
    if occupied:
        default.mkdir()
        work = default / "agent.py"
        work.write_text("keep my work")
        assert main(command) == 3
        refused = json.loads(capsys.readouterr().out)
        assert refused["code"] == "copy_conflict"
        assert "--destination" in refused["advice"]
        command += [
            "--project",
            "./assets/starter",
            "--destination",
            "alternate-project",
            "--confirmed-by",
            "learner",
            "--key",
            "retry-start",
        ]
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["position"] == {
        "lesson": "intro",
        "step": "goal",
    }
    if occupied:
        assert work.read_text() == "keep my work"
        assert (workspace / "alternate-project/agent.py").is_file()
        assert main(command) == 0
        assert json.loads(capsys.readouterr().out)["revision"] == first["revision"]
    else:
        assert (default / "agent.py").is_file()


def test_git_course_records_one_commit_and_reuses_snapshot(git_remote, workspace):
    remote, commit, calls = git_remote
    reference = "gh:example/courses@v1#starter-extension"
    installed = install_course(reference, workspace=workspace)
    assert installed.commit == commit and installed.source == reference
    lock = json.loads((workspace / ".agents/courses.lock").read_text())
    assert lock["courses"][0]["commit"] == commit
    assert any(item[0] == "ls-remote" and "refs/tags/v1" in item for item in calls)
    calls.clear()
    (remote / "starter-extension/assets/starter/agent.py").write_text("moved source")
    again = install_course(reference, workspace=workspace)
    assert again == installed
    assert not any(item[0] == "fetch" for item in calls)


def test_git_fetch_failure_preserves_existing_pin(git_remote, source, workspace):
    install_course(source, workspace=workspace)
    before = (workspace / ".agents/courses.lock").read_bytes()
    with fails("source_unavailable", "req-source-fetch"):
        install_course(
            "gh:example/courses@missing#starter-extension", workspace=workspace
        )
    assert (workspace / ".agents/courses.lock").read_bytes() == before


def test_git_project_uses_pinned_repository(git_project_remote, source, workspace):
    _, commit, _ = git_project_remote
    reference = "git+https://example.com/project@v1"
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter", f"project: {reference}"
        )
    )
    installed = install_course(source, workspace=workspace)
    prepared = prepare_project(installed, destination="work/git")
    assert prepared.kind == "git" and prepared.commit == commit
    assert prepared.path == "."
    assert (prepared.root / "agent.py").is_file()
    checkout = workspace / "work/git"
    actual = subprocess.check_output(
        ["git", "-C", checkout, "rev-parse", "HEAD"],
        text=True,
    ).strip()
    assert actual == commit
    assert prepared.root == checkout
    assert (checkout / ".git").is_dir()
    assert not (checkout / ".git/hooks").exists()


@pytest.mark.parametrize("context_value", ["{}", '{"contract":"other"}', "malformed"])
def test_unsupported_context_is_an_exact_recoverable_finding(
    source, workspace, context_value
):
    installed = install_course(source, workspace=workspace)
    context = next((workspace / ".agents/course-installations").rglob("*.json"))
    context.write_text(context_value)
    with fails("recovery_required", "req-record-replay-data") as caught:
        open_installed_course("starter-extension", workspace=workspace)
    assert caught.value.findings[0].message == (
        f"unsupported retained Tutr context for {installed.course.identity}; "
        "supply the original installation context"
    )


@pytest.mark.parametrize("bad", ["./a//course", "./a/../course", "./a b", "./a@b"])
def test_malformed_local_selectors_fail_before_reading(workspace, bad):
    with fails("invalid_source", "req-source-reference"):
        install_course(bad, workspace=workspace)
    assert list(workspace.iterdir()) == []


def test_store_alias_is_refused_without_external_writes(source, workspace, tmp_path):
    outside = tmp_path / "outside-store"
    outside.mkdir()
    (workspace / ".agents").symlink_to(outside, target_is_directory=True)
    with fails("recovery_required", "req-install-store"):
        install_course(source, workspace=workspace)
    assert list(outside.iterdir()) == []


def test_collision_through_internal_destination_alias_is_preflighted(source, workspace):
    installed = install_course(source, workspace=workspace)
    (workspace / "real").mkdir()
    (workspace / "plan").symlink_to("real", target_is_directory=True)
    project = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, project, "make") == ("plan/README.md",)
    assert (workspace / "real/README.md").is_file()
    with fails("copy_conflict", "req-starter-files"):
        prepare_lesson(installed, project, "make")


def test_shipped_minimal_example_prepares_without_collisions(workspace):
    example = Path(__file__).parents[1] / "examples/minimal"
    installed = install_course(example, workspace=workspace)
    assert installed.course.context.profile == "host-attested"
    assert [item.id for item in installed.course.lessons] == ["intro", "make", "finish"]
    prepared = prepare_project(installed, choice="./starter", destination="my-project")
    assert (prepared.root / "README.md").is_file()
    assert not (prepared.root / "plan.md").exists()
    assert prepare_lesson(installed, prepared, "make") == ("plan.md",)
    assert (prepared.root / "plan.md").is_file()
    reopened = open_installed_course("minimal", workspace=workspace)
    assert reopened == installed
    assert (prepared.root / "README.md").read_bytes() == (
        installed.snapshot / "starter/README.md"
    ).read_bytes()
    assert (prepared.root / "plan.md").read_bytes() == (
        installed.snapshot / "make/starter/plan.md"
    ).read_bytes()


def test_concurrent_processes_preserve_both_course_pins(source, workspace, tmp_path):
    import sys

    second = tmp_path / "another-course"
    shutil.copytree(source, second)
    course_file = second / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "name: starter-extension", "name: another-course"
        )
    )
    script = (
        "import sys; from tutr.course import install_course; "
        "install_course(sys.argv[1], workspace=sys.argv[2])"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(item), str(workspace)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for item in (source, second)
    ]
    for process in processes:
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, (stdout, stderr)
    lock = json.loads((workspace / ".agents/courses.lock").read_text())
    assert [item["name"] for item in lock["courses"]] == [
        "another-course",
        "starter-extension",
    ]
    for name in ("another-course", "starter-extension"):
        assert (
            open_installed_course(name, workspace=workspace).course.summary["name"]
            == name
        )


@pytest.mark.parametrize("revision", ["", "full", "annotated"])
def test_git_default_commit_and_annotated_tag_resolve_once(
    git_remote, workspace, revision
):
    remote, commit, calls = git_remote
    if revision == "annotated":
        subprocess.run(
            [
                "git",
                "-C",
                remote,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "tag",
                "-am",
                "release",
                "release",
            ],
            check=True,
        )
        suffix = "@release"
    else:
        suffix = "@" + commit if revision else ""
    reference = "gh:example/courses" + suffix + "#starter-extension"
    installed = install_course(reference, workspace=workspace)
    assert installed.commit == commit
    if revision == "full":
        assert not any(item[0] == "ls-remote" for item in calls)
    else:
        selector = "HEAD" if not revision else "refs/tags/release"
        assert any(item[0] == "ls-remote" and selector in item for item in calls)
    fetch = next(item for item in calls if item[0] == "fetch")
    assert fetch[-1] == commit
    assert not (installed.snapshot / ".git").exists()


def test_git_timeout_is_bounded_and_does_not_write(workspace, monkeypatch):
    from tutr._course import sources

    def timeout(args, **kwargs):
        assert kwargs["timeout"] == 60
        assert kwargs["input"] == b""
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        assert kwargs["env"]["GIT_ASKPASS"] == "/usr/bin/false"
        assert "core.hooksPath=/dev/null" in args
        assert "protocol.allow=never" in args
        assert "core.fsmonitor=false" in args
        assert not kwargs.get("shell", False)
        raise subprocess.TimeoutExpired(args, 60)

    monkeypatch.setattr(sources.subprocess, "run", timeout)
    with fails("source_unavailable", "req-source-fetch"):
        install_course("gh:example/courses#starter-extension", workspace=workspace)
    assert list(workspace.iterdir()) == []


def test_upgrade_never_implicitly_changes_a_pin(source, workspace):
    install_course(source, workspace=workspace)
    lock_path = workspace / ".agents/courses.lock"
    before = lock_path.read_bytes()
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace("version: 1.0.0", "version: 2.0.0")
    )
    with fails("pin_conflict", "req-course-pin"):
        install_course(source, workspace=workspace)
    assert lock_path.read_bytes() == before
    assert (
        open_installed_course("starter-extension", workspace=workspace).course.summary[
            "version"
        ]
        == "1.0.0"
    )


def test_symlink_swap_after_preflight_cannot_escape(
    source, workspace, tmp_path, monkeypatch
):
    import os

    from tutr._course import copying

    installed = install_course(source, workspace=workspace)
    project = prepare_project(installed, choice="own")
    outside = tmp_path / "outside"
    outside.mkdir()
    real_open = os.open
    swapped = False

    def swapping_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        if path == "plan" and not swapped and (workspace / "plan").is_dir():
            swapped = True
            (workspace / "plan").rmdir()
            (workspace / "plan").symlink_to(outside, target_is_directory=True)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(copying.os, "open", swapping_open)
    with fails("copy_conflict", "req-starter-files"):
        prepare_lesson(installed, project, "make")
    assert list(outside.iterdir()) == []


def test_git_project_refuses_non_utf8_link_without_project_writes(
    git_project_remote, source, workspace
):
    remote, _, _ = git_project_remote
    blob = (
        subprocess.check_output(
            ["git", "-C", remote, "hash-object", "-w", "--stdin"], input=b"\xff"
        )
        .decode()
        .strip()
    )
    subprocess.run(
        [
            "git",
            "-C",
            remote,
            "update-index",
            "--add",
            "--cacheinfo",
            f"120000,{blob},alias",
        ],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            remote,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "invalid link",
        ],
        check=True,
    )
    commit = subprocess.check_output(
        ["git", "-C", remote, "rev-parse", "HEAD"],
        text=True,
    ).strip()
    reference = f"git+https://example.com/project@{commit}"
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter",
            f"project: {reference}",
        )
    )
    installed = install_course(source, workspace=workspace)
    with fails("invalid_course", "invalid-link"):
        prepare_project(installed, destination="work/git")
    assert not (workspace / "work").exists()


@pytest.mark.parametrize("folder", ["nested/work", "space [project]/work"])
def test_nested_workspace_snapshot_is_locally_excluded(source, workspace, folder):
    subprocess.run(["git", "init", "-q", workspace], check=True)
    exclude = workspace / ".git/info/exclude"
    exclude.write_text("# preserve\nprivate.txt\n")
    nested = workspace / folder
    nested.mkdir(parents=True)
    installed = install_course(source, workspace=nested)
    check = subprocess.run(
        [
            "git",
            "-C",
            workspace,
            "check-ignore",
            str(installed.snapshot / "COURSE.md"),
        ],
        capture_output=True,
        text=True,
    )
    assert check.returncode == 0, check.stderr
    assert exclude.read_text().startswith("# preserve\nprivate.txt\n")
    export_check = subprocess.run(
        [
            "git",
            "-C",
            workspace,
            "check-ignore",
            str(nested / ".agents/courses/course/progress.md"),
        ],
        capture_output=True,
        text=True,
    )
    assert export_check.returncode == 0, export_check.stderr
    lock_check = subprocess.run(
        [
            "git",
            "-C",
            workspace,
            "check-ignore",
            str(nested / ".agents/courses.lock"),
        ],
        capture_output=True,
    )
    assert lock_check.returncode == 1


def test_local_source_root_alias_copies_contained_files(source, workspace):
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter",
            "project: ./alias",
        )
    )
    (source / "example").mkdir()
    (source / "example/README.md").write_text("hello\n")
    (source / "alias").symlink_to("example", target_is_directory=True)
    installed = install_course(source, workspace=workspace)
    prepared = prepare_project(installed, destination="copy")
    assert (prepared.root / "README.md").read_bytes() == b"hello\n"
    assert prepared.source == "./alias"


def test_git_checkout_preserves_executable_files(git_project_remote, source, workspace):
    import os

    remote, _, _ = git_project_remote
    executable = remote / "run.sh"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    subprocess.run(["git", "-C", remote, "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            remote,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "executable",
        ],
        check=True,
    )
    commit = subprocess.check_output(
        ["git", "-C", remote, "rev-parse", "HEAD"],
        text=True,
    ).strip()
    reference = f"git+https://example.com/project@{commit}"
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter",
            f"project: {reference}",
        )
    )
    prepared = prepare_project(
        install_course(source, workspace=workspace), destination="checkout"
    )
    assert os.access(prepared.root / "run.sh", os.X_OK)
    status_result = subprocess.check_output(
        [
            "git",
            "-C",
            workspace / "checkout",
            "-c",
            "core.filemode=true",
            "status",
            "--porcelain",
        ],
        text=True,
    )
    assert status_result == ""


def test_execution_permission_survives_retention_and_lesson_copy(source, workspace):
    import os

    root_file = source / "assets/starter/root.sh"
    root_file.write_text("#!/bin/sh\nexit 0\n")
    root_file.chmod(0o755)
    lesson_file = source / "make/starter/lesson.sh"
    lesson_file.write_text("#!/bin/sh\nexit 0\n")
    lesson_file.chmod(0o755)
    installed = install_course(source, workspace=workspace)
    assert os.access(installed.snapshot / "assets/starter/root.sh", os.X_OK)
    root_file.chmod(0o644)
    lesson_file.chmod(0o644)
    assert open_course(source).identity == installed.course.identity
    prepared = prepare_project(installed, choice="./assets/starter", destination="copy")
    assert os.access(prepared.root / "root.sh", os.X_OK)
    (prepared.root / "plan/README.md").unlink()
    assert prepare_lesson(installed, prepared, "make") == (
        "lesson.sh",
        "plan/README.md",
    )
    assert os.access(prepared.root / "lesson.sh", os.X_OK)


def test_failed_publication_preserves_pins_and_existing_work(
    source, workspace, tmp_path, monkeypatch
):
    from tutr._course import install

    original = install_course(source, workspace=workspace)
    lock_path = workspace / ".agents/courses.lock"
    lock_before = lock_path.read_bytes()
    learner_file = workspace / "learner.txt"
    learner_file.write_text("keep my work\n")
    another = tmp_path / "another-course"
    shutil.copytree(source, another)
    course_file = another / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "name: starter-extension",
            "name: another-course",
        )
    )
    real_replace = install.os.replace

    def fail_lock_replace(source_path, destination_path):
        if destination_path == lock_path:
            raise OSError("injected publication failure")
        return real_replace(source_path, destination_path)

    monkeypatch.setattr(install.os, "replace", fail_lock_replace)
    with fails("recovery_required", "req-install-store"):
        install_course(another, workspace=workspace)
    assert lock_path.read_bytes() == lock_before
    assert learner_file.read_bytes() == b"keep my work\n"
    assert open_installed_course("starter-extension", workspace=workspace) == original
    orphaned = list((workspace / ".agents/course-snapshots").glob("*/another-course"))
    assert len(orphaned) == 1 and (orphaned[0] / "COURSE.md").is_file()
    with fails("recovery_required", "req-install-store"):
        install_course(another, workspace=workspace)
    assert lock_path.read_bytes() == lock_before


def test_lock_validation_precedes_retained_publication(source, workspace, monkeypatch):
    from jsonschema import ValidationError

    from tutr._course import install

    checked = []

    def reject_prospective_lock(value):
        checked.append(value)
        assert value["courses"][0]["name"] == "starter-extension"
        assert not (workspace / ".agents/course-snapshots").exists()
        assert not (workspace / ".agents/course-installations").exists()
        assert not (workspace / ".agents/courses.lock").exists()
        raise ValidationError("injected durable representation failure")

    monkeypatch.setattr(install, "validate_lock", reject_prospective_lock)
    with fails("recovery_required", "req-course-lock"):
        install_course(source, workspace=workspace)
    assert len(checked) == 1
    assert not (workspace / ".agents/course-snapshots").exists()
    assert not (workspace / ".agents/course-installations").exists()
    assert not (workspace / ".agents/courses.lock").exists()


def test_git_project_preflight_receives_complete_pin_before_editable_writes(
    git_project_remote, source, workspace
):
    from tutr._course.prepare import project

    _, commit, _ = git_project_remote
    reference = "git+https://example.com/project@v1"
    course_file = source / "COURSE.md"
    course_file.write_text(
        course_file.read_text().replace(
            "project:\n- own\n- ./assets/starter", f"project: {reference}"
        )
    )
    installed = install_course(source, workspace=workspace)
    checked = []

    def reject(prepared):
        checked.append(prepared)
        assert prepared.root == workspace / "work/project"
        assert prepared.kind == "git"
        assert prepared.path == "."
        assert prepared.source == reference
        assert prepared.commit == commit
        assert not (workspace / "work").exists()
        raise ValueError("journal cannot represent this project")

    with pytest.raises(ValueError, match="journal cannot represent"):
        project(installed, choice=None, destination="work/project", before_write=reject)
    assert len(checked) == 1
    assert not (workspace / "work").exists()
