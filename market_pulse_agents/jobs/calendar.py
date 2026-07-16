from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from market_pulse_agents.schemas.job import PremarketWindow


def is_trading_day(day: date, holidays: set[date] | None = None) -> bool:
    holidays = holidays or set()
    return day.weekday() < 5 and day not in holidays


def previous_trading_day(day: date, holidays: set[date] | None = None) -> date:
    candidate = day - timedelta(days=1)
    while not is_trading_day(candidate, holidays=holidays):
        candidate -= timedelta(days=1)
    return candidate


def calculate_premarket_window(
    trading_date: date,
    tz: ZoneInfo | None = None,
    holidays: set[date] | None = None,
) -> PremarketWindow:
    tz = tz or ZoneInfo("Asia/Shanghai")
    previous_day = previous_trading_day(trading_date, holidays=holidays)
    return PremarketWindow(
        trading_date=trading_date,
        window_start=datetime.combine(previous_day, time(15, 0), tzinfo=tz),
        window_end=datetime.combine(trading_date, time(9, 15), tzinfo=tz),
    )
