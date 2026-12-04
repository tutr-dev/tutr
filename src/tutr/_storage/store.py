"""Native-locked durable journal seam for the session engine.

This is an internal persistence interface. The session engine supplies learner
instruction and capability checks. Storage still derives passes and settlement;
it never accepts a replacement record, private submission or objective grade.
"""

import os
import re
import secrets
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from filelock import Timeout, UnixFileLock
from jsonschema import ValidationError

from tutr._course.context import retained_interpretation
from tutr._course.install import (
    atomic_json,
    json_object,
    paths,
    read_lock,
    safe_path,
    sync_directory,
    verify,
    workspace_root,
)
from tutr._schemas import validate_lock
from tutr._storage.events import LESSON_KINDS, pending_event, valid, writer_input
from tutr._storage.journal import Journal, append_bytes, preserve_tail, read_journal
from tutr._storage.models import Admission, Operation, StoredView, refuse
from tutr._storage.portable import progress_files, progress_repair
from tutr._storage.quiz import (
    QuizAttempt,
    context,
    delivery,
    read_attempts,
    write_attempts,
)
from tutr._storage.replay import Replay, project_matches
from tutr._storage.upgrade_inputs import (
    CapturedUpgrade,
    event_target,
    record_base,
    validate_capture,
    validate_descriptors,
)
from tutr.course import (
    ContractContext,
    CourseDefinition,
    CourseError,
    Finding,
    InstalledCourse,
    PreparedProject,
)
from tutr.upgrade import UpgradeBase, UpgradeTarget

KEY = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


class CourseStore:
    """Serialise internal events; calls across processes share one native lock."""

    def __init__(self, root: Path, name: str) -> None:
        self.root = root
        self.name = name
        self.directory: Path = safe_path(root, f".agents/records/{name}")
        self._findings: list[Finding] = []

    @classmethod
    def open(cls, workspace: str | os.PathLike[str], name: str) -> "CourseStore":
        root = workspace_root(workspace)
        if not NAME.fullmatch(name) or len(name) > 64:
            refuse("invalid_action", "Use an installed course name.")
        store = cls(root, name)
        with store._locked():
            store._load()
        return store

    @contextmanager
    def _locked(self):
        try:
            safe_path(self.root, ".agents").mkdir(exist_ok=True)
            mutex = safe_path(self.root, ".agents/courses.lock.mutex")
            with UnixFileLock(mutex, timeout=10):
                self.directory = safe_path(self.root, f".agents/records/{self.name}")
                self.directory.mkdir(parents=True, exist_ok=True)
                for name in (
                    "events.jsonl",
                    "record.json",
                    "events.partial",
                    "control.json",
                    "admissions.json",
                    "record.orphaned.json",
                    "quiz.json",
                ):
                    safe_path(
                        self.root, str((self.directory / name).relative_to(self.root))
                    )
                yield
        except Timeout:
            refuse("recovery_required", "Another process holds the writer lock.")
        except OSError as error:
            refuse(
                "recovery_required", f"Storage requires inspection: {error.strerror}."
            )

    def read(self) -> StoredView:
        with self._locked():
            replay, journal, _ = self._load()
            return self._view(replay, journal)

    def history(self, *, expected_revision: int) -> tuple[dict[str, Any], ...]:
        """Inspect bounded committed events at one validated projection revision."""
        with self._locked():
            _, journal, _ = self._load()
            if (
                type(expected_revision) is not int
                or expected_revision != journal.revision
            ):
                refuse("stale_revision", "Read state again before inspecting history.")
            return tuple(deepcopy(journal.events))

    def request_outcome(self, request_key: str) -> StoredView | None:
        """Return the original committed outcome, without redispatching a service."""
        with self._locked():
            replay, journal, admissions = self._load()
            event = next(
                (
                    item
                    for item in journal.events
                    if item.get("_tutr", {}).get("request_key") == request_key
                ),
                None,
            )
            if event is None:
                return None
            data = {
                key: value for key, value in event.items() if key not in {"at", "_tutr"}
            }
            return self._commit(
                data, replay, journal, admissions, journal.revision, request_key
            )

    def start(self, *, expected_revision: int, request_key: str) -> StoredView:
        with self._locked():
            replay, journal, admissions = self._load()
            if replay.transition is not None:
                first = next(
                    event
                    for event in journal.events
                    if event["kind"] == "course-started"
                )
                data = {
                    key: value
                    for key, value in first.items()
                    if key not in {"at", "_tutr"}
                }
            else:
                entry = self._installed_entry()
                course = verify(self.root, entry).course
                data = self._transition_event(course, entry, "course-started")
            return self._commit(
                data, replay, journal, admissions, expected_revision, request_key
            )

    def append(
        self, event: Mapping[str, Any], *, expected_revision: int, request_key: str
    ) -> StoredView:
        data = writer_input(event)
        if data["kind"] in {"course-started", "course-upgraded"} or "admission" in data:
            refuse("invalid_action", "Use the transition or admission controller.")
        if data.get("provenance") == "verified":
            refuse("unsupported_capability", "No protected verifier is configured.")
        with self._locked():
            replay, journal, admissions = self._load()
            if data["kind"] in LESSON_KINDS:
                original = next(
                    (
                        item
                        for item in journal.events
                        if item.get("_tutr", {}).get("request_key") == request_key
                    ),
                    None,
                )
                binding = replay.record if original is None else original
                data.update(
                    snapshot=binding.get("snapshot"),
                    generation=binding.get("generation"),
                )
            return self._commit(
                data, replay, journal, admissions, expected_revision, request_key
            )

    def check_request(self, request_key: str, *, expected_revision: int) -> None:
        """Reject reserved or concurrently committed keys before host dispatch."""
        if type(request_key) is not str or not KEY.fullmatch(request_key):
            refuse("invalid_action", "Use an opaque bounded request key.")
        with self._locked():
            _, journal, admissions = self._load()
            if (
                type(expected_revision) is not int
                or expected_revision != journal.revision
            ):
                refuse("stale_revision", "Read state before another action.")
            if any(
                item.get("_tutr", {}).get("request_key") == request_key
                for item in journal.events
            ):
                refuse(
                    "request_conflict", "Inspect the committed request before dispatch."
                )
            self._check_reservation(admissions, request_key)

    def _check_reservation(
        self,
        admissions: Mapping[str, Any],
        request_key: str,
        admission: Admission | None = None,
    ) -> None:
        if any(item.key == request_key for item in self._quiz_attempts()):
            refuse("request_conflict", "The request key already names a quiz answer.")
        for occurrence, binding in admissions.items():
            if not isinstance(binding, dict):
                refuse("recovery_required", "Admission authority is malformed.")
            bounded = cast(dict[str, Any], binding)
            if bounded.get("request_key") == request_key and (
                admission is None or occurrence != admission.occurrence
            ):
                refuse(
                    "invalid_admission",
                    "This key is reserved for an admitted operation; inspect state.",
                )

    def _quiz_attempts(self) -> list[QuizAttempt]:
        return read_attempts(self.directory / "quiz.json")

    def quiz_delivery(self, stored: StoredView) -> tuple[int, int | None]:
        """Read the current question index and any option to reteach."""
        with self._locked():
            self._load()
            return delivery(self._quiz_attempts(), stored)

    def answer_quiz(
        self, question: int, answer: int, *, expected_revision: int, request_key: str
    ) -> tuple[StoredView, QuizAttempt, bool]:
        """Atomically accept the next answer, or replay one accepted request."""
        if type(request_key) is not str or not KEY.fullmatch(request_key):
            refuse("invalid_action", "Use an opaque bounded request key.")
        if type(question) is not int or type(answer) is not int:
            refuse("invalid_action", "Select integer quiz question and option indices.")
        with self._locked():
            replay, journal, admissions = self._load()
            attempts = self._quiz_attempts()
            prior = next((item for item in attempts if item.key == request_key), None)
            if prior is not None:
                if (question, answer) != (prior.question, prior.answer):
                    refuse("request_conflict", "The key already names another answer.")
                original = Replay(
                    self._resolve,
                    lambda item, generation: self._authority(
                        item, generation, admissions
                    ),
                )
                if prior.event_count > len(journal.events):
                    refuse("recovery_required", "Quiz request history is missing.")
                for event in journal.events[: prior.event_count]:
                    original.apply(event)
                stored = self._view(original, journal, revision=prior.revision)
                if context(stored) != prior.context or (
                    stored.record["position"]["step"] != "review"
                ):
                    refuse("recovery_required", "Quiz request history is inconsistent.")
                return stored, prior, True
            if any(
                item.get("_tutr", {}).get("request_key") == request_key
                for item in journal.events
            ):
                refuse("request_conflict", "The key already names another action.")
            self._check_reservation(admissions, request_key)
            if (
                type(expected_revision) is not int
                or expected_revision != journal.revision
            ):
                refuse("stale_revision", "Read committed state before another action.")
            stored = self._view(replay, journal)
            attempt = self._quiz_answer(
                stored,
                attempts,
                question,
                answer,
                request_key,
                event_count=len(journal.events),
            )
            write_attempts(
                self.directory / "quiz.json", [*attempts, attempt], root=self.root
            )
            return stored, attempt, False

    @staticmethod
    def _quiz_answer(
        stored: StoredView,
        attempts: list[QuizAttempt],
        question: int,
        answer: int,
        key: str,
        *,
        event_count: int,
        legacy: bool = False,
    ) -> QuizAttempt:
        from tutr._engine.views import current_lesson, legal

        course = stored.course
        if course is None or "AnswerQuiz" not in legal(course, stored.record):
            refuse("invalid_action", "The action is not legal at this position.")
        lesson = current_lesson(course, stored.record)
        assert lesson is not None
        if type(question) is not int or not 0 <= question < len(lesson.quiz):
            refuse("invalid_action", "Select a declared quiz question.")
        previous = [item for item in attempts if item.context == context(stored)]
        if question != sum(item.advances for item in previous):
            refuse("invalid_action", "Answer the current quiz question first.")
        definition = lesson.quiz[question]
        if type(answer) is not int or not 0 <= answer < len(definition.options):
            refuse("invalid_action", "Select a declared quiz option.")
        correct = answer == definition.answer
        revisit = (
            sum(not item.correct for item in previous) + (not correct) >= 2
            if legacy
            else not correct
        )
        return QuizAttempt(
            key=key,
            revision=stored.revision,
            event_count=event_count,
            snapshot=course.identity,
            generation=stored.record["generation"],
            lesson=lesson.id,
            question=question,
            answer=answer,
            correct=correct,
            revisit=revisit,
            legacy=legacy,
        )

    def _validate_quiz_history(
        self,
        attempts: list[QuizAttempt],
        prefixes: Mapping[int, StoredView],
        journal: Journal,
        admissions: Mapping[str, Any],
    ) -> None:
        if not attempts:
            return
        reserved = {
            event["_tutr"].get("request_key")
            for event in journal.events
            if event.get("_tutr") is not None
        }
        for binding in admissions.values():
            if not isinstance(binding, dict):
                refuse("recovery_required", "Admission authority is malformed.")
            key = cast(dict[str, Any], binding).get("request_key")
            if isinstance(key, str):
                reserved.add(key)
        earlier: list[QuizAttempt] = []
        for attempt in attempts:
            prefix = self._quiz_history_prefix(attempt, prefixes, journal)
            if attempt.key in reserved:
                refuse("recovery_required", "Quiz request history is inconsistent.")
            try:
                expected = self._quiz_answer(
                    prefix,
                    earlier,
                    attempt.question,
                    attempt.answer,
                    attempt.key,
                    event_count=attempt.event_count,
                    legacy=attempt.legacy,
                )
            except CourseError as error:
                if error.code != "invalid_action":
                    raise
                refuse("recovery_required", "Quiz question binding is inconsistent.")
            if attempt != expected:
                refuse("recovery_required", "Quiz feedback binding is inconsistent.")
            earlier.append(attempt)

    @staticmethod
    def _quiz_history_prefix(
        attempt: QuizAttempt, prefixes: Mapping[int, StoredView], journal: Journal
    ) -> StoredView:
        prefix = prefixes.get(attempt.event_count)
        if prefix is None:
            refuse("recovery_required", "Quiz request history is missing.")
        # Invalid complete lines retain revisions without adding accepted events.
        latest = (
            max(prefix.revision, journal.event_lines[attempt.event_count] - 1)
            if attempt.event_count < len(journal.events)
            else journal.revision
        )
        if not prefix.revision <= attempt.revision <= latest:
            refuse("recovery_required", "Quiz request revision is inconsistent.")
        return replace(prefix, revision=attempt.revision)

    def choose_project(
        self,
        installed: InstalledCourse,
        *,
        choice: str,
        destination: str | None,
        expected_revision: int,
        request_key: str,
    ) -> StoredView:
        """Prepare and record one project while excluding competing writers."""
        from tutr._course.prepare import project as prepare_project

        with self._locked():
            replay, journal, admissions = self._load()
            if (
                type(expected_revision) is not int
                or expected_revision != journal.revision
            ):
                refuse("stale_revision", "Read state before preparing project files.")
            if (
                replay.course is None
                or replay.record["project"] is not None
                or installed.workspace != self.root
                or installed.course.identity != replay.course.identity
                or installed.course.context != replay.course.context
            ):
                refuse(
                    "invalid_action", "The project selection is no longer applicable."
                )
            if type(request_key) is not str or not KEY.fullmatch(request_key):
                refuse("invalid_action", "Use an opaque bounded request key.")
            if any(
                item.get("_tutr", {}).get("request_key") == request_key
                for item in journal.events
            ):
                refuse(
                    "request_conflict",
                    "Inspect the committed request before preparing files.",
                )
            self._check_reservation(admissions, request_key)

            def preflight(prepared: PreparedProject) -> None:
                pending_event(
                    {
                        "kind": "project-chosen",
                        "project": self._project_fields(prepared),
                    },
                    journal.revision + 1,
                    request_key,
                    current=True,
                )

            prepared = prepare_project(
                installed,
                choice=choice,
                destination=destination,
                before_write=preflight,
            )
            project = self._project_fields(prepared)
            return self._commit(
                {"kind": "project-chosen", "project": project},
                replay,
                journal,
                admissions,
                expected_revision,
                request_key,
            )

    def _project_fields(self, prepared: PreparedProject) -> dict[str, Any]:
        project: dict[str, Any] = {
            "kind": prepared.kind,
            "path": prepared.root.relative_to(self.root).as_posix(),
        }
        if prepared.source is not None:
            project["source"] = prepared.source
        if prepared.commit is not None:
            project["commit"] = prepared.commit
        return project

    def _installed_entry(self) -> dict[str, Any]:
        lock = read_lock(self.root)
        entry = next(
            (entry for entry in lock["courses"] if entry["name"] == self.name), None
        )
        if entry is None:
            refuse("recovery_required", "The course has no installation pin.")
        return entry

    def _retained_context(self, digest: str) -> ContractContext:
        _, provenance = paths(self.root, self.name, digest)
        if not provenance.is_file():
            refuse(
                "recovery_required",
                f"missing retained Tutr context for {digest}; "
                "supply the original installation context",
                "req-record-replay-data",
            )
        try:
            context = retained_interpretation(json_object(provenance))
        except CourseError:
            context = None
        if context is None:
            refuse(
                "recovery_required",
                f"unsupported retained Tutr context for {digest}; "
                "supply the original installation context",
                "req-record-replay-data",
            )
        return context

    def _resolve(self, event: Mapping[str, Any]) -> CourseDefinition:
        digest = (
            event.get("snapshot") if event["kind"] == "course-started" else event["to"]
        )
        if not isinstance(digest, str):
            refuse("recovery_required", "Committed snapshot identity is malformed.")
        _, provenance = paths(self.root, self.name, digest)
        if not provenance.is_file():
            refuse(
                "recovery_required",
                f"missing retained Tutr context for {digest}; "
                "supply the original installation context",
                "req-record-replay-data",
            )
        entry = {
            "name": self.name,
            "identity": digest,
            "version": event["version"],
            "source": event["source"],
        }
        if entry["version"] is None:
            entry.pop("version")
        entry["profile"] = event.get("profile")
        if "commit" in event:
            entry["commit"] = event["commit"]
        try:
            course = verify(self.root, entry).course
        except CourseError as error:
            if error.code == "recovery_required":
                raise
            refuse(
                "recovery_required",
                f"Required snapshot {digest} is unusable.",
                "req-record-replay-data",
            )
        if event.get("course", self.name) != self.name:
            refuse("recovery_required", "Committed course name differs from its store.")
        return course

    def _admissions(self) -> dict[str, Any]:
        path = self.directory / "admissions.json"
        if not path.exists():
            return {}
        data = json_object(path)
        if data.get("version") != 1 or not isinstance(data.get("bindings"), dict):
            refuse("recovery_required", "Admission authority is malformed.")
        return data["bindings"]

    def _load(self) -> tuple[Replay, Journal, dict[str, Any]]:
        event_path = self.directory / "events.jsonl"
        record_path = self.directory / "record.json"
        control_path = self.directory / "control.json"
        if not event_path.exists() and record_path.exists():
            orphan = self.directory / "record.orphaned.json"
            if not orphan.exists():
                with orphan.open("xb") as output:
                    output.write(record_path.read_bytes())
                    output.flush()
                    os.fsync(output.fileno())
                sync_directory(self.directory)
            refuse(
                "recovery_required",
                "Committed history is missing; preserved orphan record.",
            )
        admissions = self._admissions()
        # The event parser uses retained installation policy, never a caller label.
        # A preliminary shape parse never supplies interpretation authority.
        journal = read_journal(event_path, current=False)
        replay = Replay(
            self._resolve,
            lambda event, generation: self._authority(event, generation, admissions),
        )
        attempts = self._quiz_attempts()
        wanted = {attempt.event_count for attempt in attempts}
        prefixes: dict[int, StoredView] = {}
        if 0 in wanted:
            prefixes[0] = self._view(replay, journal, revision=0)
        accepted: list[dict[str, Any]] = []
        accepted_lines: list[int] = []
        prefix_revision = 0
        for event, event_line in zip(journal.events, journal.event_lines, strict=True):
            context = replay.course.context if replay.course is not None else None
            applicable_start = (
                event["kind"] == "course-started" and replay.course is None
            )
            applicable_upgrade = (
                event["kind"] == "course-upgraded"
                and replay.course is not None
                and event["from"] == replay.record["snapshot"]
                and event["to"] != event["from"]
            )
            if applicable_start or applicable_upgrade:
                digest = event["snapshot"] if applicable_start else event["to"]
                context = self._retained_context(digest)
            current = context is not None
            if not valid(event, current=current):
                if journal.unterminated and event is journal.events[-1]:
                    raw = event_path.read_bytes()
                    tail = raw.rsplit(b"\n", 1)[-1]
                    preserve_tail(event_path, tail, len(raw) - len(tail))
                    journal.unterminated = False
                    journal.line_count -= 1
                    journal.findings.append(
                        Finding(
                            "interrupted-write",
                            "events.jsonl",
                            "Preserved an interrupted append.",
                        )
                    )
                else:
                    journal.findings.append(
                        Finding(
                            "invalid-event",
                            "events.jsonl",
                            "Preserved a line invalid under its original context.",
                        )
                    )
                continue
            accepted.append(event)
            accepted_lines.append(event_line)
            raw_metadata = event.get("_tutr")
            if raw_metadata is not None and not isinstance(raw_metadata, dict):
                refuse("recovery_required", "Invalid request metadata.")
            metadata = cast(dict[str, Any] | None, raw_metadata)
            if metadata is not None and (
                set(metadata) != {"revision", "request_key"}
                or type(metadata.get("revision")) is not int
                or metadata["revision"] < 1
                or not isinstance(metadata.get("request_key"), str)
                or not KEY.fullmatch(metadata["request_key"])
            ):
                refuse(
                    "recovery_required",
                    "Committed journal ordering is missing or damaged.",
                )
            if not replay.apply(event) and event["kind"] in LESSON_KINDS:
                journal.findings.append(
                    Finding(
                        "event-not-applied",
                        "events.jsonl",
                        "Event does not apply to current state.",
                    )
                )
            prefix_revision = max(
                prefix_revision,
                event_line,
                metadata["revision"] if metadata is not None else 0,
            )
            if len(accepted) in wanted:
                prefixes[len(accepted)] = self._view(
                    replay, journal, revision=prefix_revision
                )
        journal.events = accepted
        journal.event_lines = accepted_lines
        self._validate_quiz_history(attempts, prefixes, journal, admissions)
        if control_path.exists():
            control = json_object(control_path)
            if (
                type(control.get("revision")) is not int
                or control["revision"] > journal.revision
                or (
                    "line_count" in control
                    and (
                        type(control["line_count"]) is not int
                        or control["line_count"] > journal.line_count
                    )
                )
            ):
                refuse(
                    "recovery_required",
                    "Committed journal history was lost or truncated.",
                )
        if not journal.events and journal.line_count == 0:
            if record_path.exists():
                saved = json_object(record_path)
                if saved.get("generation", 0) != 0:
                    refuse(
                        "recovery_required", "Committed history is empty or truncated."
                    )
            verify(self.root, self._installed_entry())
            self._remember(journal.findings)
            return replay, journal, admissions
        # Verify every required source and output path before derived writes.
        portable = (
            progress_files(self.root, replay.course, replay.record)
            if replay.course is not None
            else None
        )
        with progress_repair(self.root, portable) as repair_portable:
            if replay.transition is not None:
                self._repair_lock(replay)
            self._repair_record(replay, journal)
            repair_portable()
            atomic_json(
                control_path,
                {"revision": journal.revision, "line_count": journal.line_count},
                root=self.root,
            )
        self._remember(journal.findings)
        return replay, journal, admissions

    def _authority(
        self, event: Mapping[str, Any], generation: int, admissions: Mapping[str, Any]
    ) -> str:
        occurrence = event["admission"]["occurrence"]
        binding = admissions.get(occurrence)
        if not isinstance(binding, dict):
            refuse(
                "recovery_required",
                "Original committed admission authority is missing.",
            )
        binding = cast(dict[str, Any], binding)
        if binding.get("profile") != "host-attested":
            refuse(
                "recovery_required",
                "Original admission profile authority is missing or changed.",
            )
        target = event.get("call", event.get("check", "explain-back"))
        if (
            binding.get("course") != self.name
            or binding.get("snapshot") != event["snapshot"]
            or binding.get("generation") != generation
            or binding.get("lesson") != event["lesson"]
            or binding.get("operation") != event["admission"]["operation"]
            or binding.get("target") != target
            or binding.get("revision") != event.get("_tutr", {}).get("revision", 0) - 1
            or binding.get("state") == "cancelled"
        ):
            return "rejected"
        return "host-attested"

    def _repair_lock(self, replay: Replay) -> None:
        assert replay.transition is not None
        assert replay.course is not None
        event = replay.transition
        course = replay.course
        entry: dict[str, Any] = {
            "name": self.name,
            "version": course.summary.get("version"),
            "identity": course.identity,
            "source": event["source"],
        }
        if "commit" in event:
            entry["commit"] = event["commit"]
        if entry["version"] is None:
            entry.pop("version")
        entry["profile"] = course.context.profile
        self._check_lock_entry(entry)
        lock = read_lock(self.root)
        previous = next(
            (item for item in lock["courses"] if item["name"] == self.name), None
        )
        if previous != entry:
            # A newer lock with no corresponding committed transition is lost history,
            # unless its identity is a retained earlier segment of this replay.
            known = {segment["snapshot"] for segment in replay.record["history"]}
            known.add(course.identity)
            if previous is not None and previous["identity"] not in known:
                refuse(
                    "recovery_required",
                    "Lock names an unrecorded committed transition.",
                )
            lock["courses"] = sorted(
                [item for item in lock["courses"] if item["name"] != self.name]
                + [entry],
                key=lambda item: item["name"],
            )
            atomic_json(
                safe_path(self.root, ".agents/courses.lock"), lock, root=self.root
            )

    def _check_lock_entry(self, entry: dict[str, Any]) -> None:
        """Validate the complete prospective pin before dependent writes."""
        lock = read_lock(self.root)
        lock["courses"] = sorted(
            [item for item in lock["courses"] if item["name"] != self.name] + [entry],
            key=lambda item: item["name"],
        )
        try:
            validate_lock(lock)
        except ValidationError:
            refuse("recovery_required", "The prospective course lock is malformed.")

    def _repair_record(self, replay: Replay, journal: Journal) -> None:
        path = self.directory / "record.json"
        try:
            saved = json_object(path) if path.exists() else None
        except CourseError:
            saved = None
        if saved != replay.record:
            atomic_json(path, replay.record, root=self.root)
            journal.findings.append(
                Finding(
                    "record-rebuilt",
                    "record.json",
                    "Rebuilt the projection from committed events.",
                )
            )

    def _remember(self, findings: list[Finding]) -> None:
        for finding in findings:
            if finding not in self._findings:
                self._findings.append(finding)

    def _view(
        self,
        replay: Replay,
        journal: Journal,
        *,
        event: dict[str, Any] | None = None,
        revision: int | None = None,
    ) -> StoredView:
        return StoredView(
            journal.revision if revision is None else revision,
            deepcopy(replay.record),
            tuple(self._findings),
            deepcopy(event),
            course=replay.course,
            activity=tuple(replay.activity),
            milestones=replay.milestones(),
        )

    def _commit(
        self,
        data: dict[str, Any],
        replay: Replay,
        journal: Journal,
        admissions: dict[str, Any],
        expected_revision: int,
        request_key: str,
        *,
        admission: Admission | None = None,
        target_course: CourseDefinition | None = None,
        retain: Callable[[], None] | None = None,
    ) -> StoredView:
        if type(request_key) is not str or not KEY.fullmatch(request_key):
            refuse("invalid_action", "Use an opaque bounded request key.")
        for event in journal.events:
            if event.get("_tutr", {}).get("request_key") == request_key:
                original = {
                    key: value
                    for key, value in event.items()
                    if key not in {"at", "_tutr"}
                }
                if original != data:
                    refuse(
                        "request_conflict",
                        "The request key already names another outcome.",
                    )
                original_replay = Replay(
                    self._resolve,
                    lambda item, generation: self._authority(
                        item, generation, admissions
                    ),
                )
                for original_event in journal.events:
                    original_replay.apply(original_event)
                    if original_event is event:
                        break
                return self._view(
                    original_replay,
                    journal,
                    event=event,
                    revision=event["_tutr"]["revision"],
                )
        self._check_reservation(admissions, request_key, admission)
        if type(expected_revision) is not int or expected_revision != journal.revision:
            refuse("stale_revision", "Read committed state before another mutation.")
        position = replay.record["position"]
        if (
            position is not None
            and position["step"] == "review"
            and data["kind"] in {"step-entered", "lesson-completed", "lesson-skipped"}
        ):
            _, retry_answer = delivery(
                self._quiz_attempts(), self._view(replay, journal)
            )
            if retry_answer is not None:
                refuse(
                    "invalid_action",
                    "Answer the quiz question correctly before leaving review.",
                )
        current = True
        event, payload = pending_event(
            data, journal.revision + 1, request_key, current=current
        )
        # Evaluate against a detached projection before the durable commit point.
        candidate = Replay(
            lambda value: (
                target_course
                if value is event and target_course is not None
                else self._resolve(value)
            ),
            lambda value, generation: self._authority(value, generation, admissions),
        )
        for previous in journal.events:
            candidate.apply(previous)
        if not candidate.apply(event):
            refuse(
                "invalid_action",
                "The event does not apply to the current course state.",
            )
        assert candidate.course is not None
        portable = progress_files(self.root, candidate.course, candidate.record)
        with progress_repair(self.root, portable) as repair_portable:
            if retain is not None:
                retain()
            append_bytes(
                self.directory / "events.jsonl",
                payload,
                unterminated=journal.unterminated,
            )
            journal.events.append(event)
            journal.line_count += 1
            self._repair_lock(candidate)
            atomic_json(
                self.directory / "record.json", candidate.record, root=self.root
            )
            repair_portable()
            atomic_json(
                self.directory / "control.json",
                {"revision": journal.revision, "line_count": journal.line_count},
                root=self.root,
            )
        return self._view(candidate, journal, event=event)

    def _transition_event(
        self, course: CourseDefinition, entry: Mapping[str, Any], kind: str
    ) -> dict[str, Any]:
        event = {
            "kind": kind,
            "source": entry["source"],
            "version": course.summary.get("version"),
        }
        if kind == "course-started":
            event.update(course=self.name, snapshot=course.identity)
        else:
            event["to"] = course.identity
        if "commit" in entry:
            event["commit"] = entry["commit"]
        event["profile"] = course.context.profile
        return event

    def admit(
        self,
        operation: Operation,
        *,
        lesson: str,
        target: str,
        expected_revision: int,
        request_key: str | None = None,
    ) -> Admission:
        """Persist a random original binding before host dispatch; no private input."""
        with self._locked():
            replay, journal, admissions = self._load()
            if (
                type(expected_revision) is not int
                or expected_revision != journal.revision
            ):
                refuse("stale_revision", "Read current state before admission.")
            if request_key is not None:
                if type(request_key) is not str or not KEY.fullmatch(request_key):
                    refuse("invalid_action", "Use an opaque bounded request key.")
                self._check_reservation(admissions, request_key)
            if replay.record["profile"] != "host-attested":
                refuse(
                    "unsupported_capability",
                    "Only host-attested admissions are configured.",
                )
            if replay.course is None or lesson not in replay.record["lessons"]:
                refuse("invalid_admission", "The lesson has not started.")
            definition = next(
                (item for item in replay.course.lessons if item.id == lesson), None
            )
            if definition is None:
                refuse("invalid_admission", "The lesson is undeclared.")
            if operation == "call":
                eligible = target in {item.id for item in definition.calls} and any(
                    item["id"] == target
                    and item["lesson"] == lesson
                    and item["state"] == "open"
                    for item in replay.record["calls"]
                )
            elif operation == "check":
                eligible = target in {item.id for item in definition.checks}
            elif operation == "explain":
                eligible = (
                    target == "explain-back"
                    and definition.rubric is not None
                    and replay.record["position"] == {"lesson": lesson, "step": target}
                )
            else:
                eligible = False
            if not eligible:
                refuse(
                    "invalid_admission",
                    "The operation does not match a current declared attempt.",
                )
            occurrence = secrets.token_urlsafe(24)
            admissions[occurrence] = {
                "course": self.name,
                "snapshot": replay.record["snapshot"],
                "generation": replay.record["generation"],
                "lesson": lesson,
                "operation": operation,
                "target": target,
                "revision": journal.revision,
                "profile": replay.course.context.profile,
                "state": "pending",
            }
            if request_key is not None:
                admissions[occurrence]["request_key"] = request_key
            self._save_admissions(admissions)
            return Admission(occurrence)

    def validate_admission(self, admission: Admission) -> None:
        """Refuse cancelled or changed work immediately before external dispatch.

        The lock is released before host execution. Submit validates again so a
        cancellation or upgrade during execution cannot commit a late result.
        """
        with self._locked():
            replay, journal, admissions = self._load()
            if type(admission) is not Admission:
                refuse("invalid_admission", "Use a runner-issued admission.")
            binding = admissions.get(admission.occurrence)
            if not isinstance(binding, dict):
                refuse("invalid_admission", "The admission is unknown.")
            self._validate_pending(
                cast(dict[str, Any], binding), replay, journal.revision
            )

    @staticmethod
    def _validate_pending(
        binding: Mapping[str, Any], replay: Replay, revision: int
    ) -> None:
        if (
            binding["state"] != "pending"
            or binding["revision"] != revision
            or binding["snapshot"] != replay.record["snapshot"]
            or binding["generation"] != replay.record["generation"]
            or binding["profile"] != replay.record["profile"]
        ):
            refuse(
                "invalid_admission",
                "The admission is stale, consumed or cancelled.",
            )

    def submit(
        self, admission: Admission, outcome: Mapping[str, Any], *, request_key: str
    ) -> StoredView:
        """Commit only bounded reported outcomes against the original binding."""
        with self._locked():
            replay, journal, admissions = self._load()
            if type(admission) is not Admission:
                refuse("invalid_admission", "Use a runner-issued admission.")
            binding = admissions.get(admission.occurrence)
            if not isinstance(binding, dict):
                refuse("invalid_admission", "The admission is unknown.")
            binding = cast(dict[str, Any], binding)
            data = self._outcome(admission, binding, outcome)
            existing = next(
                (
                    event
                    for event in journal.events
                    if event.get("_tutr", {}).get("request_key") == request_key
                ),
                None,
            )
            if existing is not None:
                return self._commit(
                    data, replay, journal, admissions, binding["revision"], request_key
                )
            reserved = binding.get("request_key")
            if reserved is not None and (
                reserved != request_key
                or ("outcome" in binding and binding["outcome"] != dict(outcome))
            ):
                refuse(
                    "invalid_admission"
                    if reserved != request_key
                    else "request_conflict",
                    "The admission already names a different bounded outcome.",
                )
            self._validate_pending(binding, replay, journal.revision)
            if type(request_key) is not str or not KEY.fullmatch(request_key):
                refuse("invalid_action", "Use an opaque bounded request key.")
            pending_event(data, journal.revision + 1, request_key, current=True)
            binding.update(request_key=request_key, outcome=dict(outcome))
            self._save_admissions(admissions)
            return self._commit(
                data,
                replay,
                journal,
                admissions,
                binding["revision"],
                request_key,
                admission=admission,
            )

    def _outcome(
        self,
        admission: Admission,
        binding: Mapping[str, Any],
        outcome: Mapping[str, Any],
    ) -> dict[str, Any]:
        operation = binding["operation"]
        data = {
            "lesson": binding["lesson"],
            "snapshot": binding["snapshot"],
            "generation": binding["generation"],
        }
        marker = {"occurrence": admission.occurrence, "operation": operation}
        if operation == "call":
            if (
                set(outcome) != {"by"}
                or type(outcome.get("by")) is not str
                or outcome["by"] not in {"learner", "tutor", "unverified"}
            ):
                refuse(
                    "invalid_action",
                    "A call outcome contains only bounded attribution.",
                )
            data.update(kind="call-decided", call=binding["target"], by=outcome["by"])
            if outcome["by"] == "unverified":
                data.update(by="learner", provenance="unverified")
            elif outcome["by"] == "learner":
                data.update(provenance="host-attested", admission=marker)
        elif operation == "check":
            if (
                set(outcome) - {"result", "evidence", "detail"}
                or "result" not in outcome
            ):
                refuse(
                    "invalid_action",
                    "A check outcome contains only result, evidence kind "
                    "and optional observation detail.",
                )
            data.update(kind="check-run", check=binding["target"], **dict(outcome))
            if outcome["result"] in {"pass", "fail"}:
                data["admission"] = marker
        else:
            if set(outcome) != {"met", "of"}:
                refuse(
                    "invalid_action",
                    "A judgement contains only bounded criterion counts.",
                )
            data.update(kind="explain-judged", admission=marker, **dict(outcome))
        return data

    def _save_admissions(self, admissions: Mapping[str, Any]) -> None:
        atomic_json(
            self.directory / "admissions.json",
            {"version": 1, "bindings": admissions},
            root=self.root,
        )

    def resume(self) -> StoredView:
        """Cancel unfinished operations at the explicit restart boundary."""
        with self._locked():
            replay, journal, admissions = self._load()
            committed = {
                event.get("_tutr", {}).get("request_key") for event in journal.events
            }
            changed = False
            for binding in admissions.values():
                if (
                    binding["state"] == "pending"
                    and binding.get("request_key") not in committed
                ):
                    binding["state"] = "cancelled"
                    changed = True
            if changed:
                self._save_admissions(admissions)
            return self._view(replay, journal)

    def _upgrade_retry(
        self,
        base: UpgradeBase | None,
        target: UpgradeTarget | None,
        replay: Replay,
        journal: Journal,
        admissions: dict[str, Any],
        expected_revision: int,
        request_key: str,
        *,
        context: ContractContext | None = None,
    ) -> StoredView | None:
        original = Replay(
            self._resolve,
            lambda item, generation: self._authority(item, generation, admissions),
        )
        revision = 0
        for event in journal.events:
            if event.get("_tutr", {}).get("request_key") == request_key:
                if event["kind"] != "course-upgraded":
                    refuse("request_conflict", "This key names another operation.")
                if (
                    base is not None
                    and base != record_base(original.record, revision)
                    or target is not None
                    and target != event_target(self.name, event)
                    or context is not None
                    and context.profile != event["profile"]
                    or expected_revision != revision
                ):
                    refuse("request_conflict", "The key names another upgrade payload.")
                data = {
                    key: value
                    for key, value in event.items()
                    if key not in {"at", "_tutr"}
                }
                return self._commit(
                    data, replay, journal, admissions, expected_revision, request_key
                )
            original.apply(event)
            revision = max(revision, event.get("_tutr", {}).get("revision", 0))
        return None

    def upgrade_prepared(
        self,
        base: UpgradeBase,
        target: UpgradeTarget,
        *,
        prepared: CapturedUpgrade | None = None,
        expected_revision: int,
        request_key: str,
    ) -> StoredView:
        """Accept captured preview bytes, or replay a fully bound committed retry."""
        validate_descriptors(base, target)
        self._upgrade_arguments(expected_revision, request_key)
        if expected_revision != base.revision:
            refuse("stale_revision", "Acceptance must use the preview base revision.")
        with self._locked():
            replay, journal, admissions = self._load()
            retry = self._upgrade_retry(
                base,
                target,
                replay,
                journal,
                admissions,
                expected_revision,
                request_key,
            )
            if retry is not None:
                return retry
            if replay.course is None:
                refuse("invalid_action", "Start the installed course before upgrading.")
            if base != record_base(replay.record, journal.revision):
                refuse("stale_revision", "Read and preview the current upgrade base.")
            if prepared is None:
                refuse("invalid_action", "Prepare this upgrade before accepting it.")
            captured = validate_capture(prepared, target)
            if target.profile != "host-attested":
                refuse(
                    "unsupported_capability", "No protected upgrade authority exists."
                )
            return self._upgrade_captured(
                captured, replay, journal, admissions, expected_revision, request_key
            )

    @staticmethod
    def _upgrade_arguments(expected_revision: int, request_key: str) -> None:
        if type(request_key) is not str or not KEY.fullmatch(request_key):
            refuse("invalid_action", "Use an opaque bounded request key.")
        if type(expected_revision) is not int:
            refuse("stale_revision", "Use the exact committed revision for upgrading.")

    def _upgrade_captured(
        self,
        captured: CapturedUpgrade,
        replay: Replay,
        journal: Journal,
        admissions: dict[str, Any],
        expected_revision: int,
        request_key: str,
    ) -> StoredView:
        from tutr._course.sources import ResolvedSource
        from tutr._storage.transitions import retain_target

        course = captured.course
        assert replay.course is not None
        if expected_revision != journal.revision:
            refuse("stale_revision", "Read committed state before upgrading.")
        self._check_reservation(admissions, request_key)
        if course.summary["name"] != self.name:
            refuse("invalid_action", "An upgrade must retain the course name.")
        if replay.record["project"] is not None and not project_matches(
            course, replay.record["project"]
        ):
            refuse(
                "invalid_action", "The target no longer offers the selected project."
            )
        if course.identity == replay.record["snapshot"]:
            if course.context != replay.course.context:
                refuse("invalid_context", "A profile change requires a new snapshot.")
            return self._view(replay, journal)
        entry: dict[str, Any] = {
            "source": captured.source,
            "name": self.name,
            "identity": course.identity,
            "profile": course.context.profile,
        }
        if course.summary.get("version") is not None:
            entry["version"] = course.summary["version"]
        if captured.commit is not None:
            entry["commit"] = captured.commit
        data = self._transition_event(course, entry, "course-upgraded")
        data["from"] = replay.record["snapshot"]
        pending_event(data, journal.revision + 1, request_key, current=True)
        self._check_lock_entry(entry)
        source = ResolvedSource(
            dict(captured.entries), self.name, captured.source, captured.commit
        )
        return self._commit(
            data,
            replay,
            journal,
            admissions,
            expected_revision,
            request_key,
            target_course=course,
            retain=lambda: retain_target(self.root, self.name, course, source, entry),
        )

    def upgrade(
        self,
        source: str | os.PathLike[str],
        *,
        context: ContractContext | None = None,
        expected_revision: int,
        request_key: str,
    ) -> StoredView:
        """Compatibility source API; use prepared acceptance for offline retries.

        Local pins retain only the label "local", not the original selector.
        This wrapper must resolve again to distinguish a changed target payload.
        """
        from tutr._course.context import supported
        from tutr._course.reader import read_entries
        from tutr._course.sources import resolve
        from tutr._storage.upgrade_inputs import ValidatedUpgrade

        self._upgrade_arguments(expected_revision, request_key)
        if context is not None:
            supported(context)
        with self._locked():
            replay, journal, admissions = self._load()
            previous = next(
                (
                    item
                    for item in journal.events
                    if item.get("_tutr", {}).get("request_key") == request_key
                ),
                None,
            )
            if previous is None:
                if expected_revision != journal.revision:
                    refuse("stale_revision", "Read committed state before upgrading.")
                self._check_reservation(admissions, request_key)
            else:
                selector = os.fspath(source)
                provenance = (
                    selector if selector.startswith(("gh:", "git+")) else "local"
                )
                if (
                    previous["kind"] != "course-upgraded"
                    or previous["source"] != provenance
                ):
                    refuse(
                        "request_conflict",
                        "This key names another operation or source.",
                    )
            if replay.course is None:
                refuse("invalid_action", "Start the installed course before upgrading.")
            resolved = resolve(os.fspath(source))
            course = read_entries(resolved.entries, resolved.name, context=context)
            target = UpgradeTarget(
                course=course.summary["name"],
                snapshot=course.identity,
                version=course.summary.get("version"),
                source=resolved.source,
                commit=resolved.commit,
                profile=course.context.profile,
            )
            retry = self._upgrade_retry(
                None,
                target,
                replay,
                journal,
                admissions,
                expected_revision,
                request_key,
                context=context,
            )
            if retry is not None:
                return retry
            captured = ValidatedUpgrade(
                course, dict(resolved.entries), resolved.source, resolved.commit
            )
            return self._upgrade_captured(
                captured, replay, journal, admissions, expected_revision, request_key
            )
