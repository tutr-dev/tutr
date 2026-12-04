"""Local quiz delivery state, separate from learning evidence and settlement."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from tutr._course.install import atomic_json, json_object
from tutr._storage.models import StoredView, refuse


@dataclass(frozen=True)
class QuizAttempt:
    key: str
    revision: int
    event_count: int
    snapshot: str
    generation: int
    lesson: str
    question: int
    answer: int
    correct: bool
    revisit: bool
    legacy: bool = False

    @property
    def context(self) -> tuple[str, int, str]:
        return self.snapshot, self.generation, self.lesson

    @property
    def advances(self) -> bool:
        return self.legacy or self.correct


def context(stored: StoredView) -> tuple[str, int, str] | None:
    position = stored.record["position"]
    if position is None:
        return None
    return stored.record["snapshot"], stored.record["generation"], position["lesson"]


def delivery(attempts: list[QuizAttempt], stored: StoredView) -> tuple[int, int | None]:
    active = context(stored)
    current = [item for item in attempts if item.context == active]
    retry_answer = current[-1].answer if current and not current[-1].advances else None
    return sum(item.advances for item in current), retry_answer


def read_attempts(path: Path) -> list[QuizAttempt]:
    """Fail closed on damage rather than silently repeating accepted questions."""
    if not path.exists():
        return []
    data = json_object(path)
    version = data.get("version")
    raw_attempts = data.get("attempts")
    if type(version) is not int or not isinstance(raw_attempts, list):
        refuse("recovery_required", "Quiz delivery state is malformed.")
    values = cast(list[Any], raw_attempts)
    if version == 1 and set(data) == {"version", "attempts"}:
        legacy_count = len(values)
    elif version == 2 and set(data) == {"version", "attempts", "legacy_count"}:
        legacy_count = data["legacy_count"]
        if type(legacy_count) is not int or not 0 <= legacy_count < len(values):
            refuse("recovery_required", "Quiz delivery state is malformed.")
    else:
        refuse("recovery_required", "Quiz delivery state is malformed.")
    attempts: list[QuizAttempt] = []
    keys: set[str] = set()
    for index, value in enumerate(values):
        attempt = _attempt(value, legacy=index < legacy_count)
        if attempt.key in keys or (
            attempts
            and (
                attempt.revision < attempts[-1].revision
                or attempt.event_count < attempts[-1].event_count
            )
        ):
            refuse("recovery_required", "Quiz delivery state is inconsistent.")
        keys.add(attempt.key)
        attempts.append(attempt)
    return attempts


def _attempt(value: Any, *, legacy: bool) -> QuizAttempt:
    from tutr._storage.store import KEY

    fields = {
        "key",
        "revision",
        "event_count",
        "snapshot",
        "generation",
        "lesson",
        "question",
        "answer",
        "correct",
        "revisit",
    }
    if not isinstance(value, dict):
        refuse("recovery_required", "Quiz delivery state is malformed.")
    value = cast(dict[str, Any], value)
    if set(value) != fields:
        refuse("recovery_required", "Quiz delivery state is malformed.")
    if (
        any(type(value[name]) is not str for name in ("key", "snapshot", "lesson"))
        or not KEY.fullmatch(value["key"])
        or not value["snapshot"]
        or not value["lesson"]
        or any(
            type(value[name]) is not int or value[name] < 0
            for name in ("revision", "event_count", "generation", "question", "answer")
        )
        or value["generation"] < 1
        or any(type(value[name]) is not bool for name in ("correct", "revisit"))
    ):
        refuse("recovery_required", "Quiz delivery state is malformed.")
    return QuizAttempt(**value, legacy=legacy)


def write_attempts(path: Path, attempts: list[QuizAttempt], *, root: Path) -> None:
    values: list[dict[str, Any]] = []
    for attempt in attempts:
        value = asdict(attempt)
        del value["legacy"]
        values.append(value)
    atomic_json(
        path,
        {
            "version": 2,
            "legacy_count": sum(item.legacy for item in attempts),
            "attempts": values,
        },
        root=root,
    )
