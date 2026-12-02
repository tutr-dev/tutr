"""Earned badges follow committed milestones rather than terminal lesson counts."""

from datetime import UTC, datetime

import pytest

from tutr.course import install_course
from tutr.host import GateReport, HostServices
from tutr.session import (
    AcceptUpgrade,
    Advance,
    Badge,
    ChooseProject,
    Session,
    Skip,
    Start,
)


class Learner:
    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")


@pytest.fixture
def workshop(tmp_path):
    def author(version):
        source = tmp_path / version / "workshop"
        source.mkdir(parents=True)
        (source / "COURSE.md").write_text(
            '---\nspec: "0.1"\nname: workshop\ndescription: Practise making a plan.\n'
            f"version: {version}\n---\n\n## Lessons\n\n"
            "### Not yet written\n\n"
            "### Planning\n\n"
            "1. [First](first/LESSON.md)\n2. [Second](second/LESSON.md)\n\n"
            "### Reflection\n\n1. [Third](third/LESSON.md)\n"
        )
        for lesson in ("first", "second", "third"):
            folder = source / lesson
            folder.mkdir()
            (folder / "LESSON.md").write_text(
                f"---\ntitle: {lesson.title()}\n---\n\n## Goal\n\nMake a plan.\n"
                "\n## Build\n\nWrite it down.\n"
            )
        return source

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(author("1.0.0"), workspace=workspace)
    session = Session.open(workspace, "workshop", HostServices(learner_input=Learner()))
    return session, workspace, author


def apply(session, action, key):
    revision = session.view().revision
    return session.apply(action, expected_revision=revision, request_key=key)


def pass_lesson(session, name):
    for step in ("enter", "goal", "build", "review"):
        view = apply(session, Advance(), f"{name}-{step}")
    return view


def test_badges_require_passage_and_survive_course_upgrade(workshop):
    session, workspace, author = workshop
    assert session.view().progress.badges == ()
    started = apply(session, Start(), "start")
    assert started.progress.badges == ()
    apply(session, ChooseProject("own"), "project")
    first = pass_lesson(session, "first")
    assert first.progress.badges == (Badge("first-step", "First step"),)

    apply(session, Advance(), "enter-second")
    apply(session, Skip(), "skip-second")
    settled = pass_lesson(session, "third")
    assert settled.progress.complete
    assert settled.progress.skipped == ("second",)
    expected = (
        Badge("first-step", "First step"),
        Badge("module-complete", "Module complete"),
    )
    assert settled.progress.badges == expected

    preview = session.preview_upgrade(
        author("1.1.0"), expected_revision=settled.revision
    )
    upgraded = apply(session, AcceptUpgrade(preview.base, preview.target), "upgrade")
    assert upgraded.progress.passed == ()
    assert upgraded.progress.badges == expected
    assert Session.open(workspace, "workshop").view().progress.badges == expected


def test_streak_badges_remain_earned_after_the_streak_expires(workshop, monkeypatch):
    session, _, _ = workshop

    class Clock(datetime):
        instant = datetime(2025, 1, 1, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr("tutr._storage.events.datetime", Clock)
    apply(session, Start(), "start")
    apply(session, ChooseProject("own"), "project")
    for day in range(1, 8):
        Clock.instant = datetime(2025, 1, day, 12, tzinfo=UTC)
        if day in {1, 4, 7}:
            apply(session, Advance(), f"enter-{day}")
        apply(session, Advance(), f"settle-{day}")
        view = session.view(now=Clock.instant, timezone=UTC)
        ids = {badge.id for badge in view.progress.badges}
        assert ("streak-3" in ids) == (day >= 3)
        assert ("streak-7" in ids) == (day >= 7)

    expired = session.view(now=datetime(2025, 1, 9, 12, tzinfo=UTC), timezone=UTC)
    assert expired.progress.streak.current_days == 0
    assert expired.progress.badges == view.progress.badges
