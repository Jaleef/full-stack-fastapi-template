"""J7 CRUD 组合与运行中保护测试。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import (
    Analysis,
    AtomicRequirement,
    AtomSource,
    DesignElement,
    RequirementUnit,
)


def _analysis(session: Session, status: str = "parsed") -> Analysis:
    """创建测试分析。"""
    analysis = Analysis(
        title="J7 CRUD 组合测试",
        status=status,
        stats={"structure_parsed": True, "dirty": False},
    )
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def test_multi_entity_crud_and_dirty(
    client: TestClient,
    session: Session,
) -> None:
    """多单元/多要素的创建、更新、删除与 dirty 应协同正确。"""
    analysis = _analysis(session)

    units = [
        client.post(
            f"/api/v1/analyses/{analysis.id}/units",
            json={
                "external_id": f"REQ-{index}",
                "description": f"需求 {index}",
            },
        ).json()
        for index in range(3)
    ]
    assert len({unit["unit_key"] for unit in units}) == 3
    assert [unit["order_index"] for unit in units] == sorted(
        unit["order_index"] for unit in units
    )
    assert len(
        session.exec(
            select(AtomicRequirement).where(
                AtomicRequirement.analysis_id == analysis.id
            )
        ).all()
    ) == 3

    elements = [
        client.post(
            f"/api/v1/analyses/{analysis.id}/elements",
            json={"kind": "module", "name": f"模块 {index}"},
        ).json()
        for index in range(2)
    ]
    assert len({element["element_key"] for element in elements}) == 2

    updated = client.patch(
        f"/api/v1/analyses/{analysis.id}/units/{units[0]['id']}",
        json={"description": "更新后的需求"},
    )
    assert updated.status_code == 200

    updated_element = client.patch(
        f"/api/v1/analyses/{analysis.id}/elements/{elements[0]['id']}",
        json={"name": "更新后的模块"},
    )
    assert updated_element.status_code == 200

    status = client.get(f"/api/v1/analyses/{analysis.id}").json()
    assert status["stats"]["dirty"] is True

    deleted = client.delete(
        f"/api/v1/analyses/{analysis.id}/units/{units[1]['id']}"
    )
    assert deleted.status_code == 200
    assert session.get(RequirementUnit, uuid.UUID(units[1]["id"])) is None

    remaining_units = client.get(
        f"/api/v1/analyses/{analysis.id}/units"
    ).json()
    assert len(remaining_units) == 2

    atoms = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).all()
    assert len(atoms) == 2

    deleted_element = client.delete(
        f"/api/v1/analyses/{analysis.id}/elements/{elements[1]['id']}"
    )
    assert deleted_element.status_code == 200
    assert session.get(DesignElement, uuid.UUID(elements[1]["id"])) is None


def test_running_analysis_blocks_edits(
    client: TestClient,
    session: Session,
) -> None:
    """运行中的分析禁止单元/要素增删改。"""
    analysis = _analysis(session)
    unit = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "运行前单元"},
    ).json()
    element = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "module", "name": "运行前模块"},
    ).json()

    analysis.status = "running"
    session.add(analysis)
    session.commit()

    assert client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "运行中新增"},
    ).status_code == 409
    assert client.patch(
        f"/api/v1/analyses/{analysis.id}/units/{unit['id']}",
        json={"description": "运行中修改"},
    ).status_code == 409
    assert client.delete(
        f"/api/v1/analyses/{analysis.id}/units/{unit['id']}"
    ).status_code == 409
    assert client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "module", "name": "运行中模块"},
    ).status_code == 409
    assert client.patch(
        f"/api/v1/analyses/{analysis.id}/elements/{element['id']}",
        json={"name": "运行中修改"},
    ).status_code == 409
    assert client.delete(
        f"/api/v1/analyses/{analysis.id}/elements/{element['id']}"
    ).status_code == 409

    assert session.get(RequirementUnit, uuid.UUID(unit["id"])) is not None
    assert session.get(DesignElement, uuid.UUID(element["id"])) is not None


def test_delete_unit_does_not_remove_shared_atom_used_by_other_unit(
    client: TestClient,
    session: Session,
) -> None:
    """删除单元只清理没有其他来源的原子。"""
    analysis = _analysis(session)
    first = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "共享原子来源一"},
    ).json()
    second = client.post(
        f"/api/v1/analyses/{analysis.id}/units",
        json={"description": "共享原子来源二"},
    ).json()
    atom = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).first()
    assert atom is not None

    # 模拟合并后的人工共享：把第二个单元的 source 指向同一个原子。
    session.add(
        AtomSource(
            atom_id=atom.id,
            unit_id=uuid.UUID(second["id"]),
            seq=0,
            span_text="共享",
        )
    )
    session.commit()

    client.delete(f"/api/v1/analyses/{analysis.id}/units/{first['id']}")

    assert session.get(AtomicRequirement, atom.id) is not None
