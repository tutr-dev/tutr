"""Prepare lesson starters for local hosts without overwriting learner files."""

from pathlib import Path

from tutr._engine.models import SessionView
from tutr._storage import CourseStore
from tutr.course import (
    CourseError,
    PreparedProject,
    open_installed_course,
    prepare_lesson,
)


def prepare_lesson_entry(
    course: str, workspace: str | Path, view: SessionView
) -> tuple[tuple[str, ...], str | None]:
    """Copy starters at the goal; return any warning after a committed entry."""
    if view.position is None or view.position.step != "goal":
        return (), None
    installed = open_installed_course(course, workspace=workspace)
    lesson = next(
        (item for item in installed.course.lessons if item.id == view.position.lesson),
        None,
    )
    if lesson is None or not lesson.starter:
        return (), None
    chosen = CourseStore.open(installed.workspace, course).read().record["project"]
    if chosen is None:
        return (), None
    project = PreparedProject(
        root=installed.workspace / chosen["path"],
        kind=chosen["kind"],
        path=chosen["path"],
        source=chosen.get("source"),
        commit=chosen.get("commit"),
    )
    if all((project.root / name).exists() for name in lesson.starter):
        return (), None
    try:
        return prepare_lesson(installed, project, lesson.id), None
    except CourseError as error:
        if error.code == "copy_conflict":
            return (), (
                "Some starter files are already in the project, so none were copied "
                "and nothing was overwritten."
            )
        return (), f"No starter files were copied: {error.findings[0].message}"
