"""The fixed badges awarded for learning milestones."""

from tutr._engine.models import Badge, Streak
from tutr._storage.models import Milestones


def earned_badges(milestones: Milestones, streak: Streak) -> tuple[Badge, ...]:
    longest = streak.longest_days
    criteria = (
        (longest >= 1, Badge("first-step", "First step")),
        (milestones.module_complete, Badge("module-complete", "Module complete")),
        (milestones.course_complete, Badge("course-complete", "Course complete")),
        (longest >= 3, Badge("streak-3", "3-day streak")),
        (longest >= 7, Badge("streak-7", "7-day streak")),
    )
    return tuple(badge for met, badge in criteria if met)
