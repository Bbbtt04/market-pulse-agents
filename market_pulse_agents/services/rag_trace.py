from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any

from market_pulse_agents.schemas.rag import RAGTrace, RAGTraceStep


class RAGTraceStore:
    def __init__(self, max_traces: int = 200) -> None:
        self._max_traces = max_traces
        self._lock = Lock()
        self._traces: dict[str, RAGTrace] = {}

    def start(self, trace_id: str, *, stock_code: str | None = None, trading_date: str | None = None) -> RAGTrace:
        now = datetime.now(timezone.utc)
        trace = RAGTrace(
            trace_id=trace_id,
            stock_code=stock_code,
            trading_date=trading_date,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._traces[trace_id] = trace
            self._trim()
        return trace

    def record(
        self,
        trace_id: str,
        name: str,
        status: str,
        *,
        input_summary: dict[str, Any] | None = None,
        output_summary: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None:
                trace = RAGTrace(trace_id=trace_id, created_at=now, updated_at=now)
                self._traces[trace_id] = trace
                self._trim()
            trace.steps.append(
                RAGTraceStep(
                    name=name,
                    status=status,
                    started_at=now,
                    finished_at=now,
                    input_summary=input_summary or {},
                    output_summary=output_summary or {},
                    error=error,
                )
            )
            trace.updated_at = now

    def get(self, trace_id: str) -> RAGTrace | None:
        with self._lock:
            return self._traces.get(trace_id)

    def _trim(self) -> None:
        while len(self._traces) > self._max_traces:
            oldest = next(iter(self._traces))
            del self._traces[oldest]


default_rag_trace_store = RAGTraceStore()
