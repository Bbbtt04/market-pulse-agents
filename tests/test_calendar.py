from datetime import date
from zoneinfo import ZoneInfo

from market_pulse_agents.jobs.calendar import calculate_premarket_window, previous_trading_day


def test_previous_trading_day_skips_weekend():
    assert previous_trading_day(date(2026, 7, 6)) == date(2026, 7, 3)


def test_previous_trading_day_skips_configured_holiday():
    holidays = {date(2026, 7, 3)}

    assert previous_trading_day(date(2026, 7, 6), holidays=holidays) == date(2026, 7, 2)


def test_calculate_premarket_window_uses_china_market_times():
    window = calculate_premarket_window(date(2026, 7, 6), tz=ZoneInfo("Asia/Shanghai"))

    assert window.window_start.isoformat() == "2026-07-03T15:00:00+08:00"
    assert window.window_end.isoformat() == "2026-07-06T09:15:00+08:00"
