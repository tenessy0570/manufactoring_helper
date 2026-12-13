from decimal import Decimal

import pytest

from app.core.availability import calculate_schedule_efficiency, parse_availability


def test_sleep_downtime_for_eight_hour_bpc() -> None:
    assert calculate_schedule_efficiency(Decimal(8 * 3600), "09:00-23:00", 0) == Decimal(2) / 3


def test_always_available_and_restart_delay() -> None:
    assert calculate_schedule_efficiency(Decimal(3600), "00:00-24:00", 0) == 1
    assert calculate_schedule_efficiency(Decimal(3600), "00:00-24:00", 60) == Decimal("0.5")


def test_short_jobs_are_batched_without_ignoring_the_night() -> None:
    assert calculate_schedule_efficiency(Decimal(1), "09:00-23:00", 0) == Decimal(14) / 24


def test_multiple_and_overnight_windows() -> None:
    assert parse_availability("22:00-02:00,01:00-03:00") == ((0, 10800), (79200, 86400))
    value = calculate_schedule_efficiency(Decimal(8 * 3600), "08:00-09:00,18:00-23:00", 15)
    assert 0 < value <= 1


@pytest.mark.parametrize("value", ["", "09:00-09:00", "25:00-26:00", "hello", "09:70-23:00"])
def test_invalid_windows(value: str) -> None:
    with pytest.raises(ValueError, match="daily windows"):
        parse_availability(value)
