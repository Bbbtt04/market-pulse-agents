from datetime import date, datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.repositories.collection_batch import CollectionBatchConflictError
from market_pulse_agents.schemas.collection_batch import CollectionBatch, CollectionBatchDetail
from market_pulse_agents.schemas.evidence import Evidence, SourceType


def _batch(status="awaiting_review"):
    return CollectionBatch(
        id="batch-1",
        trace_id="trace-1",
        trading_date=date(2026, 7, 13),
        window_start=datetime(2026, 7, 10, 15, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc),
        status=status,
        evidence_count=1,
    )


class FakePortal:
    def __init__(self, conflict=False):
        self.conflict = conflict

    async def get_collection_batch(self, batch_id):
        return CollectionBatchDetail(
            **_batch().model_dump(),
            evidence=[
                Evidence(
                    id="ev-1",
                    hash="hash-1",
                    source="test",
                    source_type=SourceType.NEWS,
                    title="news",
                    text="body",
                )
            ],
        )

    async def ingest_collection_batch(self, batch_id):
        if self.conflict:
            raise CollectionBatchConflictError("already ingesting")
        return _batch("completed")


def _client(conflict=False):
    app = FastAPI()
    app.include_router(create_router(workflow=None, user_portal_factory=lambda token: FakePortal(conflict)))
    return TestClient(app)


def test_collection_batch_endpoints_require_authentication():
    client = _client()

    assert client.get("/api/debug/source-collection/batches/batch-1").status_code == 401
    assert client.post("/api/debug/source-collection/batches/batch-1/ingest").status_code == 401


def test_collection_batch_detail_and_ingest_endpoints():
    client = _client()
    headers = {"Authorization": "Bearer user-jwt"}

    detail = client.get("/api/debug/source-collection/batches/batch-1", headers=headers)
    ingest = client.post("/api/debug/source-collection/batches/batch-1/ingest", headers=headers)

    assert detail.status_code == 200
    assert detail.json()["evidence"][0]["id"] == "ev-1"
    assert ingest.status_code == 200
    assert ingest.json()["status"] == "completed"


def test_collection_batch_ingest_conflict_returns_409():
    response = _client(conflict=True).post(
        "/api/debug/source-collection/batches/batch-1/ingest",
        headers={"Authorization": "Bearer user-jwt"},
    )

    assert response.status_code == 409
    assert "already ingesting" in response.json()["detail"]
