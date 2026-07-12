from fastapi.testclient import TestClient

from market_pulse_agents.main import create_app
from market_pulse_agents.workflows.premarket_workflow import create_default_workflow
from tests.premarket_fakes import StaticPremarketLLM


def create_test_client() -> TestClient:
    workflow = create_default_workflow(use_live_sources=False, llm=StaticPremarketLLM())
    return TestClient(create_app(use_live_sources=False, workflow=workflow))


def test_health_endpoint():
    client = create_test_client()

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_localhost_cors_allows_dev_frontend_ports():
    client = create_test_client()

    response = client.options(
        "/api/market/stocks/search?q=002594",
        headers={
            "Origin": "http://localhost:63330",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:63330"


def test_manual_premarket_trigger_returns_brief():
    client = create_test_client()

    response = client.post("/api/premarket/run", json={"stock_code": "300750", "trading_date": "2026-07-06"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["stock_code"] == "300750"
    assert "brief" in body
    assert "evidence" in body


def test_manual_premarket_trigger_accepts_stock_context_fields():
    client = create_test_client()

    response = client.post(
        "/api/premarket/run",
        json={
            "stock_code": "603629",
            "stock_name": "\u5229\u901a\u7535\u5b50",
            "concepts": ["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
            "trading_date": "2026-07-06",
        },
    )

    assert response.status_code == 200
    brief = response.json()["brief"]
    assert brief["stock_name"] == "\u5229\u901a\u7535\u5b50"
    assert "AI\u7b97\u529b" in brief["markdown"]


def test_debug_evidence_endpoint_lists_collected_evidence():
    client = create_test_client()

    client.post("/api/premarket/run", json={"stock_code": "300750", "trading_date": "2026-07-06"})
    response = client.get("/api/debug/evidence?stock_code=300750")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) >= 3
    assert rows[0]["id"].startswith("ev_")
    assert all("300750" in row["stock_codes"] for row in rows)
