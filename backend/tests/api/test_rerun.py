"""G7 复检 diff 测试。"""

from __future__ import annotations

import time
import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.models import Analysis, Finding
from app.services.pipeline import compute_diff


def _finding(
    analysis_id: uuid.UUID,
    fingerprint: str,
    title: str,
) -> Finding:
    """构造一条问题。"""
    return Finding(
        analysis_id=analysis_id,
        code="T-001",
        dimension="structural",
        severity="major",
        title=title,
        fingerprint=fingerprint,
    )


def test_compute_diff_categories(session: Session) -> None:
    """新增/已闭环/仍存在应正确分类。"""
    old = Analysis(title="旧分析")
    new = Analysis(title="新分析")
    session.add_all([old, new])
    session.commit()
    session.refresh(old)
    session.refresh(new)

    session.add_all(
        [
            _finding(old.id, "a", "旧问题A"),
            _finding(old.id, "b", "共同问题B"),
            _finding(new.id, "b", "共同问题B"),
            _finding(new.id, "c", "新问题C"),
        ]
    )
    session.commit()

    diff = compute_diff(session, new.id, old.id)

    assert diff["new_count"] == 1
    assert diff["closed_count"] == 1
    assert diff["persisting_count"] == 1
    assert diff["new"][0]["fingerprint"] == "c"
    assert diff["closed"][0]["fingerprint"] == "a"
    assert diff["persisting"][0]["fingerprint"] == "b"


def test_rerun_creates_previous_and_diff(
    client: TestClient,
    session: Session,
    tmp_path,
) -> None:
    """复检应创建新分析、指向 previous，并写 diff。"""
    settings.DATA_DIR = tmp_path
    old = client.post("/api/v1/analyses/sample").json()
    session.add(
        _finding(
            uuid.UUID(old["id"]),
            "old-only",
            "只存在于旧分析的问题",
        )
    )
    session.commit()

    response = client.post(f"/api/v1/analyses/{old['id']}/rerun")
    assert response.status_code == 200
    new = response.json()
    assert new["previous_id"] == old["id"]

    status = new
    for _ in range(60):
        if status["status"] in {"done", "failed"}:
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{new['id']}").json()

    assert status["status"] == "done"
    assert status["diff"]["new_count"] > 0
    assert status["diff"]["closed_count"] == 1
    assert status["diff"]["persisting_count"] == 0
    assert status["diff"]["closed"][0]["fingerprint"] == "old-only"
