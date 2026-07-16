from datetime import datetime
from zoneinfo import ZoneInfo

from market_pulse_agents.tools.finance_news.cninfo import collect_cninfo_announcements
from market_pulse_agents.tools.finance_news.eastmoney import (
    collect_eastmoney_global_news,
    collect_eastmoney_stock_news,
)
from market_pulse_agents.tools.finance_news.ths import collect_ths_realtime_news


TZ = ZoneInfo("Asia/Shanghai")
WINDOW_START = datetime(2026, 7, 3, 15, 0, tzinfo=TZ)
WINDOW_END = datetime(2026, 7, 6, 9, 15, tzinfo=TZ)


def test_eastmoney_cursor_paginates_until_rows_cross_window_start():
    calls = []
    pages = {
        "": ([{"title": "a", "time": "2026-07-06 08:00:00"}], "cursor-1"),
        "cursor-1": ([{"title": "b", "time": "2026-07-04 10:00:00"}], "cursor-2"),
        "cursor-2": ([{"title": "old", "time": "2026-07-03 14:59:59"}], "cursor-3"),
    }

    def fetch_page(cursor, page_size):
        calls.append((cursor, page_size))
        return pages[cursor]

    result = collect_eastmoney_global_news(WINDOW_START, WINDOW_END, fetch_page=fetch_page)

    assert [item[0] for item in calls] == ["", "cursor-1", "cursor-2"]
    assert [row["title"] for row in result.rows] == ["a", "b"]
    assert result.raw_count == 3
    assert result.request_count == 3
    assert result.complete is True
    assert result.stop_reason == "window_start_reached"


def test_ths_page_paginates_until_rows_cross_window_start():
    calls = []
    pages = {
        1: ([{"title": "a", "time": "2026-07-06 08:00:00"}], 100),
        2: ([{"title": "b", "time": "2026-07-04 10:00:00"}], 100),
        3: ([{"title": "old", "time": "2026-07-03 14:00:00"}], 100),
    }

    def fetch_page(page):
        calls.append(page)
        return pages[page]

    result = collect_ths_realtime_news(WINDOW_START, WINDOW_END, fetch_page=fetch_page)

    assert calls == [1, 2, 3]
    assert [row["title"] for row in result.rows] == ["a", "b"]
    assert result.raw_count == 3
    assert result.request_count == 3
    assert result.complete is True
    assert result.stop_reason == "window_start_reached"


def test_eastmoney_stock_news_reads_every_page_before_filtering_window():
    calls = []

    def fetch_page(code, page, page_size):
        calls.append((code, page, page_size))
        if page == 1:
            return [
                {"title": "new", "time": "2026-07-06 08:00:00", "url": "new"},
                {"title": "old", "time": "2026-07-03 10:00:00", "url": "old"},
            ]
        return [{"title": "newer", "time": "2026-07-05 18:00:00", "url": "newer"}]

    result = collect_eastmoney_stock_news(
        "603629",
        WINDOW_START,
        WINDOW_END,
        fetch_page=fetch_page,
        page_size=2,
    )

    assert [item[1] for item in calls] == [1, 2]
    assert [row["title"] for row in result.rows] == ["new", "newer"]
    assert result.raw_count == 3
    assert result.complete is True


def test_cninfo_reads_all_reported_pages_for_window():
    calls = []

    def fetch_page(code, page, page_size, se_date):
        calls.append((code, page, page_size, se_date))
        rows = [{"title": f"announcement-{page}", "url": f"url-{page}"}]
        return rows, 2, page < 2

    result = collect_cninfo_announcements(
        "603629",
        WINDOW_START,
        WINDOW_END,
        fetch_page=fetch_page,
    )

    assert [item[1] for item in calls] == [1, 2]
    assert calls[0][3] == "2026-07-03~2026-07-06"
    assert len(result.rows) == 2
    assert result.request_count == 2
    assert result.complete is True
