"""J2 需求单元 CRUD 测试。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import (
    Analysis,
    AtomicRequirement,
    AtomMapping,
    AtomSource,
    RequirementUnit,
)


def _analysis(session: Session) -> Analysis:
    """创建测试分析。"""
    analysis = Analysis(title="J2 单元测试")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def test_create_unit_with_fallback_atom(
    client: TestClient,
    session: Session,
) -> None:
    """创建单元应自动生成兜底原子与来源。"""
    analysis = _analysis(session)

    response = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={
            "external_id": "REQ-NEW-1",
            "title": "新需求",
            "description": "系统应支持手动新增需求。",
            "category": "functional",
            "domain": "平台",
        },
    )

    assert response.status_code == 200
    unit = response.json()
    assert unit["unit_key"].startswith("manual:")
    assert unit["external_id"] == "REQ-NEW-1"
    assert unit["raw_text"] == "系统应支持手动新增需求。"

    atoms = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).all()
    assert len(atoms) == 1
    assert atoms[0].merge_method == "unit_fallback"
    assert atoms[0].text == "系统应支持手动新增需求。"

    sources = session.exec(
        select(AtomSource).where(AtomSource.unit_id == uuid.UUID(unit["id"]))
    ).all()
    assert len(sources) == 1
    assert sources[0].span_text == "系统应支持手动新增需求。"


def test_update_unit_syncs_fallback_atom(
    client: TestClient,
    session: Session,
) -> None:
    """编辑单元后，兜底原子文本与来源应同步。"""
    analysis = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "旧描述", "category": "functional"},
    ).json()

    response = client.patch(
        f"/api/v1/analyses/{analysis.id}/units/{created['id']}",
        json={"description": "新描述", "category": "interface"},
    )

    assert response.status_code == 200
    unit = response.json()
    assert unit["description"] == "新描述"
    assert unit["raw_text"] == "新描述"

    atom = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).one()
    assert atom.text == "新描述"
    assert atom.kind == "interface"


def test_delete_unit_removes_unit_and_orphan_atoms(
    client: TestClient,
    session: Session,
) -> None:
    """删除单元应清理来源与没有其他来源的原子。"""
    analysis = _analysis(session)
    first = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "需求一"},
    ).json()
    second = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "需求二"},
    ).json()

    response = client.delete(
        f"/api/v1/analyses/{analysis.id}/units/{first['id']}"
    )

    assert response.status_code == 200
    assert session.get(RequirementUnit, uuid.UUID(first["id"])) is None
    assert session.get(RequirementUnit, uuid.UUID(second["id"])) is not None

    remaining_atoms = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).all()
    assert len(remaining_atoms) == 1
    assert remaining_atoms[0].text == "需求二"

    assert session.exec(
        select(AtomSource).where(AtomSource.unit_id == uuid.UUID(first["id"]))
    ).all() == []


def test_unit_crud_rejects_cross_analysis(
    client: TestClient,
    session: Session,
) -> None:
    """单元操作必须校验 analysis 归属。"""
    first = _analysis(session)
    second = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{first.id}/units",
        json={"description": "归属测试"},
    ).json()

    assert client.patch(
        f"/api/v1/analyses/{second.id}/units/{created['id']}",
        json={"description": "不应成功"},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/analyses/{second.id}/units/{created['id']}"
    ).status_code == 404


def test_create_unit_validates_input(
    client: TestClient,
    session: Session,
) -> None:
    """空描述应返回 422。"""
    analysis = _analysis(session)

    response = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "   "},
    )

    assert response.status_code == 422


def test_delete_unit_cleans_mapping(
    client: TestClient,
    session: Session,
) -> None:
    """删除单元时，孤立原子对应的 mapping 也应清理。"""
    analysis = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "待删除需求"},
    ).json()
    atom = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).one()
    element = _element(session, analysis)
    mapping = AtomMapping(
        analysis_id=analysis.id,
        atom_id=atom.id,
        element_id=element.id,
        relation="uncertain",
    )
    session.add(mapping)
    session.commit()
    mapping_id = mapping.id

    client.delete(f"/api/v1/analyses/{analysis.id}/units/{created['id']}")

    assert session.get(AtomMapping, mapping_id) is None


def _element(session: Session, analysis: Analysis):
    """构造一个最小设计要素。"""
    from app.models import DesignElement

    element = DesignElement(
        analysis_id=analysis.id,
        element_key=f"manual:{uuid.uuid4().hex}",
        kind="module",
        name="测试模块",
    )
    session.add(element)
    session.commit()
    session.refresh(element)
    return element
