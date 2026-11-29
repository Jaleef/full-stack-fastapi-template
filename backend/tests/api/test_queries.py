"""G4 查询接口测试。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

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


def _seed(session: Session) -> dict:
    """写入一组查询测试数据。"""
    analysis = Analysis(title="查询测试")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    units = [
        RequirementUnit(
            analysis_id=analysis.id,
            unit_key=f"u{index}",
            title=f"需求{index}",
            section_no="3.1",
            raw_text=f"需求{index}",
            order_index=index,
        )
        for index in range(1, 4)
    ]
    elements = [
        DesignElement(
            analysis_id=analysis.id,
            element_key="e1",
            kind="module",
            name="登录模块",
            domain="平台",
            order_index=1,
        ),
        DesignElement(
            analysis_id=analysis.id,
            element_key="e2",
            kind="data_table",
            name="用户信息表",
            domain="降水仪",
            order_index=2,
        ),
    ]
    atoms = [
        AtomicRequirement(
            analysis_id=analysis.id,
            text=f"原子{index}",
            kind="functional",
            order_index=index,
        )
        for index in range(1, 3)
    ]
    session.add_all([*units, *elements, *atoms])
    session.commit()
    for item in [*units, *elements, *atoms]:
        session.refresh(item)

    mappings = [
        AtomMapping(
            analysis_id=analysis.id,
            atom_id=atoms[0].id,
            element_id=elements[0].id,
            relation="satisfy",
        ),
        AtomMapping(
            analysis_id=analysis.id,
            atom_id=atoms[1].id,
            element_id=elements[1].id,
            relation="uncertain",
        ),
    ]
    findings = [
        Finding(
            analysis_id=analysis.id,
            code="T-MAJOR",
            dimension="structural",
            severity="major",
            title="重大问题",
        ),
        Finding(
            analysis_id=analysis.id,
            code="T-MINOR",
            dimension="completeness",
            severity="minor",
            title="次要问题",
        ),
    ]
    session.add_all([*mappings, *findings])
    session.add(
        AtomSource(
            atom_id=atoms[0].id,
            unit_id=units[0].id,
            span_text="需求1",
        )
    )
    session.commit()

    return {
        "analysis": analysis,
        "units": units,
        "elements": elements,
        "atoms": atoms,
    }


def test_units_pagination_and_uncovered(
    client: TestClient,
    session: Session,
) -> None:
    """单元分页与未覆盖过滤应正确。"""
    data = _seed(session)
    analysis_id = data["analysis"].id

    first_page = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=2"
    ).json()
    second_page = client.get(
        f"/api/v1/analyses/{analysis_id}/units?skip=2&limit=2"
    ).json()
    uncovered = client.get(
        f"/api/v1/analyses/{analysis_id}/units?uncovered=true"
    ).json()

    assert len(first_page) == 2
    assert len(second_page) == 1
    assert len(uncovered) == 2


def test_atoms_pagination(client: TestClient, session: Session) -> None:
    """原子分页应正确。"""
    analysis_id = _seed(session)["analysis"].id

    response = client.get(
        f"/api/v1/analyses/{analysis_id}/atoms?limit=1"
    )

    assert response.status_code == 200
    assert len(response.json()) == 1


def test_atom_sources(client: TestClient, session: Session) -> None:
    """原子来源应返回单元关联。"""
    analysis_id = _seed(session)["analysis"].id

    response = client.get(
        f"/api/v1/analyses/{analysis_id}/atom-sources"
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["span_text"] == "需求1"


def test_parse_decisions(client: TestClient, session: Session) -> None:
    """块判定支持角色过滤。"""
    analysis_id = _seed(session)["analysis"].id
    session.add(
        ParseDecision(
            analysis_id=analysis_id,
            role="design",
            block_index=1,
            section_no="5.1",
            text="模块设计",
            verdict="element",
            kind="module",
            reason="规则识别",
        )
    )
    session.commit()

    response = client.get(
        f"/api/v1/analyses/{analysis_id}/parse-decisions?role=design"
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["verdict"] == "element"


def test_elements_filter(client: TestClient, session: Session) -> None:
    """设计要素支持 kind/domain 过滤。"""
    analysis_id = _seed(session)["analysis"].id

    modules = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?kind=module"
    ).json()
    platform = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?domain=平台"
    ).json()

    assert len(modules) == 1
    assert modules[0]["name"] == "登录模块"
    assert len(platform) == 1


def test_mappings_filter(client: TestClient, session: Session) -> None:
    """映射支持 relation/domain 过滤。"""
    analysis_id = _seed(session)["analysis"].id

    satisfied = client.get(
        f"/api/v1/analyses/{analysis_id}/mappings?relation=satisfy"
    ).json()
    platform = client.get(
        f"/api/v1/analyses/{analysis_id}/mappings?domain=平台"
    ).json()

    assert len(satisfied) == 1
    assert satisfied[0]["relation"] == "satisfy"
    assert len(platform) == 1


def test_findings_filter(client: TestClient, session: Session) -> None:
    """问题支持 severity/dimension/status 过滤。"""
    analysis_id = _seed(session)["analysis"].id

    major = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?severity=major"
    ).json()
    completeness = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?dimension=completeness"
    ).json()

    assert len(major) == 1
    assert major[0]["title"] == "重大问题"
    assert len(completeness) == 1
    assert completeness[0]["title"] == "次要问题"


def test_query_unknown_analysis_returns_404(
    client: TestClient,
) -> None:
    """不存在的分析应返回 404。"""
    response = client.get(f"/api/v1/analyses/{uuid.uuid4()}/units")

    assert response.status_code == 404
