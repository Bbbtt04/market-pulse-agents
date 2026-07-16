from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any

import pytest
import requests

from market_pulse_agents.repositories.supabase import SupabaseRestClient, SupabaseRestError, SupabaseUserRepository
from market_pulse_agents.repositories.collection_batch import SupabaseCollectionBatchRepository
from market_pulse_agents.schemas.user_portal import WatchlistCreate


@dataclass
class FakeResponse:
    status_code: int
    payload: Any = None
    text: str = ""

    def json(self) -> Any:
        return self.payload


def test_supabase_read_retries_transient_ssl_failure():
    attempts = 0

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise requests.exceptions.SSLError("unexpected EOF")
        return FakeResponse(status_code=200, payload=[{"id": "ok"}], text="[]")

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
        retry_backoff_seconds=0,
    )

    assert client.select("premarket_collection_items") == [{"id": "ok"}]
    assert attempts == 3


def test_supabase_write_does_not_retry_transient_ssl_failure():
    attempts = 0

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        nonlocal attempts
        attempts += 1
        raise requests.exceptions.SSLError("unexpected EOF")

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
        retry_backoff_seconds=0,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.insert("rag_documents", {"title": "test"})

    assert attempts == 1
    assert "SSL" in exc_info.value.message


def test_supabase_rag_read_rpc_retries_connection_reset():
    attempts = 0

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise requests.exceptions.ConnectionError("connection reset by peer")
        return FakeResponse(status_code=200, payload=[{"id": "chunk-1"}], text="[]")

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
        retry_backoff_seconds=0,
    )

    assert client.rpc("match_rag_chunks", {"query_embedding": [0.1]}) == [{"id": "chunk-1"}]
    assert attempts == 3


def test_supabase_unknown_rpc_does_not_retry_connection_reset():
    attempts = 0

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        nonlocal attempts
        attempts += 1
        raise requests.exceptions.ConnectionError("connection reset by peer")

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
        retry_backoff_seconds=0,
    )

    with pytest.raises(SupabaseRestError):
        client.rpc("record_agent_audit_event", {"event": "test"})

    assert attempts == 1


def test_supabase_rest_client_recursively_serializes_datetime_metadata():
    sent: dict[str, Any] = {}

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        json.dumps(kwargs["json"])
        sent.update(kwargs["json"])
        return FakeResponse(status_code=201, payload=[], text="[]")

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )
    occurred_at = datetime(2026, 7, 12, 8, 30, tzinfo=timezone.utc)

    client.insert("rag_documents", {"metadata": {"occurred_at": occurred_at}})

    assert sent["metadata"]["occurred_at"] == "2026-07-12T08:30:00+00:00"


def test_supabase_rest_client_forwards_user_jwt_and_api_key():
    calls: list[dict[str, Any]] = []

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append({"method": method, "url": url, **kwargs})
        return FakeResponse(status_code=200, payload=[{"id": "w1"}])

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    result = client.select("premarket_watchlist", params={"select": "*", "enabled": "eq.true"})

    assert result == [{"id": "w1"}]
    assert calls[0]["method"] == "GET"
    assert calls[0]["url"] == "https://project-ref.supabase.co/rest/v1/premarket_watchlist"
    assert calls[0]["headers"]["apikey"] == "anon-key"
    assert calls[0]["headers"]["Authorization"] == "Bearer user-jwt"
    assert calls[0]["params"] == {"select": "*", "enabled": "eq.true"}


def test_supabase_user_repository_watchlist_crud_uses_rls_scoped_tables():
    calls: list[dict[str, Any]] = []
    responses = [
        FakeResponse(status_code=201, payload=[{"id": "w1", "symbol": "300750", "name": "宁德时代", "themes": ["动力电池"], "enabled": True}]),
        FakeResponse(status_code=200, payload=[{"id": "w1", "symbol": "300750", "name": "宁德时代", "themes": ["动力电池"], "enabled": True}]),
        FakeResponse(status_code=204, payload=None),
    ]

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append({"method": method, "url": url, **kwargs})
        return responses.pop(0)

    repo = SupabaseUserRepository(
        SupabaseRestClient(
            supabase_url="https://project-ref.supabase.co",
            anon_key="anon-key",
            user_token="user-jwt",
            transport=transport,
        )
    )

    created = repo.add_watchlist(WatchlistCreate(symbol="300750", name="宁德时代", themes=["动力电池"]))
    listed = repo.list_watchlist()
    repo.delete_watchlist("w1")

    assert created.symbol == "300750"
    assert listed[0].name == "宁德时代"
    assert calls[0]["method"] == "POST"
    assert calls[0]["json"] == {"symbol": "300750", "name": "宁德时代", "aliases": [], "themes": ["动力电池"], "enabled": True}
    assert calls[0]["headers"]["Prefer"] == "return=representation"
    assert calls[1]["method"] == "GET"
    assert calls[1]["params"]["enabled"] == "eq.true"
    assert calls[2]["method"] == "DELETE"
    assert calls[2]["params"] == {"id": "eq.w1"}


def test_supabase_user_repository_returns_existing_watchlist_item_on_duplicate_symbol():
    calls: list[dict[str, Any]] = []
    responses = [
        FakeResponse(
            status_code=409,
            payload={
                "code": "23505",
                "message": 'duplicate key value violates unique constraint "premarket_watchlist_user_symbol_enabled_idx"',
            },
            text="duplicate",
        ),
        FakeResponse(
            status_code=200,
            payload=[
                {
                    "id": "w1",
                    "symbol": "002594",
                    "name": "比亚迪",
                    "aliases": ["BYD"],
                    "themes": ["新能源汽车", "动力电池"],
                    "enabled": True,
                }
            ],
        ),
    ]

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append({"method": method, "url": url, **kwargs})
        return responses.pop(0)

    repo = SupabaseUserRepository(
        SupabaseRestClient(
            supabase_url="https://project-ref.supabase.co",
            anon_key="anon-key",
            user_token="user-jwt",
            transport=transport,
        )
    )

    item = repo.add_watchlist(WatchlistCreate(symbol="002594", name="比亚迪", aliases=["BYD"], themes=["新能源汽车", "动力电池"]))

    assert item.id == "w1"
    assert item.symbol == "002594"
    assert item.name == "比亚迪"
    assert calls[0]["method"] == "POST"
    assert calls[1]["method"] == "GET"
    assert calls[1]["params"] == {"select": "*", "symbol": "eq.002594", "enabled": "eq.true", "limit": "1"}


def test_supabase_rest_client_explains_missing_migration():
    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            status_code=404,
            payload={"code": "PGRST205", "message": "Could not find the table 'public.premarket_watchlist' in the schema cache"},
            text="missing table",
        )

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.select("premarket_watchlist")

    assert "Supabase 表结构还没有初始化" in exc_info.value.message
    assert "202607050001_premarket_user_portal.sql" in exc_info.value.message


def test_supabase_rest_client_explains_missing_hybrid_rag_migration():
    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            status_code=404,
            payload={
                "code": "PGRST202",
                "message": "Could not find the function public.match_rag_chunks_lexical(match_count, query_text) in the schema cache",
            },
            text="missing function",
        )

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.rpc("match_rag_chunks_lexical", {"query_text": "603629"})

    assert "202607120002_qwen3_hybrid_rag.sql" in exc_info.value.message


def test_supabase_rest_client_explains_missing_collection_batch_migration():
    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            status_code=404,
            payload={
                "code": "PGRST205",
                "message": "Could not find the table 'public.premarket_collection_batches' in the schema cache",
            },
            text="missing table",
        )

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.select("premarket_collection_batches")

    assert "202607120003_reviewed_collection_batches.sql" in exc_info.value.message


def test_collection_repository_preflights_event_curation_metric_columns():
    calls: list[dict[str, Any]] = []

    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append({"method": method, "url": url, **kwargs})
        return FakeResponse(status_code=200, payload=[], text="[]")

    repository = SupabaseCollectionBatchRepository(
        SupabaseRestClient(
            supabase_url="https://project-ref.supabase.co",
            anon_key="anon-key",
            user_token="user-jwt",
            transport=transport,
        )
    )

    repository.check_curation_schema_ready()

    assert calls[0]["method"] == "GET"
    assert calls[0]["params"] == {
        "select": "curated_event_count,duplicates_removed,routine_events_skipped",
        "limit": "1",
    }


def test_supabase_rest_client_explains_missing_event_curation_migration():
    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            status_code=400,
            payload={
                "code": "PGRST204",
                "message": "Could not find the 'curated_event_count' column of 'premarket_collection_batches' in the schema cache",
            },
            text="missing column",
        )

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.select(
            "premarket_collection_batches",
            params={"select": "curated_event_count", "limit": "1"},
        )

    assert "202607130001_event_curation_metrics.sql" in exc_info.value.message


def test_supabase_rest_client_maps_postgres_missing_event_metric_column():
    def transport(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            status_code=400,
            payload={
                "code": "42703",
                "message": "column premarket_collection_batches.curated_event_count does not exist",
            },
            text="missing column",
        )

    client = SupabaseRestClient(
        supabase_url="https://project-ref.supabase.co",
        anon_key="anon-key",
        user_token="user-jwt",
        transport=transport,
    )

    with pytest.raises(SupabaseRestError) as exc_info:
        client.select("premarket_collection_batches", params={"select": "curated_event_count"})

    assert "202607130001_event_curation_metrics.sql" in exc_info.value.message
