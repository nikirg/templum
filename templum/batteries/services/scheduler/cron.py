from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo

# (lowest, highest) of each field, seconds first.
_FIELD_RANGES = ((0, 59), (0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_SEARCH_LIMIT = 500_000


@dataclass(frozen=True)
class Cron:
    """A cron expression: ``minute hour day month weekday``, or with a leading
    ``second`` field. A field is ``*``, a number, a range ``a-b``, a step
    ``*/n`` or ``a-b/n``, or a comma list of those; weekday 0 and 7 are
    Sunday. When both day and weekday are restricted, either matches.
    """

    seconds: frozenset[int]
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    days_restricted: bool
    weekdays_restricted: bool
    step: timedelta

    @classmethod
    def parse(cls, expression: str) -> "Cron":
        fields = expression.split()
        if len(fields) == 5:
            fields = ["0", *fields]
            step = timedelta(minutes=1)
        elif len(fields) == 6:
            step = timedelta(seconds=1)
        else:
            raise ValueError(f"cron {expression!r} must have 5 or 6 fields")
        seconds, minutes, hours, days, months, weekdays = (
            _parse_field(field, lowest, highest)
            for field, (lowest, highest) in zip(fields, _FIELD_RANGES, strict=True)
        )
        return cls(
            seconds=seconds,
            minutes=minutes,
            hours=hours,
            days=days,
            months=months,
            weekdays=frozenset(day % 7 for day in weekdays),
            days_restricted=fields[3] != "*",
            weekdays_restricted=fields[5] != "*",
            step=step,
        )

    def next_after(self, moment: datetime, timezone: tzinfo) -> datetime:
        """The first slot strictly after ``moment``, in UTC-aware time; the
        fields are matched on the wall clock of ``timezone``."""
        local = moment.astimezone(timezone).replace(tzinfo=None, microsecond=0)
        if self.step == timedelta(minutes=1):
            local = local.replace(second=0)
        candidate = local + self.step
        for _ in range(_SEARCH_LIMIT):
            if candidate.month not in self.months:
                candidate = _start_of_next_month(candidate)
            elif not self._day_matches(candidate):
                candidate = candidate.replace(hour=0, minute=0, second=0) + timedelta(
                    days=1
                )
            elif candidate.hour not in self.hours:
                candidate = candidate.replace(minute=0, second=0) + timedelta(hours=1)
            elif candidate.minute not in self.minutes:
                candidate = candidate.replace(second=0) + timedelta(minutes=1)
            elif candidate.second not in self.seconds:
                candidate += timedelta(seconds=1)
            else:
                slot = candidate.replace(tzinfo=timezone).astimezone(UTC)
                if slot > moment:
                    return slot
                candidate += self.step
        raise ValueError("the cron expression has no slot in the coming years")

    def latest_slot_between(
        self, after: datetime, until: datetime, timezone: tzinfo
    ) -> datetime | None:
        """The last slot in ``(after, until]``: missed slots collapse into
        the latest one."""
        # Looks back from the end in growing windows, so that a long outage
        # does not mean going through every slot missed.
        window = self.step
        while True:
            start = max(after, until - window)
            latest = None
            slot = self.next_after(start, timezone)
            while slot <= until:
                latest = slot
                slot = self.next_after(slot, timezone)
            if latest is not None or start == after:
                return latest
            window *= 2

    def _day_matches(self, moment: datetime) -> bool:
        day_matches = moment.day in self.days
        weekday_matches = (moment.weekday() + 1) % 7 in self.weekdays
        if self.days_restricted and self.weekdays_restricted:
            return day_matches or weekday_matches
        return day_matches and weekday_matches


def _start_of_next_month(moment: datetime) -> datetime:
    if moment.month == 12:
        return datetime(moment.year + 1, 1, 1)
    return datetime(moment.year, moment.month + 1, 1)


def _parse_field(field: str, lowest: int, highest: int) -> frozenset[int]:
    values: set[int] = set()
    for part in field.split(","):
        span, _, step_text = part.partition("/")
        step = int(step_text) if step_text else 1
        if span == "*":
            first, last = lowest, highest
        elif "-" in span:
            first_text, last_text = span.split("-", 1)
            first, last = int(first_text), int(last_text)
        else:
            first = int(span)
            last = highest if step_text else first
        if not lowest <= first <= last <= highest or step < 1:
            raise ValueError(f"cron field {field!r} is out of {lowest}-{highest}")
        values.update(range(first, last + 1, step))
    return frozenset(values)
