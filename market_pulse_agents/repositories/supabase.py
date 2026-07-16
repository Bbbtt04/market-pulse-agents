from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
import time
from typing import Any, Callable

import requests

from market_pulse_agents.schemas.user_portal import (
    NotificationSettings,
    NotificationSettingsUpdate,
    PremarketBriefRecord,
    PremarketRunRecord,
    SourceStatusRecord,
    WatchlistCreate,
    WatchlistItem,
)

Transport = Callable[..., Any]


# These RPCs only query the RAG index.  Retrying them cannot create duplicate
# records, unlike a general POST or write-oriented RPC.
_RETRYABLE_READ_RPCS = frozenset({"match_rag_chunks", "match_rag_chunks_lexical"})


class SupabaseRestError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class SupabaseRestClient:
    supabase_url: str
    anon_key: str
    user_token: str
    transport: Transport = requests.request
    timeout_seconds: float = 30.0
    max_read_retries: int = 3
    retry_backoff_seconds: float = 0.4

    def select(self, table: str, params: dict[str, Any] | None = None) -> Any:
        return self.request("GET", table, params=params)

    def insert(self, table: str, payload: dict[str, Any] | list[dict[str, Any]], prefer: str = "return=representation") -> Any:
        return self.request("POST", table, json=payload, prefer=prefer)

    def patch(self, table: str, params: dict[str, Any], payload: dict[str, Any], prefer: str = "return=representation") -> Any:
        return self.request("PATCH", table, params=params, json=payload, prefer=prefer)

    def delete(self, table: str, params: dict[str, Any]) -> Any:
        return self.request("DELETE", table, params=params)

    def rpc(self, function_name: str, payload: dict[str, Any] | None = None) -> Any:
        return self.request(
            "POST",
            f"rpc/{function_name}",
            json=payload or {},
            retryable=function_name in _RETRYABLE_READ_RPCS,
        )

    def request(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        prefer: str | None = None,
        retryable: bool = False,
    ) -> Any:
        headers = {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {self.user_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer

        attempts = self.max_read_retries + 1 if method.upper() == "GET" or retryable else 1
        response = None
        for attempt in range(attempts):
            try:
                response = self.transport(
                    method,
                    self._table_url(table),
                    headers=headers,
                    params=params,
                    json=_json_ready(json),
                    timeout=self.timeout_seconds,
                )
            except (requests.exceptions.SSLError, requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                if attempt + 1 < attempts:
                    time.sleep(self.retry_backoff_seconds * (2**attempt))
                    continue
                raise SupabaseRestError(
                    status_code=503,
                    message=f"Supabase {method.upper()} request failed after {attempt + 1} attempt(s): {type(exc).__name__}: {exc}",
                ) from exc
            if response.status_code in {502, 503, 504} and attempt + 1 < attempts:
                time.sleep(self.retry_backoff_seconds * (2**attempt))
                continue
            break
        if response is None:
            raise SupabaseRestError(status_code=503, message="Supabase request did not return a response")
        if not 200 <= response.status_code < 300:
            message = _format_supabase_error(response)
            raise SupabaseRestError(status_code=response.status_code, message=message)
        if response.status_code == 204 or not getattr(response, "text", "") and response.status_code == 204:
            return None
        try:
            return response.json()
        except ValueError:
            return response.text

    def _table_url(self, table: str) -> str:
        return f"{self.supabase_url.rstrip('/')}/rest/v1/{table.lstrip('/')}"


class SupabaseUserRepository:
    def __init__(self, client: SupabaseRestClient) -> None:
        self._client = client

    def list_watchlist(self) -> list[WatchlistItem]:
        rows = self._client.select(
            "premarket_watchlist",
            params={"select": "*", "enabled": "eq.true", "order": "created_at.desc"},
        )
        return [WatchlistItem.model_validate(row) for row in rows or []]

    def add_watchlist(self, payload: WatchlistCreate) -> WatchlistItem:
        try:
            rows = self._client.insert(
                "premarket_watchlist",
                payload.model_dump(exclude_none=True),
                prefer="return=representation",
            )
            return WatchlistItem.model_validate(_first(rows))
        except SupabaseRestError as exc:
            if not _is_watchlist_duplicate_error(exc):
                raise
            existing = self.find_enabled_watchlist_by_symbol(payload.symbol)
            if existing is None:
                raise
            return existing

    def find_enabled_watchlist_by_symbol(self, symbol: str) -> WatchlistItem | None:
        rows = self._client.select(
            "premarket_watchlist",
            params={
                "select": "*",
                "symbol": f"eq.{symbol}",
                "enabled": "eq.true",
                "limit": "1",
            },
        )
        return WatchlistItem.model_validate(rows[0]) if rows else None

    def delete_watchlist(self, item_id: str) -> None:
        self._client.delete("premarket_watchlist", params={"id": f"eq.{item_id}"})

    def latest_run(self, trading_date: date) -> PremarketRunRecord | None:
        rows = self._client.select(
            "premarket_runs",
            params={
                "select": "*",
                "trading_date": f"eq.{trading_date.isoformat()}",
                "order": "created_at.desc",
                "limit": "1",
            },
        )
        return PremarketRunRecord.model_validate(rows[0]) if rows else None

    def create_run(self, payload: dict[str, Any]) -> PremarketRunRecord:
        rows = self._client.insert("premarket_runs", _json_ready(payload), prefer="return=representation")
        return PremarketRunRecord.model_validate(_first(rows))

    def update_run(self, run_id: str, payload: dict[str, Any]) -> PremarketRunRecord:
        rows = self._client.patch(
            "premarket_runs",
            params={"id": f"eq.{run_id}"},
            payload=_json_ready(payload),
            prefer="return=representation",
        )
        return PremarketRunRecord.model_validate(_first(rows))

    def add_brief(self, payload: dict[str, Any]) -> PremarketBriefRecord:
        rows = self._client.insert("premarket_briefs", _json_ready(payload), prefer="return=representation")
        return PremarketBriefRecord.model_validate(_first(rows))

    def list_briefs(self, trading_date: date) -> list[PremarketBriefRecord]:
        rows = self._client.select(
            "premarket_briefs",
            params={
                "select": "*",
                "trading_date": f"eq.{trading_date.isoformat()}",
                "order": "generated_at.desc",
            },
        )
        return [PremarketBriefRecord.model_validate(row) for row in rows or []]

    def add_source_status(self, payload: dict[str, Any]) -> SourceStatusRecord:
        rows = self._client.insert("premarket_source_statuses", _json_ready(payload), prefer="return=representation")
        return SourceStatusRecord.model_validate(_first(rows))

    def list_source_statuses(self, run_id: str | None) -> list[SourceStatusRecord]:
        if not run_id:
            return []
        rows = self._client.select(
            "premarket_source_statuses",
            params={"select": "*", "run_id": f"eq.{run_id}", "order": "created_at.desc"},
        )
        return [SourceStatusRecord.model_validate(row) for row in rows or []]

    def get_notification_settings(self, channel: str = "feishu") -> NotificationSettings | None:
        rows = self._client.select(
            "premarket_notification_settings",
            params={"select": "*", "channel": f"eq.{channel}", "limit": "1"},
        )
        return NotificationSettings.model_validate(rows[0]) if rows else None

    def update_notification_settings(self, payload: NotificationSettingsUpdate) -> NotificationSettings:
        existing = self.get_notification_settings(channel=payload.channel)
        values = payload.model_dump(exclude_none=True)
        if payload.webhook_url:
            values["webhook_url_masked"] = mask_webhook_url(payload.webhook_url)
        if existing:
            rows = self._client.patch(
                "premarket_notification_settings",
                params={"channel": f"eq.{payload.channel}"},
                payload=values,
                prefer="return=representation",
            )
        else:
            rows = self._client.insert(
                "premarket_notification_settings",
                values,
                prefer="return=representation",
            )
        return NotificationSettings.model_validate(_first(rows))


def _first(rows: Any) -> dict[str, Any]:
    if not rows:
        raise SupabaseRestError(status_code=502, message="Supabase did not return a row")
    return rows[0]


def _json_ready(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return _json_ready(value.model_dump(mode="json"))
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _json_ready(value.value)
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_ready(item) for item in value]
    return value


def _is_watchlist_duplicate_error(error: SupabaseRestError) -> bool:
    message = error.message.lower()
    return (
        error.status_code in {400, 409}
        and "duplicate key" in message
        and "premarket_watchlist_user_symbol_enabled_idx" in message
    )


def _format_supabase_error(response: Any) -> str:
    fallback = response.text or f"Supabase REST request failed with status {response.status_code}"
    try:
        body = response.json()
    except ValueError:
        return fallback
    message = str(body.get("message", ""))
    if body.get("code") == "PGRST202" and "match_rag_chunks_lexical" in message:
        return (
            "Supabase 混合检索结构尚未升级。请在 Supabase SQL Editor 执行 "
            "supabase/migrations/202607120002_qwen3_hybrid_rag.sql。"
        )
    if body.get("code") in {"PGRST204", "42703"} and any(
        column in message
        for column in ("curated_event_count", "duplicates_removed", "routine_events_skipped")
    ):
        return (
            "Supabase 事件整理指标尚未升级。请在 Supabase SQL Editor 执行 "
            "supabase/migrations/202607130001_event_curation_metrics.sql。"
        )
    if body.get("code") == "PGRST205":
        if "premarket_collection_" in message:
            migration = "supabase/migrations/202607120003_reviewed_collection_batches.sql"
        elif "rag_" in message:
            migration = "supabase/migrations/202607120001_rag_knowledge_base.sql"
        else:
            migration = "supabase/migrations/202607050001_premarket_user_portal.sql"
        return (
            "Supabase 表结构还没有初始化。请先在 Supabase SQL Editor 执行 "
            f"{migration}。"
        )
    return body.get("message") or body.get("msg") or fallback


def mask_webhook_url(value: str) -> str:
    if len(value) <= 16:
        return "*" * len(value)
    return f"{value[:8]}...{value[-6:]}"
