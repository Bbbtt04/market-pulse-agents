from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

from market_pulse_agents.schemas.job import PremarketRunResult, PremarketWindow
from market_pulse_agents.schemas.push import PushMessage
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.schemas.user_portal import PremarketRunRecord, RunWatchlistRequest, WatchlistItem
from market_pulse_agents.services.user_portal import SupabaseUserPortalService


class FakeRepository:
    def __init__(self) -> None:
        self.run = PremarketRunRecord(
            id="run-1",
            trading_date=date(2026, 7, 6),
            status="running",
            stock_count=1,
        )
        self.briefs = []

    def list_watchlist(self):
        return [
            WatchlistItem(
                id="w1",
                symbol="603629",
                name="利通电子",
                aliases=["LT"],
                themes=["AI算力", "电子元件"],
                enabled=True,
            )
        ]

    def create_run(self, payload):
        self.run = PremarketRunRecord(id="run-1", **payload)
        return self.run

    def update_run(self, run_id, payload):
        self.run = self.run.model_copy(update=payload)
        return self.run

    def add_brief(self, payload):
        self.briefs.append(payload)

    def add_source_status(self, payload):
        pass

    def latest_run(self, trading_date):
        return self.run

    def list_briefs(self, trading_date):
        return []

    def list_source_statuses(self, run_id):
        return []

    def get_notification_settings(self):
        return None


class FakeWorkflow:
    def __init__(self) -> None:
        self.stock_context: StockContext | None = None

    async def run(self, stock_code: str, trading_date: date | None = None, stock_context: StockContext | None = None):
        self.stock_context = stock_context
        window = PremarketWindow(
            trading_date=trading_date or date(2026, 7, 6),
            window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
            window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        )
        brief = PushMessage(
            stock_code=stock_code,
            stock_name=stock_context.name if stock_context else stock_code,
            title="利通电子盘前消息",
            markdown="# 利通电子盘前消息",
            generated_at=datetime(2026, 7, 6, 1, 30, tzinfo=timezone.utc),
            window_start=window.window_start,
            window_end=window.window_end,
        )
        return PremarketRunResult(
            status="completed",
            stock_code=stock_code,
            trading_date=trading_date or date(2026, 7, 6),
            window=window,
            evidence=[],
            warnings=[],
            brief=brief,
        )


def test_run_watchlist_passes_watchlist_metadata_to_workflow():
    repository = FakeRepository()
    workflow = FakeWorkflow()
    service = SupabaseUserPortalService(repository, workflow)

    asyncio.run(service.run_watchlist(RunWatchlistRequest(trading_date=date(2026, 7, 6))))

    assert workflow.stock_context is not None
    assert workflow.stock_context.name == "利通电子"
    assert workflow.stock_context.industry == "AI算力"
    assert workflow.stock_context.concepts == ["AI算力", "电子元件"]
