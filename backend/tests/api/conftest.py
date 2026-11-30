"""API 测试统一关闭外部 LLM/embedding。"""

from __future__ import annotations

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def disable_external_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """API 测试不依赖外部模型服务，原子化走兜底路径。"""
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "EMBEDDING_BASE_URL", "")
