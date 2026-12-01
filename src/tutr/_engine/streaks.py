"""Count consecutive days of committed learning activity."""

from collections.abc import Iterable
from datetime import UTC, date, datetime, tzinfo

from tutr._engine.models import Streak


def measure_streak(
    activity: Iterable[datetime],
    *,
    timezone: tzinfo | None,
    now: datetime | None,
) -> Streak:
    now = datetime.now(UTC) if now is None else now
    today = now.astimezone(timezone).date()
    days = {at.astimezone(timezone).date() for at in activity if at <= now}
    previous: date | None = None
    run = longest = 0
    for day in sorted(days):
        run = run + 1 if previous is not None and (day - previous).days == 1 else 1
        longest = max(longest, run)
        previous = day
    current = run if previous is not None and (today - previous).days <= 1 else 0
    return Streak(current_days=current, longest_days=longest)
