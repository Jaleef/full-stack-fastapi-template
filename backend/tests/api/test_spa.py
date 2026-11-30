"""J18 SPA 路由回退测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def test_spa_deep_route_returns_index(client: TestClient) -> None:
    """前端子路由刷新应回退到 index.html。"""
    index = Path(__file__).resolve().parents[2] / "app" / "frontend" / "index.html"
    if not index.exists():
        pytest.skip("前端未构建")

    response = client.get("/analysis/00000000-0000-0000-0000-000000000000/requirements")

    assert response.status_code == 200
    assert '<div id="root">' in response.text


def test_unknown_api_route_returns_json_404(client: TestClient) -> None:
    """未知 API 不应被 SPA 回退吞掉。"""
    response = client.get("/api/v1/not-found")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
