"""Business calendar and supplier working-day arithmetic for Asia/Kolkata."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import holidays

from app.contracts import CalendarType

IST_TIMEZONE = ZoneInfo("Asia/Kolkata")

# 7-bit weekday mask: Bit 6 (64)=Mon, Bit 5=Tue, ..., Bit 1 (2)=Sat, Bit 0 (1)=Sun.
MON_TO_SAT_MASK = 0b1111110
MON_TO_FRI_MASK = 0b1111100
ALL_DAYS_MASK = 0b1111111


def _validate_working_days_mask(working_days_mask: int) -> None:
    """Validate that at least one weekday bit (Mon..Sun) is enabled."""
    if (working_days_mask & ALL_DAYS_MASK) == 0:
        raise ValueError("working_days_mask must enable at least one day of the week.")


@lru_cache(maxsize=64)
def _india_holidays_for_year(year: int) -> frozenset[date]:
    """Return cached Indian national/gazetted holidays for a calendar year."""
    in_holidays = holidays.country_holidays("IN", years=[year])
    return frozenset(in_holidays.keys())


def is_india_holiday(target_date: date) -> bool:
    """Return True if target_date is an Indian public holiday."""
    return target_date in _india_holidays_for_year(target_date.year)


def is_working_day(
    target_date: date,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
) -> bool:
    """Return True when target_date is open under working_days_mask and holiday rules."""
    _validate_working_days_mask(working_days_mask)
    weekday_bit = 1 << (6 - target_date.weekday())
    if (working_days_mask & weekday_bit) == 0:
        return False
    if use_india_holidays and is_india_holiday(target_date):
        return False
    return True


def to_kolkata_date(timestamp_utc: datetime) -> date:
    """Resolve a UTC (or aware) datetime into a calendar date in Asia/Kolkata."""
    aware = (
        timestamp_utc.replace(tzinfo=UTC)
        if timestamp_utc.tzinfo is None
        else timestamp_utc
    )
    return aware.astimezone(IST_TIMEZONE).date()


def build_business_calendar(
    start_date: date,
    end_date: date,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
) -> list[date]:
    """Return ordered working business dates in [start_date, end_date] inclusive."""
    _validate_working_days_mask(working_days_mask)
    if start_date > end_date:
        return []
    days_out: list[date] = []
    cur = start_date
    while cur <= end_date:
        if is_working_day(
            cur,
            working_days_mask=working_days_mask,
            use_india_holidays=use_india_holidays,
        ):
            days_out.append(cur)
        cur += timedelta(days=1)
    return days_out


def add_supplier_days(
    start_date: date,
    days: int,
    calendar_type: CalendarType,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
) -> date:
    """Advance (or step back if days < 0) in pure calendar days OR supplier working days."""
    if days == 0:
        return start_date
    if calendar_type == CalendarType.CALENDAR_DAYS:
        return start_date + timedelta(days=days)
    if calendar_type != CalendarType.WORKING_DAYS:
        raise ValueError(f"Unsupported calendar_type: {calendar_type}")

    _validate_working_days_mask(working_days_mask)
    step = 1 if days > 0 else -1
    remaining = abs(days)
    cur = start_date
    while remaining > 0:
        cur += timedelta(days=step)
        if is_working_day(
            cur,
            working_days_mask=working_days_mask,
            use_india_holidays=use_india_holidays,
        ):
            remaining -= 1
    return cur


def build_projection_dates(
    as_of_date: date,
    horizon_days: int,
    calendar_type: CalendarType,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
) -> list[date]:
    """Return the H projection dates [Day 1 .. Day H] after as_of_date in calendar_type."""
    if horizon_days <= 0:
        return []
    if calendar_type == CalendarType.CALENDAR_DAYS:
        return [as_of_date + timedelta(days=idx) for idx in range(1, horizon_days + 1)]
    if calendar_type != CalendarType.WORKING_DAYS:
        raise ValueError(f"Unsupported calendar_type: {calendar_type}")

    _validate_working_days_mask(working_days_mask)
    dates: list[date] = []
    cur = as_of_date
    while len(dates) < horizon_days:
        cur += timedelta(days=1)
        if is_working_day(
            cur,
            working_days_mask=working_days_mask,
            use_india_holidays=use_india_holidays,
        ):
            dates.append(cur)
    return dates
