from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from templum.batteries.services.scheduler.cron import Cron

UTC_ZONE = ZoneInfo("UTC")


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize(
    ("expression", "moment", "expected"),
    [
        ("* * * * *", "2026-12-07T10:15:30", "2026-12-07T10:16:00"),
        ("0 9 * * *", "2026-12-07T09:00:00", "2026-12-08T09:00:00"),
        ("*/15 * * * *", "2026-12-07T10:16:00", "2026-12-07T10:30:00"),
        ("0 0 1 * *", "2026-12-07T00:00:00", "2027-01-01T00:00:00"),
        ("0 9 * * 1-5", "2026-12-11T10:00:00", "2026-12-14T09:00:00"),
        ("0 9 13 * 5", "2026-12-07T10:00:00", "2026-12-11T09:00:00"),
        ("*/10 * * * * *", "2026-12-07T10:15:31", "2026-12-07T10:15:40"),
        ("0 0 29 2 *", "2026-03-01T00:00:00", "2028-02-29T00:00:00"),
    ],
)
def test_next_after(expression: str, moment: str, expected: str) -> None:
    assert Cron.parse(expression).next_after(at(moment), UTC_ZONE) == at(expected)


def test_next_after_follows_the_wall_clock_of_the_timezone() -> None:
    moscow = ZoneInfo("Europe/Moscow")

    slot = Cron.parse("0 9 * * *").next_after(at("2026-12-07T07:00:00"), moscow)

    assert slot == at("2026-12-08T06:00:00")


def test_missed_slots_collapse_into_the_latest() -> None:
    cron = Cron.parse("0 * * * *")

    latest = cron.latest_slot_between(
        at("2026-12-07T05:30:00"), at("2026-12-07T09:10:00"), UTC_ZONE
    )
    nothing = cron.latest_slot_between(
        at("2026-12-07T09:00:00"), at("2026-12-07T09:59:59"), UTC_ZONE
    )

    assert latest == at("2026-12-07T09:00:00")
    assert nothing is None


@pytest.mark.parametrize(
    "expression", ["* * * *", "61 * * * *", "* * * * 8", "*/0 * * * *"]
)
def test_invalid_expression_is_refused(expression: str) -> None:
    with pytest.raises(ValueError):
        Cron.parse(expression)


def test_latest_slot_of_a_long_outage_is_found_at_once() -> None:
    cron = Cron.parse("* * * * * *")

    latest = cron.latest_slot_between(
        at("2020-01-01T00:00:00"), at("2026-12-07T09:00:00"), UTC_ZONE
    )

    assert latest == at("2026-12-07T09:00:00")
