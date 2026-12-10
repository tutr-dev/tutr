"""Project only material allowed for the selected teaching audience."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, tzinfo
from typing import Any

from tutr._engine.badges import earned_badges
from tutr._engine.models import (
    Audience,
    HelpResult,
    ObjectiveProgress,
    Position,
    Progress,
    QuizFeedback,
    SessionView,
)
from tutr._engine.outcomes import check_outcomes, judgement_outcomes
from tutr._engine.steps import pending_checks
from tutr._engine.streaks import measure_streak
from tutr._storage.models import StoredView
from tutr.course import CompanionVideo, CourseDefinition, LessonDefinition


def current_lesson(
    course: CourseDefinition, record: Mapping[str, Any]
) -> LessonDefinition | None:
    position = record["position"]
    return next(
        (item for item in course.lessons if position and item.id == position["lesson"]),
        None,
    )


def terminal(record: Mapping[str, Any], lesson: LessonDefinition) -> bool:
    return record["lessons"].get(lesson.id, {}).get("status") in {"passed", "skipped"}


def legal(
    course: CourseDefinition, record: Mapping[str, Any], *, quiz_retry: bool = False
) -> tuple[str, ...]:
    if record["generation"] == 0:
        return ("Start",)
    if course.project and record["project"] is None:
        return ("ChooseProject",)
    lesson = current_lesson(course, record)
    if lesson is None or terminal(record, lesson):
        return (
            ("Advance",)
            if any(not terminal(record, item) for item in course.lessons)
            else ()
        )
    step = record["position"]["step"]
    result = ["Advance", "Skip"]
    if step in {"build", "calls"} and lesson.calls:
        result.extend(("PutCall", "AnswerCall"))
    if step == "check":
        result.append("RunCheck")
    if step in {"review", "explain-back"}:
        result.append("Revise")
    if step == "explain-back":
        result.append("ExplainBack")
        # Leaving assessment returns to review before any project edits.
    if step in {"goal", "build", "calls", "check", "review"}:
        result.append("RequestHint")
    if step == "review" and lesson.quiz:
        result.append("AnswerQuiz")
        if quiz_retry:
            return ("RequestHint", "AnswerQuiz")
    return tuple(result)


def videos_for_audience(
    videos: tuple[CompanionVideo, ...], audience: Audience
) -> tuple[CompanionVideo, ...]:
    if audience == "tutor":
        return videos
    return tuple(
        replace(video, transcript=None, transcript_text=None) for video in videos
    )


def render(
    course: CourseDefinition,
    stored: StoredView,
    audience: Audience,
    help: HelpResult | None = None,
    quiz: QuizFeedback | None = None,
    quiz_index: int = 0,
    quiz_retry_answer: int | None = None,
    *,
    timezone: tzinfo | None = None,
    now: datetime | None = None,
) -> SessionView:
    record = stored.record
    lesson = current_lesson(course, record)
    quiz_retry = quiz_retry_answer is not None
    content: dict[str, str] = {}
    feedback: dict[str, str | bool | int] = {}
    if audience == "tutor" and course.tutor_style is not None:
        if course.tutor_style.persona is not None:
            content["tutor-persona"] = course.tutor_style.persona
        if course.tutor_style.tone is not None:
            content["tutor-tone"] = course.tutor_style.tone
    if help is not None:
        feedback["help"] = help.kind
        if audience == "tutor" and help.hint is not None:
            content["hint"] = help.hint
        elif audience == "learner":
            help = replace(help, hint=None)
    if quiz is not None:
        feedback.update(correct=quiz.correct, revisit=quiz.revisit)
        if audience == "tutor":
            if quiz.explanation is not None:
                content["quiz-why"] = quiz.explanation
            if quiz.option_feedback is not None:
                content["quiz-feedback"] = quiz.option_feedback
        else:
            quiz = replace(quiz, explanation=None, option_feedback=None)
    position = None
    if lesson is not None:
        position = Position(lesson.id, record["position"]["step"])
        content["Goal"] = lesson.sections["Goal"]
        entry = record["lessons"][lesson.id]
        if position.step in {"check", "explain-back"}:
            passed = entry.get("explain", {}).get("passed") is True
            feedback["ready_to_advance"] = (
                position.step == "check" or passed
            ) and not pending_checks(lesson, entry)
        if audience == "tutor":
            for check_id, report in entry.get("checks", {}).items():
                if "detail" in report:
                    content[f"observed-{check_id}"] = report["detail"]
            section = {"build": "Build", "explain-back": "Explain back"}.get(
                position.step
            )
            if (
                position.step == "goal"
                and help is not None
                and not help.hint
                and (help.lesson, help.snapshot, help.generation)
                == (lesson.id, course.identity, record["generation"])
            ):
                section = "Build"
            if section and section in lesson.sections:
                content[section] = lesson.sections[section]
            if position.step == "check":
                for check in lesson.checks:
                    content["check-" + check.id] = check.verify or ""
            if position.step == "explain-back" and lesson.rubric is not None:
                rubric = lesson.rubric
                content["rubric"] = (
                    f"pass: {rubric.threshold} of {len(rubric.criteria)}\n\n"
                    + rubric.body
                )
        if position.step == "explain-back" and not terminal(record, lesson):
            # A failed judgement stays recorded, so the follow-up survives reopening.
            explained = entry.get("explain")
            if explained is not None and not explained["passed"]:
                feedback["explain_retry"] = True
        if position.step in {"build", "calls"}:
            for call in lesson.calls:
                content["call-" + call.id] = call.ask
        if position.step == "review" and quiz_index < len(lesson.quiz):
            # Delivery state selects the question; answer keys never enter a view.
            question = lesson.quiz[quiz_index]
            content[f"quiz-{quiz_index}"] = (
                question.question + "\n" + "\n".join(question.options)
            )
            if quiz_retry_answer is not None:
                feedback["quiz_retry"] = True
                if audience == "tutor":
                    if "Build" in lesson.sections:
                        content["Build"] = lesson.sections["Build"]
                    if question.reteach is not None:
                        content["quiz-reteach"] = question.reteach
                    if quiz is None:
                        option_feedback = question.feedback.get(quiz_retry_answer)
                        if option_feedback is not None:
                            content["quiz-feedback"] = option_feedback
    return SessionView(
        stored.revision,
        course.context,
        course.identity,
        record["generation"],
        position,
        dict(content),
        legal(course, record, quiz_retry=quiz_retry),
        _progress(course, stored, timezone=timezone, now=now),
        dict(feedback),
        stored.findings,
        checks=check_outcomes(course, record),
        judgements=judgement_outcomes(course, record),
        help=help,
        quiz=quiz,
        course_videos=videos_for_audience(course.videos, audience),
        lesson_videos=videos_for_audience(lesson.videos, audience) if lesson else (),
    )


def _progress(
    course: CourseDefinition,
    stored: StoredView,
    *,
    timezone: tzinfo | None,
    now: datetime | None,
) -> Progress:
    record = stored.record
    passed = tuple(
        item.id
        for item in course.lessons
        if record["lessons"].get(item.id, {}).get("status") == "passed"
    )
    skipped = tuple(
        item.id
        for item in course.lessons
        if record["lessons"].get(item.id, {}).get("status") == "skipped"
    )
    remaining = tuple(item.id for item in course.lessons if not terminal(record, item))
    assurance = course.context.profile
    streak = measure_streak(stored.activity, timezone=timezone, now=now)
    return Progress(
        passed=passed,
        skipped=skipped,
        objectives=tuple(
            ObjectiveProgress(item["id"], item["lesson"], item["evidence"], assurance)
            for item in record["objectives"]
        ),
        total=len(course.lessons),
        complete=not remaining,
        assurance=assurance,
        remaining=remaining,
        streak=streak,
        badges=earned_badges(stored.milestones, streak),
    )
