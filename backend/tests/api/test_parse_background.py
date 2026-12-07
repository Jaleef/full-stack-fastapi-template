"""解析接口后台化测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import (
    Analysis,
    AtomicRequirement,
    AtomMapping,
    AtomSource,
    DesignElement,
    Finding,
    ParseDecision,
    RequirementUnit,
)
from app.services import pipeline
from app.services.pipeline import (
    _clear_design_results,
    _clear_requirement_results,
    _restore_parse_scope,
    _snapshot_parse_scope,
)


def test_parse_returns_immediately(
    client: TestClient,
    tmp_path,
    wait_until_settled,
) -> None:
    """解析接口应立即返回 running + parsing，并在后台跑到 parsed。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    response = client.post(f"/api/v1/analyses/{analysis_id}/parse")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "running"
    assert body["stats"]["parsing"] is True

    settled = wait_until_settled(analysis_id)
    assert settled["status"] == "parsed"
    assert settled["stats"]["parsing"] is False


def test_parse_rejects_when_running(
    client: TestClient,
    session: Session,
) -> None:
    """解析运行中再次调用应返回 409。

    TestClient 会等后台任务结束才返回，因此直接把分析置为 running 再调接口。
    """
    analysis = Analysis(title="运行中", status="running", stats={"parsing": True})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    response = client.post(f"/api/v1/analyses/{analysis.id}/parse")

    assert response.status_code == 409


def test_snapshot_restore_roundtrip_requirements(session: Session) -> None:
    """需求范围快照能原样写回。"""
    analysis = Analysis(title="快照往返", status="parsed", stats={})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    unit = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="REQ-001",
        raw_text="原文",
    )
    session.add(unit)
    session.commit()
    session.refresh(unit)

    atom = AtomicRequirement(
        analysis_id=analysis.id,
        text="原子断言",
        kind="功能",
    )
    session.add(atom)
    session.commit()
    session.refresh(atom)

    source = AtomSource(unit_id=unit.id, atom_id=atom.id, seq=0)
    finding = Finding(
        analysis_id=analysis.id,
        code="RQ-ID-DUPLICATE",
        dimension="traceability",
        severity="major",
        title="编号重复",
    )
    decision = ParseDecision(
        analysis_id=analysis.id,
        role="requirements",
        block_index=1,
        text="块文本",
        verdict="requirement",
    )
    session.add_all([source, finding, decision])
    session.commit()
    unit_id, atom_id, finding_id = unit.id, atom.id, finding.id

    snapshot = _snapshot_parse_scope(session, analysis.id, "requirements")
    _clear_requirement_results(session, analysis.id)
    assert (
        session.exec(
            select(RequirementUnit).where(
                RequirementUnit.analysis_id == analysis.id
            )
        ).all()
        == []
    )

    _restore_parse_scope(session, analysis.id, "requirements", snapshot)

    units = session.exec(
        select(RequirementUnit).where(RequirementUnit.analysis_id == analysis.id)
    ).all()
    atoms = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).all()
    findings = session.exec(
        select(Finding).where(Finding.analysis_id == analysis.id)
    ).all()
    assert [item.id for item in units] == [unit_id]
    assert [item.id for item in atoms] == [atom_id]
    assert [item.id for item in findings] == [finding_id]
    assert atoms[0].text == "原子断言"


@pytest.mark.parametrize("scope", ["requirements", "design"])
def test_cancel_reparse_restores_previous_data(
    client: TestClient,
    tmp_path,
    monkeypatch,
    wait_until_settled,
    scope: str,
) -> None:
    """取消重新解析后，结构数据与一致性结果应与解析前完全一致。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "parsed"
    assert client.post(f"/api/v1/analyses/{analysis_id}/run").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "done"

    def ids(path: str) -> set[str]:
        return {
            item["id"]
            for item in client.get(
                f"/api/v1/analyses/{analysis_id}/{path}?limit=1000"
            ).json()
        }

    paths = (
        "units",
        "atoms",
        "elements",
        "findings",
        "mappings",
        "parse-decisions",
    )
    before = {path: ids(path) for path in paths}
    assert before["units"] and before["elements"] and before["findings"]

    original = pipeline._load_blocks

    def load_blocks_then_request_cancel(session, analysis):
        with Session(session.get_bind()) as other:
            row = other.get(Analysis, analysis.id)
            stats = dict(row.stats or {})
            stats["cancel_requested"] = True
            row.stats = stats
            other.add(row)
            other.commit()
        return original(session, analysis)

    monkeypatch.setattr(
        pipeline, "_load_blocks", load_blocks_then_request_cancel
    )

    assert (
        client.post(
            f"/api/v1/analyses/{analysis_id}/parse/{scope}"
        ).status_code
        == 200
    )
    stopped = wait_until_settled(analysis_id)

    assert stopped["status"] == "cancelled"
    assert stopped["stats"]["parsing"] is False
    assert stopped["stats"]["structure_parsed"] is True
    after = {path: ids(path) for path in paths}
    assert after == before


def test_snapshot_restore_roundtrip_design(session: Session) -> None:
    """设计范围快照能原样写回，需求侧数据保持不变。"""
    analysis = Analysis(title="设计快照往返", status="parsed", stats={})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    unit = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="REQ-001",
        raw_text="原文",
    )
    session.add(unit)
    session.commit()
    session.refresh(unit)

    atom = AtomicRequirement(
        analysis_id=analysis.id,
        text="原子断言",
        kind="功能",
    )
    session.add(atom)
    session.commit()
    session.refresh(atom)

    element = DesignElement(
        analysis_id=analysis.id,
        element_key="EL-001",
        kind="module",
        name="主控模块",
    )
    session.add(element)
    session.commit()
    session.refresh(element)

    source = AtomSource(unit_id=unit.id, atom_id=atom.id, seq=0)
    mapping = AtomMapping(
        analysis_id=analysis.id,
        atom_id=atom.id,
        element_id=element.id,
        relation="satisfy",
    )
    decision = ParseDecision(
        analysis_id=analysis.id,
        role="design",
        block_index=1,
        text="块文本",
        verdict="element",
    )
    session.add_all([source, mapping, decision])
    session.commit()
    unit_id, element_id, mapping_id = unit.id, element.id, mapping.id

    snapshot = _snapshot_parse_scope(session, analysis.id, "design")
    _clear_design_results(session, analysis.id)
    assert (
        session.exec(
            select(DesignElement).where(DesignElement.analysis_id == analysis.id)
        ).all()
        == []
    )

    _restore_parse_scope(session, analysis.id, "design", snapshot)

    elements = session.exec(
        select(DesignElement).where(DesignElement.analysis_id == analysis.id)
    ).all()
    mappings = session.exec(
        select(AtomMapping).where(AtomMapping.analysis_id == analysis.id)
    ).all()
    # 需求侧不在设计范围的清理与恢复里，必须原样保留
    units = session.exec(
        select(RequirementUnit).where(
            RequirementUnit.analysis_id == analysis.id
        )
    ).all()
    assert [item.id for item in elements] == [element_id]
    assert [item.id for item in mappings] == [mapping_id]
    assert [item.id for item in units] == [unit_id]
    assert elements[0].name == "主控模块"

def test_parse_failure_restores_previous_data(
    client: TestClient,
    tmp_path,
    monkeypatch,
    wait_until_settled,
) -> None:
    """解析失败时恢复解析前的数据，并标记为失败。"""
    settings.DATA_DIR = tmp_path
    analysis_id = client.post("/api/v1/analyses/sample").json()["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "parsed"
    before = client.get(f"/api/v1/analyses/{analysis_id}/units").json()
    assert before

    def boom(_session, _analysis):
        raise RuntimeError("模拟解析失败")

    monkeypatch.setattr(pipeline, "_load_blocks", boom)

    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/analyses/{analysis_id}/parse")

    after = client.get(f"/api/v1/analyses/{analysis_id}/units").json()
    assert [item["id"] for item in after] == [item["id"] for item in before]

    status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert status["status"] == "failed"
    assert "模拟解析失败" in status["error"]
    assert status["stats"]["parsing"] is False


def test_run_failure_restores_previous_results(
    client: TestClient,
    tmp_path,
    monkeypatch,
    wait_until_settled,
) -> None:
    """一致性分析失败时恢复上一次的问题与映射。"""
    settings.DATA_DIR = tmp_path
    analysis_id = client.post("/api/v1/analyses/sample").json()["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "parsed"
    assert client.post(f"/api/v1/analyses/{analysis_id}/run").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "done"

    before = client.get(f"/api/v1/analyses/{analysis_id}/findings").json()
    assert before

    def boom(_session, _analysis):
        raise RuntimeError("模拟一致性分析失败")

    monkeypatch.setattr(pipeline, "_load_blocks", boom)

    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/analyses/{analysis_id}/run")

    after = client.get(f"/api/v1/analyses/{analysis_id}/findings").json()
    assert [item["id"] for item in after] == [item["id"] for item in before]

    status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert status["status"] == "failed"
    assert "模拟一致性分析失败" in status["error"]

def test_parse_reports_missing_source_document(
    client: TestClient, tmp_path
) -> None:
    """源文档丢失时给出中文明确提示，而不是 python-docx 的英文报错。"""
    settings.DATA_DIR = tmp_path
    analysis_id = client.post("/api/v1/analyses/sample").json()["id"]
    for path in (settings.DATA_DIR / "uploads" / analysis_id).glob("*.docx"):
        path.unlink()

    with pytest.raises(ValueError):
        client.post(f"/api/v1/analyses/{analysis_id}/parse")

    status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert status["status"] == "failed"
    assert "源文档已丢失" in status["error"]
