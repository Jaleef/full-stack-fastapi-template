"""API 测试统一关闭外部 LLM/embedding。"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings


@pytest.fixture(autouse=True)
def disable_external_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """API 测试不依赖外部模型服务，原子化走兜底路径。"""
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "EMBEDDING_BASE_URL", "")


@pytest.fixture()
def wait_until_settled(client: TestClient):
    """返回轮询函数：等到分析离开 running（解析/运行都已后台化）。"""

    def _wait(analysis_id: str, timeout: float = 120.0) -> dict:
        deadline = time.monotonic() + timeout
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()
        while status["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.5)
            status = client.get(f"/api/v1/analyses/{analysis_id}").json()
        return status

    return _wait
