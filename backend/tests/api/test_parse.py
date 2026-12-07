"""J4 结构解析接口测试。"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.core.config import settings
from app.models import Analysis
from app.services.pipeline import AnalysisCancelled, _check_cancelled


def test_cancel_running_parse_marks_request(
    client: TestClient,
    session,
) -> None:
    """运行中的解析可以请求停止，状态保持 running 等待协作退出。"""
    analysis = Analysis(title="取消测试", status="running", stats={})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    response = client.post(f"/api/v1/analyses/{analysis.id}/cancel")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["stage"] == "cancelled"
    assert body["stats"]["cancel_requested"] is True


def test_cancel_flag_visible_to_parse_session(session) -> None:
    """取消标志由另一个请求写入后，解析会话必须能看到。"""
    analysis = Analysis(title="取消可见性", status="running", stats={})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    session.exec(
        update(Analysis)
        .where(Analysis.id == analysis.id)
        .values(stats={"cancel_requested": True})
    )
    session.commit()

    with pytest.raises(AnalysisCancelled):
        _check_cancelled(session, analysis.id)


def test_parse_creates_units_and_elements_without_findings(
    client: TestClient,
    tmp_path,
    no_llm,
    wait_until_settled,
) -> None:
    """结构解析应生成单元/要素/判定，但不生成问题。"""
    _ = no_llm
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()

    response = client.post(f"/api/v1/analyses/{created['id']}/parse")

    assert response.status_code == 200
    assert response.json()["status"] == "running"
    analysis = wait_until_settled(created["id"])
    assert analysis["status"] == "parsed"
    assert analysis["progress"] == 100
    assert analysis["stats"]["structure_parsed"] is True
    # parsing 标记必须复位，前端靠它区分"解析中"与"一致性分析运行中"
    assert analysis["stats"]["parsing"] is False
    assert analysis["stats"]["units"] > 0
    assert analysis["stats"]["elements"] > 0
    assert analysis["stats"]["findings"] == 0

    units = client.get(
        f"/api/v1/analyses/{created['id']}/units?limit=5"
    ).json()
    elements = client.get(
        f"/api/v1/analyses/{created['id']}/elements?limit=5"
    ).json()
    findings = client.get(
        f"/api/v1/analyses/{created['id']}/findings"
    ).json()
    decisions = client.get(
        f"/api/v1/analyses/{created['id']}/parse-decisions?limit=5"
    ).json()

    assert units
    assert elements
    assert findings == []
    assert decisions

    first = units[0]
    assert first["unit_key"].startswith("REQ-")
    assert first["external_id"] is None
    assert first["parent_external_id"] is None
    assert first["section_no"]
    assert first["section_title"]
    assert first["category"] is None
    assert any(unit["domain"] for unit in units)


def test_parse_unknown_analysis_returns_404(client: TestClient) -> None:
    """不存在的分析不能解析。"""
    response = client.post(
        f"/api/v1/analyses/{uuid.uuid4()}/parse"
    )

    assert response.status_code == 404
