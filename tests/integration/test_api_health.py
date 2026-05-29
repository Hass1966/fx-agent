from __future__ import annotations

import pytest


@pytest.mark.integration
async def test_health_endpoint_returns_ok():
    from httpx import ASGITransport, AsyncClient

    from fx_agent.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
