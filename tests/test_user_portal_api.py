from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.schemas.user_portal import WatchlistItem


class FakePortalService:
    async def list_watchlist(self) -> list[WatchlistItem]:
        return [
            WatchlistItem(
                id="w1",
                symbol="300750",
                name="宁德时代",
                aliases=["CATL"],
                themes=["动力电池"],
                enabled=True,
                created_at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc),
            )
        ]


def create_test_client() -> tuple[TestClient, list[str]]:
    tokens: list[str] = []

    def portal_factory(token: str) -> FakePortalService:
        tokens.append(token)
        return FakePortalService()

    app = FastAPI()
    app.include_router(create_router(workflow=None, user_portal_factory=portal_factory))
    return TestClient(app), tokens


def test_watchlist_requires_bearer_token():
    client, _ = create_test_client()

    response = client.get("/api/watchlist")

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing bearer token"


def test_watchlist_uses_authenticated_user_token():
    client, tokens = create_test_client()

    response = client.get("/api/watchlist", headers={"Authorization": "Bearer user-jwt"})

    assert response.status_code == 200
    assert tokens == ["user-jwt"]
    assert response.json()[0]["symbol"] == "300750"
    assert response.json()[0]["name"] == "宁德时代"


def test_market_stock_search_returns_seed_match_without_auth():
    client, _ = create_test_client()

    response = client.get("/api/market/stocks/search?q=宁德&limit=3")

    assert response.status_code == 200
    assert response.json()[0]["symbol"] == "300750"
    assert response.json()[0]["name"] == "宁德时代"
