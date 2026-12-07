"""停止一致性分析接口与结果恢复测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import Analysis, Finding, ParseDecision
from app.services import pipeline
from app.services.pipeline import (
    _clear_consistency_results,
    _restore_consistency_results,
    _snapshot_consistency_results,
)


def _analysis(session: Session, **kwargs) -> Analysis:
    analysis = Analysis(title="停止分析测试", **kwargs)
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def test_cancel_run_marks_request(client: TestClient, session: Session) -> None:
    """运行中的一致性分析可以请求停止，状态保持 running 等待流水线退出。"""
    analysis = _analysis(session, status="running", stats={"parsing": False})

    response = client.post(f"/api/v1/analyses/{analysis.id}/cancel/run")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "running"
    assert body["stats"]["cancel_requested"] is True


def test_cancel_run_ignored_when_not_running(
    client: TestClient,
    session: Session,
) -> None:
    """已结束的分析不写停止标记。"""
    analysis = _analysis(session, status="done", stats={})

    response = client.post(f"/api/v1/analyses/{analysis.id}/cancel/run")

    assert response.status_code == 200
    assert response.json()["stats"].get("cancel_requested") is None


def test_cancel_run_ignored_during_parse(
    client: TestClient,
    session: Session,
) -> None:
    """结构解析运行中不走这个接口，避免把解析当成分析停掉。"""
    analysis = _analysis(session, status="running", stats={"parsing": True})

    response = client.post(f"/api/v1/analyses/{analysis.id}/cancel/run")

    assert response.status_code == 200
    assert response.json()["stats"].get("cancel_requested") is None


def test_snapshot_restore_roundtrip(session: Session) -> None:
    """停止后能把上一次的结果原样写回，页面继续展示原来的数据。"""
    analysis = _analysis(session, status="done", stats={})
    finding = Finding(
        analysis_id=analysis.id,
        code="RQ-ID-DUPLICATE",
        dimension="traceability",
        severity="major",
        title="编号重复",
    )
    decision = ParseDecision(
        analysis_id=analysis.id,
        role="design",
        block_index=3,
        text="块文本",
        verdict="element",
    )
    session.add_all([finding, decision])
    session.commit()
    finding_id = finding.id

    snapshot = _snapshot_consistency_results(session, analysis.id)
    _clear_consistency_results(session, analysis.id)
    assert (
        session.exec(
            select(Finding).where(Finding.analysis_id == analysis.id)
        ).all()
        == []
    )

    _restore_consistency_results(session, analysis.id, snapshot)

    restored = session.exec(
        select(Finding).where(Finding.analysis_id == analysis.id)
    ).all()
    assert [item.id for item in restored] == [finding_id]
    assert restored[0].title == "编号重复"
    decisions = session.exec(
        select(ParseDecision).where(ParseDecision.analysis_id == analysis.id)
    ).all()
    assert [item.block_index for item in decisions] == [3]


def _wait_until_settled(client: TestClient, analysis_id: str) -> dict:
    """轮询到分析离开 running。"""
    status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    for _ in range(120):
        if status["status"] != "running":
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    return status


def test_stop_run_restores_previous_results(
    client: TestClient,
    tmp_path,
    monkeypatch,
) -> None:
    """运行中被请求停止时，流水线应退出并恢复上一次的结果。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]
    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200

    # 第一次完整运行，得到"原来的数据"
    assert client.post(f"/api/v1/analyses/{analysis_id}/run").status_code == 200
    first = _wait_until_settled(client, analysis_id)
    assert first["status"] == "done"
    before = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?limit=1000"
    ).json()
    before_ids = {item["id"] for item in before}
    assert before_ids

    # 第二次运行：进入加载块阶段时由另一个会话请求停止
    original_load_blocks = pipeline._load_blocks

    def load_blocks_then_request_stop(session: Session, analysis: Analysis):
        with Session(session.get_bind()) as other:
            row = other.get(Analysis, analysis.id)
            stats = dict(row.stats or {})
            stats["cancel_requested"] = True
            row.stats = stats
            other.add(row)
            other.commit()
        return original_load_blocks(session, analysis)

    monkeypatch.setattr(pipeline, "_load_blocks", load_blocks_then_request_stop)

    assert client.post(f"/api/v1/analyses/{analysis_id}/run").status_code == 200
    stopped = _wait_until_settled(client, analysis_id)

    assert stopped["status"] == "cancelled"
    assert stopped["stats"]["cancel_requested"] is False
    after = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?limit=1000"
    ).json()
    assert {item["id"] for item in after} == before_ids
