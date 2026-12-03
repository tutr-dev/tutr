"""Derive the contract projection without trusting a saved projection."""

from collections.abc import Callable, Mapping
from copy import deepcopy
from datetime import datetime
from typing import Any

from tutr._engine.steps import pending_checks, steps
from tutr._storage.events import LESSON_KINDS
from tutr._storage.models import Milestones, initial_record, refuse
from tutr.course import CourseDefinition, LessonDefinition

Resolver = Callable[[Mapping[str, Any]], CourseDefinition]
Authority = Callable[[Mapping[str, Any], int], str]
ARCHIVE = (
    "version",
    "snapshot",
    "profile",
    "generation",
    "position",
    "lessons",
    "calls",
    "objectives",
)


class Replay:
    def __init__(self, resolve: Resolver, authority: Authority) -> None:
        self.record = initial_record()
        self.course: CourseDefinition | None = None
        self.resolve = resolve
        self.authority = authority
        self.used_receipts: set[str] = set()
        self.used_admissions: set[str] = set()
        self.transition: dict[str, Any] | None = None
        self.activity: list[datetime] = []
        self._past_milestones = Milestones()

    def apply(self, event: dict[str, Any]) -> bool:
        kind = event["kind"]
        repeated = False
        if kind == "call-decided" and event.get("provenance") == "verified":
            occurrence = event["receipt"]["occurrence"]
            repeated = occurrence in self.used_receipts
            self.used_receipts.add(occurrence)
        if kind == "course-started":
            if self.course is not None:
                return False
            return self._transition(event)
        if self.course is None:
            return False
        if kind == "course-upgraded":
            if event["from"] != self.record["snapshot"] or event["to"] == event["from"]:
                return False
            return self._transition(event)
        if kind in LESSON_KINDS:
            if (
                event["snapshot"] != self.record["snapshot"]
                or event["generation"] != self.record["generation"]
            ):
                return False
            lesson = next(
                (item for item in self.course.lessons if item.id == event["lesson"]),
                None,
            )
            if lesson is None:
                return False
            return self._lesson(event, lesson, repeated)
        if kind == "project-chosen":
            if self.record["project"] is not None or not project_matches(
                self.course, event["project"]
            ):
                return False
            self.record["project"] = deepcopy(event["project"])
            return True
        if kind == "consent-changed":
            return self._consent(event)
        return False

    def _transition(self, event: dict[str, Any]) -> bool:
        course = self.resolve(event)
        if self.course is not None:
            project = self.record["project"]
            if project is not None and not project_matches(course, project):
                refuse(
                    "recovery_required", "Committed upgrade changed project binding."
                )
            self.record["history"].append(
                {key: deepcopy(self.record[key]) for key in ARCHIVE}
            )
            self._past_milestones = self.milestones()
        self.course = course
        self.record.update(
            course=course.summary["name"],
            version=course.summary.get("version"),
            snapshot=course.identity,
            profile=course.context.profile,
            generation=self.record["generation"] + 1,
            position=None,
            lessons={},
            calls=[],
            objectives=[],
        )
        self.transition = event
        return True

    def milestones(self) -> Milestones:
        past = self._past_milestones
        if self.course is None or (past.module_complete and past.course_complete):
            return past
        passed = {
            lesson
            for lesson, entry in self.record["lessons"].items()
            if entry["status"] == "passed"
        }
        return Milestones(
            module_complete=past.module_complete
            or any(
                phase.lessons and passed.issuperset(phase.lessons)
                for phase in self.course.phases
            ),
            course_complete=past.course_complete
            or len(passed) == len(self.course.lessons),
        )

    def _lesson(
        self, event: dict[str, Any], lesson: LessonDefinition, repeated_receipt: bool
    ) -> bool:
        kind = event["kind"]
        name = lesson.id
        lessons = self.record["lessons"]
        if kind == "lesson-started":
            entry = lessons.setdefault(name, {"status": "started"})
            if entry["status"] != "passed":
                entry["status"] = "started"
                entry.pop("at", None)
            self.record["position"] = {"lesson": name, "step": "goal"}
            return True
        if name not in lessons:
            return False
        entry = lessons[name]
        if kind == "step-entered":
            if self._settles_step(lesson, event["step"]):
                self.activity.append(datetime.fromisoformat(event["at"]))
            self.record["position"] = {"lesson": name, "step": event["step"]}
        elif kind in {"call-put", "call-decided"}:
            return self._call(event, lesson, repeated_receipt)
        elif kind == "check-run":
            return self._check(event, lesson, entry)
        elif kind == "explain-judged":
            if (
                "Explain back" not in lesson.sections
                or lesson.rubric is None
                or self.record["position"] != {"lesson": name, "step": "explain-back"}
                or event["of"] != len(lesson.rubric.criteria)
                or not self._evidence_authorised(event)
            ):
                return False
            entry["explain"] = {
                "met": event["met"],
                "of": event["of"],
                "passed": event["met"] >= lesson.rubric.threshold,
            }
        elif kind == "lesson-completed":
            if entry["status"] == "passed" or not passes(lesson, entry):
                return False
            entry.update(status="passed", at=event["at"])
            self._settle(event, lesson, entry)
            self.activity.append(datetime.fromisoformat(event["at"]))
        elif kind == "lesson-skipped":
            if entry["status"] in {"passed", "skipped"}:
                return False
            entry.update(status="skipped", at=event["at"])
        return True

    def _settles_step(self, lesson: LessonDefinition, step: str) -> bool:
        position = self.record["position"]
        if position is None or position["lesson"] != lesson.id:
            return False
        sequence = steps(lesson)
        previous = position["step"]
        return (
            previous in sequence
            and step in sequence
            and sequence.index(step) == sequence.index(previous) + 1
        )

    def _call(
        self, event: dict[str, Any], lesson: LessonDefinition, repeated_receipt: bool
    ) -> bool:
        if event["call"] not in {call.id for call in lesson.calls}:
            return False
        calls = self.record["calls"]
        call = next(
            (
                item
                for item in calls
                if item["id"] == event["call"] and item["lesson"] == lesson.id
            ),
            None,
        )
        if event["kind"] == "call-put":
            value = {"id": event["call"], "lesson": lesson.id, "state": "open"}
            if call is None:
                calls.append(value)
            else:
                call.clear()
                call.update(value)
            return True
        if call is None or call["state"] != "open" or repeated_receipt:
            return False
        provenance = event.get("provenance")
        if provenance == "host-attested":
            if self.record["profile"] != "host-attested":
                return False
            status = self._admission_status(event)
            if status == "rejected":
                return False
            provenance = status
        elif provenance == "verified":
            # This product has no qualified protected verifier. JSON cannot supply one.
            provenance = "unverified"
        call.update(state="decided", by=event["by"])
        if event["by"] == "learner":
            call["provenance"] = provenance
        return True

    def _admission_status(self, event: dict[str, Any]) -> str:
        admission = event.get("admission")
        if admission is None:
            return "unverified"
        occurrence = admission["occurrence"]
        if occurrence in self.used_admissions:
            return "rejected"
        status = self.authority(event, self.record["generation"])
        if status not in {"host-attested", "unverified", "rejected"}:
            refuse("recovery_required", "Invalid admission authority result.")
        if status == "host-attested":
            self.used_admissions.add(occurrence)
        return status

    def _evidence_authorised(self, event: dict[str, Any]) -> bool:
        if self.record["profile"] == "host-attested":
            return self._admission_status(event) == "host-attested"
        # No qualified protected verifier is configured.
        return False

    def _check(
        self, event: dict[str, Any], lesson: LessonDefinition, entry: dict[str, Any]
    ) -> bool:
        check = next(
            (item for item in lesson.checks if item.id == event["check"]), None
        )
        if check is None:
            return False
        if event["result"] in {"pass", "fail"}:
            if event["evidence"] != (
                "observed" if check.kind == "observe" else "checked"
            ) or not self._evidence_authorised(event):
                return False
        value = entry.setdefault("checks", {}).setdefault(check.id, {"runs": 0})
        value["last"] = event["result"]
        value["runs"] += event["result"] in {"pass", "fail"}
        value.pop("detail", None)
        if "detail" in event:
            value["detail"] = event["detail"]
        return True

    def _settle(
        self, event: dict[str, Any], lesson: LessonDefinition, entry: dict[str, Any]
    ) -> None:
        eligible = {"verified"}
        if self.record["profile"] == "host-attested":
            eligible.add("host-attested")
        calls = {
            item["id"]: item
            for item in self.record["calls"]
            if item["lesson"] == lesson.id
        }
        if any(
            calls.get(call.id, {}).get("by") != "learner"
            or calls[call.id].get("provenance") not in eligible
            for call in lesson.calls
        ):
            return
        for objective in lesson.objectives:
            if objective.by == "explain-back":
                if not entry.get("explain", {}).get("passed"):
                    continue
                evidence = "explained"
            else:
                if entry.get("checks", {}).get(objective.by, {}).get("last") != "pass":
                    continue
                check = next(item for item in lesson.checks if item.id == objective.by)
                evidence = "observed" if check.kind == "observe" else "checked"
            self.record["objectives"].append(
                {
                    "id": objective.id,
                    "lesson": lesson.id,
                    "evidence": evidence,
                    "by": objective.by,
                    "at": event["at"],
                    "snapshot": event["snapshot"],
                }
            )

    def _consent(self, event: dict[str, Any]) -> bool:
        if event["state"] == "declined":
            assert self.course is not None
            if event["lesson"] not in {lesson.id for lesson in self.course.lessons}:
                return False
            item = {key: event[key] for key in ("destination", "hook", "lesson")}
            if item not in self.record["declined"]:
                self.record["declined"].append(item)
        else:
            items = [
                item
                for item in self.record["consent"]
                if item["destination"] != event["destination"]
            ]
            items.append({key: event[key] for key in ("destination", "state")})
            self.record["consent"] = sorted(
                items, key=lambda item: item["destination"].encode()
            )
        return True


def passes(lesson: LessonDefinition, entry: Mapping[str, Any]) -> bool:
    if pending_checks(lesson, entry):
        return False
    return (
        "Explain back" not in lesson.sections
        or lesson.rubric is not None
        and entry.get("explain", {}).get("passed") is True
    )


def project_matches(course: CourseDefinition, project: Mapping[str, Any]) -> bool:
    kind = project["kind"]
    if kind in {"own", "starter"}:
        return kind in course.project
    source = project["source"]
    return source in course.project
