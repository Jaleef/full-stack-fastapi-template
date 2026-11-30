"""J3 设计要素 CRUD 测试。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import (
    Analysis,
    AtomicRequirement,
    AtomMapping,
    DesignElement,
)


def _analysis(session: Session) -> Analysis:
    """创建测试分析。"""
    analysis = Analysis(title="J3 设计要素测试")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def test_create_element(
    client: TestClient,
    session: Session,
) -> None:
    """新建设计要素应生成 manual key 与默认 raw_text。"""
    analysis = _analysis(session)

    response = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={
            "kind": "module",
            "name": "登录模块",
            "code": "MOD-1",
            "domain": "平台",
            "description": "处理用户登录。",
            "interface": "POST /login",
            "fields": [{"name": "username", "type": "string"}],
            "attributes": {"api_endpoints": ["POST /login"]},
        },
    )

    assert response.status_code == 200
    element = response.json()
    assert element["element_key"].startswith("manual:")
    assert element["kind"] == "module"
    assert element["name"] == "登录模块"
    assert element["raw_text"] == "登录模块\n处理用户登录。"
    assert element["fields"][0]["name"] == "username"


def test_update_element(
    client: TestClient,
    session: Session,
) -> None:
    """编辑名称/描述后应同步 raw_text。"""
    analysis = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={
            "kind": "module",
            "name": "旧模块",
            "description": "旧描述",
        },
    ).json()

    response = client.patch(
        f"/api/v1/analyses/{analysis.id}/elements/{created['id']}",
        json={
            "kind": "submodule",
            "name": "新模块",
            "description": "新描述",
            "domain": "降水仪",
        },
    )

    assert response.status_code == 200
    element = response.json()
    assert element["kind"] == "submodule"
    assert element["name"] == "新模块"
    assert element["domain"] == "降水仪"
    assert element["raw_text"] == "新模块\n新描述"


def test_delete_element_cleans_mapping(
    client: TestClient,
    session: Session,
) -> None:
    """删除设计要素应清理其映射边。"""
    analysis = _analysis(session)
    element = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "module", "name": "待删除模块"},
    ).json()
    atom = AtomicRequirement(
        analysis_id=analysis.id,
        text="测试原子",
        kind="functional",
    )
    session.add(atom)
    session.commit()
    session.refresh(atom)
    mapping = AtomMapping(
        analysis_id=analysis.id,
        atom_id=atom.id,
        element_id=uuid.UUID(element["id"]),
        relation="uncertain",
    )
    session.add(mapping)
    session.commit()
    mapping_id = mapping.id

    response = client.delete(
        f"/api/v1/analyses/{analysis.id}/elements/{element['id']}"
    )

    assert response.status_code == 200
    assert session.get(DesignElement, uuid.UUID(element["id"])) is None
    assert session.get(AtomMapping, mapping_id) is None


def test_element_crud_rejects_cross_analysis(
    client: TestClient,
    session: Session,
) -> None:
    """要素操作必须校验 analysis 归属。"""
    first = _analysis(session)
    second = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{first.id}/elements",
        json={"kind": "module", "name": "归属测试"},
    ).json()

    assert client.patch(
        f"/api/v1/analyses/{second.id}/elements/{created['id']}",
        json={"name": "不应成功"},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/analyses/{second.id}/elements/{created['id']}"
    ).status_code == 404


def test_element_validation(
    client: TestClient,
    session: Session,
) -> None:
    """非法 kind 与空名称应返回 422。"""
    analysis = _analysis(session)

    assert client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "unknown", "name": "非法类型"},
    ).status_code == 422
    assert client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "module", "name": "   "},
    ).status_code == 422


def test_element_update_empty_payload_is_noop(
    client: TestClient,
    session: Session,
) -> None:
    """空 PATCH 不应修改要素。"""
    analysis = _analysis(session)
    created = client.post(
        f"/api/v1/analyses/{analysis.id}/elements",
        json={"kind": "data_table", "name": "用户信息表"},
    ).json()

    response = client.patch(
        f"/api/v1/analyses/{analysis.id}/elements/{created['id']}",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "用户信息表"
