"""Profile-aware teaching through typed actions and durable course storage.

Host reports assume honest attribution. This API cannot authenticate humans or
provide the optional protected profile. Private evidence submissions are single use.
"""

import secrets
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, tzinfo
from os import PathLike
from typing import Any, Literal, TypeVar

from tutr._engine.assessment import (
    assessment_mode,
    observation_capabilities,
    observation_request,
    observe,
)
from tutr._engine.checks import (
    command_capabilities,
    command_request,
    execute_command,
    same_request,
    valid_observed_detail,
)
from tutr._engine.help import help_result
from tutr._engine.models import (
    Action,
    Advance,
    AnswerCall,
    AnswerQuiz,
    Audience,
    Badge,
    CheckOutcome,
    ChooseProject,
    ExplainBack,
    HelpResult,
    JudgementOutcome,
    ObjectiveProgress,
    Position,
    Progress,
    PutCall,
    QuizFeedback,
    RequestHint,
    Revise,
    RunCheck,
    SessionView,
    Skip,
    Start,
    Streak,
)
from tutr._engine.steps import pending_checks, steps
from tutr._engine.upgrades import PreparedUpgrade, prepare_upgrade
from tutr._engine.views import current_lesson, legal, render, terminal
from tutr._storage import CourseStore
from tutr._storage.models import Admission, StoredView, refuse
from tutr._storage.quiz import context
from tutr._storage.upgrade_inputs import record_base
from tutr.course import (
    CheckDefinition,
    ContractContext,
    CourseError,
    Finding,
    InstalledCourse,
    LessonDefinition,
    open_installed_course,
)
from tutr.host import (
    AssessmentModeRequest,
    Binding,
    CallReport,
    CallRequest,
    CheckReport,
    CheckRequest,
    GateReport,
    GateRequest,
    HostServices,
    JudgementReport,
    JudgementRequest,
)
from tutr.upgrade import AcceptUpgrade, UpgradeBase, UpgradePreview, UpgradeTarget

__all__ = [
    "Session",
    "AcceptUpgrade",
    "Action",
    "Advance",
    "AnswerCall",
    "AnswerQuiz",
    "Audience",
    "Badge",
    "ChooseProject",
    "CheckOutcome",
    "JudgementOutcome",
    "HelpResult",
    "QuizFeedback",
    "ExplainBack",
    "ObjectiveProgress",
    "Position",
    "Progress",
    "PutCall",
    "RequestHint",
    "Revise",
    "RunCheck",
    "SessionView",
    "Skip",
    "Start",
    "Streak",
]

Report = TypeVar("Report")


class Session:
    """One installed course; open resumes authoritative committed history."""

    def __init__(
        self, installed: InstalledCourse, store: CourseStore, host: HostServices
    ) -> None:
        self._installed = installed
        self._store = store
        self._host = host
        self._ephemeral_keys: set[str] = set()
        self._help: HelpResult | None = None
        self._quiz_feedback: QuizFeedback | None = None
        self._quiz_context: tuple[str, int, str] | None = None
        self._quiz_replayed = False
        self._upgrades: dict[tuple[UpgradeBase, UpgradeTarget], PreparedUpgrade] = {}

    @classmethod
    def open(
        cls,
        workspace: str | PathLike[str],
        course: str,
        host: HostServices | None = None,
    ) -> "Session":
        if type(course) is not str or (
            host is not None and type(host) is not HostServices
        ):
            refuse(
                "invalid_action",
                "Use an installed course name and typed host services.",
            )
        installed = open_installed_course(course, workspace=workspace)
        store = CourseStore.open(workspace, course)
        store.resume()
        # Journal recovery may have repaired an interrupted upgrade pin.
        installed = open_installed_course(course, workspace=workspace)
        session = cls(installed, store, host or HostServices())
        # A fresh occurrence cannot establish continuity after a restart.
        session._assessment_ready(store.read())
        return session

    def view(
        self,
        *,
        audience: Audience = "learner",
        timezone: tzinfo | None = None,
        now: datetime | None = None,
    ) -> SessionView:
        """Read progress in the given timezone, optionally at a fixed clock time."""
        if type(audience) is not str or audience not in {"learner", "tutor"}:
            refuse("invalid_action", "Select a declared audience.")
        if timezone is not None and not isinstance(timezone, tzinfo):
            refuse("invalid_action", "Use a timezone object for local streak dates.")
        if now is not None and (
            not isinstance(now, datetime) or now.utcoffset() is None
        ):
            refuse("invalid_action", "Use a timezone-aware clock time.")
        stored = self._read()
        return self._render(stored, audience, timezone=timezone, now=now)

    def _render(
        self,
        stored: StoredView,
        audience: Audience,
        *,
        timezone: tzinfo | None = None,
        now: datetime | None = None,
    ) -> SessionView:
        course = stored.course or self._installed.course
        quiz_index, retry_answer = (0, None)
        if self._in_review(stored):
            quiz_index, retry_answer = self._store.quiz_delivery(stored)
        quiz = (
            self._quiz_feedback
            if context(stored) == self._quiz_context or self._quiz_replayed
            else None
        )
        ready = self._assessment_ready(stored, strict=audience == "tutor")
        view = render(
            course,
            stored,
            audience,
            self._help,
            quiz,
            quiz_index=quiz_index,
            quiz_retry_answer=retry_answer,
            timezone=timezone,
            now=now,
        )
        if self._quiz_replayed:
            view = replace(view, feedback={**view.feedback, "replayed": True})
        if not ready:
            return replace(
                view,
                content={k: v for k, v in view.content.items() if k != "Explain back"},
                legal_actions=("Revise", "Skip"),
                feedback={
                    **view.feedback,
                    "assessment": "Controls unavailable. Revise or skip.",
                },
            )
        return view

    def apply(
        self, action: Action, *, expected_revision: int, request_key: str
    ) -> SessionView:
        from tutr._storage.store import KEY

        if type(request_key) is not str or not KEY.fullmatch(request_key):
            refuse("invalid_action", "Use an opaque bounded request key.")
        if type(action) not in {
            Start,
            AcceptUpgrade,
            ChooseProject,
            Advance,
            Skip,
            Revise,
            PutCall,
            AnswerCall,
            RequestHint,
            AnswerQuiz,
            RunCheck,
            ExplainBack,
        }:
            refuse("invalid_action", "Use a typed teaching action.")
        self._validate_action(action)
        if isinstance(action, AcceptUpgrade):
            return self._accept_upgrade(action, expected_revision, request_key)
        self._quiz_replayed = False
        if isinstance(action, AnswerQuiz):
            self._require_profile()
            self._help = None
            result = self._quiz(action, expected_revision, request_key)
            return self._render(result, "learner")
        stored = self._read()
        retried = self._retry(action, expected_revision, request_key, stored.revision)
        if retried is not None:
            self._help = None
            self._quiz_feedback = None
            if isinstance(action, RequestHint):
                self._help = help_result(
                    retried.course or self._installed.course, retried, action.level
                )
            return self._render(retried, "learner")
        self._require_profile()
        if type(expected_revision) is not int or expected_revision != stored.revision:
            refuse("stale_revision", "Read committed state before another action.")
        self._store.check_request(request_key, expected_revision=stored.revision)
        if type(action).__name__ not in legal(self._installed.course, stored.record):
            refuse("invalid_action", "The action is not legal at this position.")
        if isinstance(action, (Advance, Revise, Skip)) and self._in_review(stored):
            _, retry_answer = self._store.quiz_delivery(stored)
            if retry_answer is not None:
                refuse(
                    "invalid_action",
                    "Answer the quiz question correctly before leaving review.",
                )
        self._help = None
        self._quiz_feedback = None
        result = self._apply(action, stored, request_key)
        return self._render(result, "learner")

    def preview_upgrade(
        self,
        source: str | PathLike[str],
        *,
        expected_revision: int,
        context: ContractContext | None = None,
    ) -> UpgradePreview:
        """Capture a target and its consequences without changing learner state."""
        prepared = prepare_upgrade(
            source,
            current=self._read(),
            expected_revision=expected_revision,
            revalidate=self._store.read,
            context=context,
        )
        preview = prepared.preview
        self._upgrades[(preview.base, preview.target)] = prepared
        return preview

    def _accept_upgrade(
        self, action: AcceptUpgrade, revision: int, key: str
    ) -> SessionView:
        if type(revision) is not int:
            refuse("stale_revision", "Use the exact preview revision for acceptance.")
        stored = self._store.read()
        result = self._retry_upgrade(action, revision, key, stored)
        if result is not None:
            self.refresh_course()
            # Historical upgrade outcomes have no active assessment. Render them
            # without asserting or releasing controls for later current work.
            return render(result.course or self._installed.course, result, "learner")
        if key in self._ephemeral_keys:
            refuse("invalid_admission", "Private replies are single use.")
        if revision != stored.revision or revision != action.base.revision:
            refuse("stale_revision", "Read and preview the current upgrade base.")
        prepared = next(
            (
                value
                for binding, value in self._upgrades.items()
                if same_request(binding, (action.base, action.target))
            ),
            None,
        )
        if prepared is None:
            refuse("invalid_admission", "Prepare this exact upgrade in this session.")
        self._validate_upgrade_base(stored, prepared.preview.base)
        if not prepared.preview.can_accept:
            refuse("invalid_action", "This preview cannot be accepted.")
        if self._assessment_active(stored):
            refuse(
                "invalid_action",
                "Explicitly leave explain-back before accepting an upgrade.",
            )
        self._store.check_request(key, expected_revision=stored.revision)
        self._gate(stored, "upgrade", upgrade=prepared.preview)
        self._validate_upgrade_base(self._store.read(), prepared.preview.base)
        result = self._store.upgrade_prepared(
            action.base,
            action.target,
            prepared=prepared,
            expected_revision=revision,
            request_key=key,
        )
        self.refresh_course()
        return self._render(result, "learner")

    def _retry_upgrade(
        self, action: AcceptUpgrade, revision: int, key: str, stored: StoredView
    ) -> StoredView | None:
        events = self._store.history(expected_revision=stored.revision)
        if not any(item.get("_tutr", {}).get("request_key") == key for item in events):
            return None
        return self._store.upgrade_prepared(
            action.base, action.target, expected_revision=revision, request_key=key
        )

    @staticmethod
    def _validate_upgrade_base(stored: StoredView, base: UpgradeBase) -> None:
        if not same_request(record_base(stored.record, stored.revision), base):
            refuse("stale_revision", "The complete preview base is no longer current.")

    def refresh_course(self) -> None:
        """Reload the installed definition without restarting this session."""
        installed = open_installed_course(
            self._store.name, workspace=self._installed.workspace
        )
        if (
            installed.course.identity != self._installed.course.identity
            or installed.course.context != self._installed.course.context
        ):
            self._help = None
            self._quiz_feedback = None
            self._quiz_context = None
            self._quiz_replayed = False
            self._upgrades.clear()
        self._installed = installed

    @staticmethod
    def _validate_action(action: Action) -> None:
        if isinstance(action, AcceptUpgrade) and (
            type(action.base) is not UpgradeBase
            or type(action.target) is not UpgradeTarget
        ):
            refuse("invalid_action", "Use complete typed upgrade identities.")
        if isinstance(action, RequestHint) and (
            type(action.level) is not int or action.level < 1
        ):
            refuse("invalid_action", "Use a positive integer help level.")
        if (
            isinstance(action, (PutCall, AnswerCall))
            and type(action.call_id) is not str
        ):
            refuse("invalid_action", "Use a declared call identifier.")
        if isinstance(action, RunCheck) and type(action.check_id) is not str:
            refuse("invalid_action", "Use a declared check identifier.")
        if isinstance(action, ChooseProject) and (
            type(action.choice) is not str
            or (action.destination is not None and type(action.destination) is not str)
        ):
            refuse(
                "invalid_action", "Use declared project options and a relative path."
            )

    def _retry(
        self, action: Action, revision: int, key: str, current_revision: int
    ) -> StoredView | None:
        events = self._store.history(expected_revision=current_revision)
        event = next(
            (
                item
                for item in events
                if item.get("_tutr", {}).get("request_key") == key
            ),
            None,
        )
        if event is None:
            if key in self._ephemeral_keys:
                refuse(
                    "invalid_admission",
                    "Private replies are single use; read current state.",
                )
            return None
        if isinstance(action, (AnswerCall, ExplainBack, AnswerQuiz)):
            refuse(
                "invalid_admission",
                "Private replies are single use; inspect committed state.",
            )
        kind = event["kind"]
        previous_step = None
        for previous in events:
            if previous is event:
                break
            if previous.get("lesson") == event.get("lesson") and previous.get(
                "generation"
            ) == event.get("generation"):
                if previous["kind"] == "lesson-started":
                    previous_step = "goal"
                elif previous["kind"] == "step-entered":
                    previous_step = previous["step"]
        was_revision = (
            kind == "step-entered"
            and previous_step in {"review", "explain-back"}
            and event["step"] != "explain-back"
        )
        matches = (
            isinstance(action, Start)
            and kind == "course-started"
            or isinstance(action, Advance)
            and kind in {"lesson-started", "step-entered", "lesson-completed"}
            and not was_revision
            or isinstance(action, Revise)
            and kind == "step-entered"
            and was_revision
            or isinstance(action, Skip)
            and kind == "lesson-skipped"
            or isinstance(action, PutCall)
            and kind == "call-put"
            and event["call"] == action.call_id
            or isinstance(action, RunCheck)
            and kind == "check-run"
            and event["check"] == action.check_id
            or isinstance(action, RequestHint)
            and kind == "hint-given"
            and self._hint_level(event, events) == action.level
        )
        if isinstance(action, ChooseProject) and kind == "project-chosen":
            project = event["project"]
            matches = self._project_retry_matches(action, project)

        if not matches:
            refuse("request_conflict", "The key already names another action.")
        outcome = self._store.request_outcome(key)
        if (
            outcome is not None
            and previous_step == "explain-back"
            and kind in {"step-entered", "lesson-skipped", "lesson-completed"}
            and not self._assessment_active(outcome)
        ):
            # Explicit retries also recover a committed departure whose release
            # was interrupted, including after reopening the controller.
            current = self._read()
            if (
                current.revision == outcome.revision
                and self._same_assessment_context(current, outcome)
                and not self._assessment_active(current)
            ):
                self._mode(current, "leave")
        return outcome

    def _project_retry_matches(
        self, action: ChooseProject, project: dict[str, Any]
    ) -> bool:
        from tutr._course.prepare import destination_path

        selected = (
            project["kind"]
            if project["kind"] in {"own", "starter"}
            else project.get("source")
        )
        default = "." if action.choice == "own" else self._store.name
        destination = action.destination if action.destination is not None else default
        try:
            effective = destination_path(
                self._installed, destination, "req-project-source"
            )
        except CourseError:
            return False
        return (
            selected == action.choice
            and project["path"]
            == effective.relative_to(self._installed.workspace).as_posix()
        )

    def _read(self) -> StoredView:
        stored = self._store.read()
        if stored.record["snapshot"] is not None and (
            stored.record["snapshot"] != self._installed.course.identity
            or stored.record["profile"] != self._installed.course.context.profile
        ):
            refuse(
                "invalid_context", "The active definition changed. Reopen the session."
            )
        return stored

    @staticmethod
    def _in_review(stored: StoredView) -> bool:
        position = stored.record["position"]
        return position is not None and position["step"] == "review"

    @staticmethod
    def _hint_level(event: dict[str, Any], events: tuple[dict[str, Any], ...]) -> int:
        count = 0
        for item in events:
            if (
                item["kind"] == "hint-given"
                and item.get("lesson") == event["lesson"]
                and item.get("generation") == event["generation"]
            ):
                count += 1
            if item is event:
                return count
        return count

    def _append(self, data: dict[str, Any], stored: StoredView, key: str) -> StoredView:
        return self._store.append(
            data, expected_revision=stored.revision, request_key=key
        )

    def _apply(self, action: Action, stored: StoredView, key: str) -> StoredView:
        if isinstance(action, Start):
            self._require_profile()
            return self._store.start(expected_revision=stored.revision, request_key=key)
        if isinstance(action, ChooseProject):
            self._gate(stored, "project")
            return self._store.choose_project(
                self._installed,
                choice=action.choice,
                destination=action.destination,
                expected_revision=stored.revision,
                request_key=key,
            )
        lesson = current_lesson(self._installed.course, stored.record)
        if isinstance(action, Advance):
            return self._advance(stored, lesson, key)
        if lesson is None:
            refuse("invalid_action", "Start a lesson first.")
        if isinstance(action, Revise):
            self._gate(stored, "revise")
            step = next(
                (item for item in steps(lesson) if item in {"build", "calls", "check"}),
                "goal",
            )
            return self._transition(
                {"kind": "step-entered", "lesson": lesson.id, "step": step}, stored, key
            )
        if isinstance(action, Skip):
            self._gate(stored, "skip")
            return self._transition(
                {"kind": "lesson-skipped", "lesson": lesson.id}, stored, key
            )
        if isinstance(action, PutCall):
            if action.call_id not in {call.id for call in lesson.calls}:
                refuse("invalid_action", "The call is undeclared.")
            return self._append(
                {"kind": "call-put", "lesson": lesson.id, "call": action.call_id},
                stored,
                key,
            )
        if isinstance(action, RequestHint):
            return self._give_help(action, lesson, stored, key)
        return self._evidence(action, lesson, stored, key)

    def _require_profile(self) -> None:
        if self._installed.course.context.profile != "host-attested":
            refuse(
                "unsupported_capability",
                "No protected authority is configured. "
                "Retained interpretation is unchanged.",
            )

    def _binding(
        self, stored: StoredView, operation: str, target: str, occurrence: str
    ) -> Binding:
        position = stored.record["position"]
        return Binding(
            self._store.name,
            self._installed.course.identity,
            stored.record["generation"],
            position["lesson"] if position else "",
            operation,
            target,
            stored.revision,
            occurrence,
            self._installed.course.context,
        )

    @staticmethod
    def _invoke(callback: Callable[[], Report]) -> Report:
        try:
            return callback()
        except Exception:
            # Third-party host failures may contain private input. Never relay them.
            raise CourseError(
                "host_error",
                Finding(
                    "host-service-failed",
                    "host",
                    "The host service failed. Inspect committed state before retrying.",
                ),
            ) from None

    def _gate(
        self, stored: StoredView, gate: str, *, upgrade: UpgradePreview | None = None
    ) -> None:
        self._require_profile()
        service = self._host.learner_input
        if service is None:
            refuse("unsupported_capability", "Learner-input reporting is unavailable.")
        binding = self._binding(stored, "gate", gate, secrets.token_urlsafe(24))
        report = self._invoke(
            lambda: service.confirm_gate(GateRequest(binding, gate, upgrade))
        )
        if (
            type(report) is not GateReport
            or type(report.binding) is not Binding
            or not same_request(report.binding, binding)
            or type(report.by) is not str
            or report.by != "learner"
        ):
            refuse(
                "invalid_action",
                "The host did not report learner readiness for this gate.",
            )
        if self._store.read().revision != stored.revision:
            refuse("stale_revision", "State changed while waiting for learner input.")

    def _advance(
        self, stored: StoredView, lesson: LessonDefinition | None, key: str
    ) -> StoredView:
        if lesson is None or terminal(stored.record, lesson):
            next_lesson = next(
                (
                    item
                    for item in self._installed.course.lessons
                    if not terminal(stored.record, item)
                ),
                None,
            )
            if next_lesson is None:
                refuse("invalid_action", "The course has finished.")
            return self._append(
                {"kind": "lesson-started", "lesson": next_lesson.id}, stored, key
            )
        step = stored.record["position"]["step"]
        sequence = steps(lesson)
        next_index = sequence.index(step) + 1
        next_step = sequence[next_index] if next_index < len(sequence) else None
        if next_step is None or next_step == "review":
            self._require_checks(stored, lesson)
        if step in {"goal", "review"}:
            self._gate(stored, step)
        if next_step is None:
            kind, extra = "lesson-completed", {}
        elif next_step == "explain-back":
            self._gate(stored, "explain-back")
            return self._enter_assessment(stored, lesson, key)
        else:
            kind, extra = "step-entered", {"step": next_step}
        if self._assessment_active(stored):
            self._mode(stored, "assert")
        return self._transition(
            {"kind": kind, "lesson": lesson.id, **extra}, stored, key
        )

    @staticmethod
    def _require_checks(stored: StoredView, lesson: LessonDefinition) -> None:
        entry = stored.record["lessons"][lesson.id]
        blockers: list[str] = []
        for check in pending_checks(lesson, entry):
            report = entry.get("checks", {}).get(check.id, {})
            status = report.get("last", "not-run")
            requirement = check.verify or "The check command must succeed."
            detail = report.get("detail")
            blockers.append(
                f"Check {check.id} ({status}). Requirement: {requirement}"
                + (f" Observed: {detail}" if detail else "")
            )
        if blockers:
            repair = (
                "Fix the issue, then rerun the outstanding checks in place."
                if stored.record["position"]["step"] == "check"
                else "Revise, fix the issue, then rerun the outstanding checks."
            )
            refuse(
                "invalid_action",
                " ".join(blockers) + " " + repair,
                "required-checks-pending",
            )

    def _give_help(
        self,
        action: RequestHint,
        lesson: LessonDefinition,
        stored: StoredView,
        key: str,
    ) -> StoredView:
        from tutr._course.parse import MARKDOWN, list_items

        # Each item of any list in the section is a hint; prose may surround them.
        hints = list_items(
            MARKDOWN.parse(lesson.sections.get("Hints", "")), ordered=None
        )
        count = sum(
            item["kind"] == "hint-given"
            and item.get("lesson") == lesson.id
            and item.get("generation") == stored.record["generation"]
            for item in self._store.history(expected_revision=stored.revision)
        )
        if type(action.level) is not int or action.level != count + 1:
            refuse("invalid_action", "Request the next help level explicitly.")
        self._gate(
            stored,
            "hint"
            if count < len(hints)
            else "reteach"
            if count == len(hints)
            else "worked-example",
        )
        result = self._append({"kind": "hint-given", "lesson": lesson.id}, stored, key)
        self._help = help_result(self._installed.course, result, action.level)
        return result

    def _quiz(self, action: AnswerQuiz, revision: int, key: str) -> StoredView:
        self._read()
        stored, attempt, replayed = self._store.answer_quiz(
            action.question, action.answer, expected_revision=revision, request_key=key
        )
        course = stored.course or self._installed.course
        lesson = next(item for item in course.lessons if item.id == attempt.lesson)
        if attempt.question >= len(lesson.quiz):
            refuse("recovery_required", "Quiz request names an undeclared question.")
        question = lesson.quiz[attempt.question]
        if attempt.answer >= len(question.options) or attempt.correct != (
            attempt.answer == question.answer
        ):
            refuse(
                "recovery_required", "Quiz feedback differs from its pinned question."
            )
        self._quiz_feedback = QuizFeedback(
            lesson.id,
            attempt.question,
            attempt.correct,
            attempt.revisit,
            question.why,
            option_feedback=question.feedback.get(attempt.answer),
        )
        self._quiz_context = attempt.context
        self._quiz_replayed = replayed
        return stored

    def _evidence(
        self, action: Action, lesson: LessonDefinition, stored: StoredView, key: str
    ) -> StoredView:
        self._require_profile()
        if isinstance(action, AnswerCall):
            return self._call(action, lesson, stored, key)
        if isinstance(action, RunCheck):
            return self._check(action, lesson, stored, key)
        if isinstance(action, ExplainBack):
            return self._explain(action, lesson, stored, key)
        refuse("invalid_action", "Use a declared operation.")

    def _admit(
        self,
        stored: StoredView,
        operation: str,
        lesson: LessonDefinition,
        target: str,
        request_key: str,
    ) -> tuple[Admission, Binding]:
        from typing import cast

        from tutr._storage.models import Operation

        admission = self._store.admit(
            cast(Operation, operation),
            lesson=lesson.id,
            target=target,
            expected_revision=stored.revision,
            request_key=request_key,
        )
        return admission, self._binding(stored, operation, target, admission.occurrence)

    def _call(
        self, action: AnswerCall, lesson: LessonDefinition, stored: StoredView, key: str
    ) -> StoredView:
        service = self._host.learner_input
        if service is None:
            refuse("unsupported_capability", "Learner-input reporting is unavailable.")
        call = next((item for item in lesson.calls if item.id == action.call_id), None)
        if call is None or type(action.reply) is not str or not action.reply.strip():
            refuse("invalid_action", "Supply a private reply to a declared open call.")
        admission, binding = self._admit(stored, "call", lesson, action.call_id, key)
        self._ephemeral_keys.add(key)
        report = self._invoke(
            lambda: service.report_call(CallRequest(binding, call, action.reply))
        )
        if (
            type(report) is not CallReport
            or type(report.binding) is not Binding
            or not same_request(report.binding, binding)
            or type(report.by) is not str
            or report.by not in {"learner", "tutor", "declined", "unverified"}
        ):
            refuse(
                "invalid_admission", "The call report does not match this operation."
            )
        if report.by == "declined":
            refuse("invalid_action", "The learner declined the call.")
        return self._store.submit(admission, {"by": report.by}, request_key=key)

    def _check(
        self, action: RunCheck, lesson: LessonDefinition, stored: StoredView, key: str
    ) -> StoredView:
        check = next(
            (item for item in lesson.checks if item.id == action.check_id), None
        )
        if check is None:
            refuse("invalid_action", "The check is undeclared.")
        native = (
            self._host.commands is not None
            or self._host.command_permissions is not None
        )
        native_observation = (
            check.kind == "observe" and self._host.observations is not None
        )
        if (
            not native_observation
            and (check.kind != "command" or not native)
            and self._host.evidence is None
        ):
            refuse(
                "unsupported_capability",
                "Evidence reporting is unavailable; no command was run.",
            )
        self._gate(stored, "check")
        if native_observation:
            return self._observation(check, lesson, stored, key)
        if check.kind == "command" and (
            self._host.commands is not None
            or self._host.command_permissions is not None
        ):
            return self._command(check, lesson, stored, key)
        service = self._host.evidence
        if service is None:
            refuse(
                "unsupported_capability",
                "Evidence reporting is unavailable; no command was run.",
            )
        admission, binding = self._admit(stored, "check", lesson, check.id, key)
        report = self._invoke(
            lambda: service.report_check(CheckRequest(binding, check))
        )
        if (
            type(report) is not CheckReport
            or type(report.binding) is not Binding
            or not same_request(report.binding, binding)
            or type(report.result) is not str
            or report.result not in {"pass", "fail", "error", "not-run"}
            or type(report.evidence) not in {str, type(None)}
            or (
                report.result in {"pass", "fail"}
                and report.evidence
                != ("observed" if check.kind == "observe" else "checked")
            )
            or (report.result in {"error", "not-run"} and report.evidence is not None)
            or not valid_observed_detail(
                report.detail,
                failed_observation=check.kind == "observe" and report.result == "fail",
            )
        ):
            refuse(
                "invalid_admission",
                "The evidence report does not match this operation.",
            )
        return self._submit_check(admission, report, key)

    def _command(
        self,
        check: "CheckDefinition",
        lesson: LessonDefinition,
        stored: StoredView,
        key: str,
    ) -> StoredView:
        project = stored.record["project"]
        if project is None:
            refuse(
                "invalid_action", "Choose an editable project before running a check."
            )
        controls = command_capabilities(self._host)
        admission, binding = self._admit(stored, "check", lesson, check.id, key)
        request = command_request(
            self._installed, check, project["path"], binding, controls
        )

        def validate() -> None:
            self._store.validate_admission(admission)
            current = command_request(
                self._installed, check, project["path"], binding, controls
            )
            if current != request:
                refuse("invalid_admission", "The invocation changed after permission.")

        report = execute_command(request, self._host, validate)
        return self._submit_check(admission, report, key)

    def _observation(
        self,
        check: CheckDefinition,
        lesson: LessonDefinition,
        stored: StoredView,
        key: str,
    ) -> StoredView:
        project = stored.record["project"]
        if project is None:
            refuse("invalid_action", "Choose an editable project before observation.")
        controls = observation_capabilities(self._host)
        admission, binding = self._admit(stored, "check", lesson, check.id, key)
        request = (
            observation_request(
                self._installed, check, project["path"], binding, controls
            )
            if controls is not None
            and controls.scope_contained
            and controls.bounded_reads
            else None
        )
        if request is None:
            return self._store.submit(admission, {"result": "not-run"}, request_key=key)

        def validate() -> None:
            self._store.validate_admission(admission)
            current = observation_request(
                self._installed, check, project["path"], binding, request.capabilities
            )
            if not same_request(current, request):
                refuse("invalid_admission", "The observation scope changed.")

        report = observe(request, self._host, validate)
        validate()
        return self._submit_check(admission, report, key)

    def _submit_check(
        self, admission: Admission, report: CheckReport, key: str
    ) -> StoredView:
        outcome: dict[str, Any] = {"result": report.result}
        if report.evidence is not None:
            outcome["evidence"] = report.evidence
        if report.detail is not None:
            outcome["detail"] = report.detail
        return self._store.submit(admission, outcome, request_key=key)

    def _assessment_active(self, stored: StoredView) -> bool:
        position = stored.record["position"]
        lesson = current_lesson(self._installed.course, stored.record)
        return bool(
            position
            and position["step"] == "explain-back"
            and lesson
            and not terminal(stored.record, lesson)
        )

    @staticmethod
    def _same_assessment_context(left: StoredView, right: StoredView) -> bool:
        def context(stored: StoredView) -> tuple[object, ...]:
            position, project = stored.record["position"], stored.record["project"]
            return (
                stored.record["snapshot"],
                stored.record["generation"],
                position["lesson"] if position else None,
                project["path"] if project else None,
            )

        return same_request(context(left), context(right))

    def _mode(
        self, stored: StoredView, mode: Literal["enter", "assert", "leave"]
    ) -> None:
        current = self._read()
        if current.revision != stored.revision:
            refuse("stale_revision", "Read current state before assessment control.")
        if mode == "leave" and self._assessment_active(current):
            refuse("stale_revision", "An active assessment still needs its controls.")
        project = stored.record["project"]
        request = AssessmentModeRequest(
            self._binding(
                stored, "assessment", "explain-back", secrets.token_urlsafe(24)
            ),
            str(self._installed.workspace / project["path"]) if project else None,
            mode,
        )
        assessment_mode(request, self._host)
        current = self._read()
        if current.revision != stored.revision:
            refuse("stale_revision", "State changed during assessment control.")

    def _assessment_ready(self, stored: StoredView, *, strict: bool = False) -> bool:
        if not self._assessment_active(stored):
            return True
        if self._read().revision != stored.revision:
            return False
        try:
            self._mode(stored, "assert")
        except CourseError as error:
            if strict:
                raise
            if error.code not in {
                "unsupported_capability",
                "host_error",
                "invalid_admission",
            }:
                raise
            return False
        return True

    def _enter_assessment(
        self, stored: StoredView, lesson: LessonDefinition, key: str
    ) -> StoredView:
        try:
            self._mode(stored, "enter")
            return self._append(
                {"kind": "step-entered", "lesson": lesson.id, "step": "explain-back"},
                stored,
                key,
            )
        except Exception:
            # A failed write may have committed. Only authoritative departure
            # permits releasing controls, never an uncertain append outcome.
            current = self._read()
            if (
                self._same_assessment_context(current, stored)
                and not self._assessment_active(current)
                and self._host.assessment_controls is not None
            ):
                self._mode(current, "leave")
            raise

    def _transition(
        self, data: dict[str, Any], stored: StoredView, key: str
    ) -> StoredView:
        result = self._append(data, stored, key)
        if self._assessment_active(stored):
            current = self._read()
            if current.revision != result.revision or self._assessment_active(current):
                refuse(
                    "stale_revision",
                    "Inspect assessment state before releasing controls.",
                )
            self._mode(current, "leave")
        return result

    def _explain(
        self,
        action: ExplainBack,
        lesson: LessonDefinition,
        stored: StoredView,
        key: str,
    ) -> StoredView:
        service, rubric = self._host.judgement, lesson.rubric
        if service is None or rubric is None:
            refuse("unsupported_capability", "Rubric judgement is unavailable.")
        if type(action.submission) is not str or not action.submission.strip():
            refuse("invalid_action", "Supply an ephemeral explain-back submission.")
        self._require_checks(stored, lesson)
        self._mode(stored, "assert")
        admission, binding = self._admit(stored, "explain", lesson, "explain-back", key)
        self._ephemeral_keys.add(key)
        self._store.validate_admission(admission)
        report = self._invoke(
            lambda: service.judge(
                JudgementRequest(
                    binding,
                    rubric,
                    action.submission,
                    prompt=lesson.sections.get("Explain back", ""),
                )
            )
        )
        self._mode(stored, "assert")
        self._store.validate_admission(admission)
        if (
            type(report) is not JudgementReport
            or type(report.binding) is not Binding
            or not same_request(report.binding, binding)
            or type(report.met) is not int
            or type(report.of) is not int
            or report.of != len(rubric.criteria)
            or not 0 <= report.met <= report.of
        ):
            refuse("invalid_admission", "The judgement does not match this operation.")
        return self._store.submit(
            admission, {"met": report.met, "of": report.of}, request_key=key
        )
