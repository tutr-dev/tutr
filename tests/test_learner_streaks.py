"""Streaks reflect committed forward steps on learner-local dates."""

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tutr.course import CourseError, install_course
from tutr.host import GateReport, HostServices
from tutr.session import Advance, ChooseProject, Session, Skip, Start, Streak

MINIMAL = Path(__file__).resolve().parents[1] / "examples" / "minimal"


def test_streak_counts_local_days_across_dst_and_expires_without_a_freeze(
    tmp_path, monkeypatch
):
    class Confirmed:
        def confirm_gate(self, request):
            return GateReport(request.binding, "learner")

    class Clock(datetime):
        instant = datetime.fromisoformat("2025-03-07T12:00:00Z")

        @classmethod
        def now(cls, tz):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr("tutr._storage.events.datetime", Clock)
    install_course(MINIMAL, workspace=tmp_path)
    session = Session.open(tmp_path, "minimal", HostServices(learner_input=Confirmed()))
    view = session.view(now=Clock.instant)

    def apply(action, key, when=None):
        nonlocal view
        if when is not None:
            Clock.instant = datetime.fromisoformat(when)
        view = session.apply(action, expected_revision=view.revision, request_key=key)

    apply(Start(), "start")
    apply(ChooseProject("./starter", "plan"), "project")
    apply(Advance(), "intro")
    assert view.progress.streak == Streak(0, 0)

    apply(Advance(), "goal", "2025-03-09T04:30:00Z")
    apply(Advance(), "build", "2025-03-09T05:05:00Z")
    apply(Advance(), "calls", "2025-03-10T03:30:00Z")
    apply(Advance(), "review", "2025-03-10T04:05:00Z")
    apply(Advance(), "make", "2025-03-11T14:00:00Z")
    apply(Skip(), "skip-make")

    reopened = Session.open(tmp_path, "minimal")
    ny = ZoneInfo("America/New_York")
    as_of = datetime.fromisoformat("2025-03-11T14:00:00Z")
    assert reopened.view(now=as_of, timezone=ny).progress.streak == Streak(3, 3)
    assert reopened.view(now=as_of, timezone=UTC).progress.streak == Streak(2, 2)
    expired = datetime.fromisoformat("2025-03-12T14:00:00Z")
    assert reopened.view(now=expired, timezone=ny).progress.streak == Streak(0, 3)
    assert reopened.view(now=expired, timezone=ny).revision == view.revision
    before_pass = datetime.fromisoformat("2025-03-10T03:45:00Z")
    assert reopened.view(now=before_pass, timezone=ny).progress.streak == Streak(2, 2)


def test_streak_rejects_a_clock_without_a_timezone(tmp_path):
    install_course(MINIMAL, workspace=tmp_path)
    session = Session.open(tmp_path, "minimal")
    with pytest.raises(CourseError) as error:
        session.view(now=datetime(2025, 3, 9))
    assert error.value.code == "invalid_action"
