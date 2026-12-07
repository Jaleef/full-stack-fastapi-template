"""J6 脏状态测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.models import Analysis, Finding


def _analysis(session: Session) -> Analysis:
    """创建已完成解析的分析。"""
    analysis = Analysis(
        title="J6 脏状态测试",
        status="done",
        progress=100,
        stats={"structure_parsed": True, "dirty": False},
    )
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def test_unit_crud_marks_analysis_dirty(
    client: TestClient,
    session: Session,
) -> None:
    """新增单元后分析应变为 dirty，旧问题保留。"""
    analysis = _analysis(session)
    finding = Finding(
        analysis_id=analysis.id,
        code="T-001",
        dimension="structural",
        severity="major",
        title="旧问题",
    )
    session.add(finding)
    session.commit()

    response = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "新增需求"},
    )
    assert response.status_code == 200

    updated = client.get(f"/api/v1/analyses/{analysis.id}").json()
    assert updated["status"] == "parsed"
    assert updated["stage"] == "dirty"
    assert updated["progress"] == 0
    assert updated["stats"]["dirty"] is True
    assert updated["stats"]["dirty_at"]

    findings = client.get(
        f"/api/v1/analyses/{analysis.id}/findings"
    ).json()
    assert len(findings) == 1


def test_element_crud_marks_analysis_dirty(
    client: TestClient,
    session: Session,
) -> None:
    """新增设计要素后分析应变为 dirty。"""
    analysis = _analysis(session)

    response = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "module", "name": "新增模块"},
    )
    assert response.status_code == 200

    updated = client.get(f"/api/v1/analyses/{analysis.id}").json()
    assert updated["stats"]["dirty"] is True
    assert updated["status"] == "parsed"


def test_parse_clears_dirty(
    client: TestClient,
    tmp_path,
    no_llm,
    wait_until_settled,
) -> None:
    """重新解析结构后 dirty 应清除。"""
    _ = no_llm
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    assert client.post(
        f"/api/v1/analyses/{analysis_id}/parse"
    ).status_code == 200
    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=1"
    ).json()
    client.patch(
        f"/api/v1/analyses/{analysis_id}/units/{units[0]['id']}",
        json={"description": "修改后"},
    )
    dirty = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert dirty["stats"]["dirty"] is True

    assert (
        client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    )
    reparsed = wait_until_settled(analysis_id)
    assert reparsed["status"] == "parsed"
    assert reparsed["stats"]["dirty"] is False
