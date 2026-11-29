"""G5 状态与复核接口测试。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import (
    Analysis,
    AtomicRequirement,
    AtomMapping,
    DesignElement,
    Finding,
)


def _seed(session: Session) -> tuple[Finding, AtomMapping]:
    """写入一条问题和一条映射。"""
    analysis = Analysis(title="复核测试")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    atom = AtomicRequirement(
        analysis_id=analysis.id,
        text="系统应支持登录",
        kind="functional",
    )
    element = DesignElement(
        analysis_id=analysis.id,
        element_key="login",
        kind="module",
        name="登录模块",
    )
    finding = Finding(
        analysis_id=analysis.id,
        code="T-001",
        dimension="structural",
        severity="major",
        title="测试问题",
    )
    session.add_all([atom, element, finding])
    session.commit()
    session.refresh(atom)
    session.refresh(element)
    session.refresh(finding)

    mapping = AtomMapping(
        analysis_id=analysis.id,
        atom_id=atom.id,
        element_id=element.id,
        relation="uncertain",
    )
    session.add(mapping)
    session.commit()
    session.refresh(mapping)
    return finding, mapping


def test_update_finding_status(
    client: TestClient,
    session: Session,
) -> None:
    """问题状态与备注应落库。"""
    finding, _mapping = _seed(session)

    response = client.patch(
        f"/api/v1/findings/{finding.id}",
        params={"status": "confirmed", "note": "已人工确认"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "confirmed"
    assert payload["note"] == "已人工确认"

    session.refresh(finding)
    assert finding.status == "confirmed"


def test_update_finding_rejects_invalid_status(
    client: TestClient,
    session: Session,
) -> None:
    """非法问题状态应返回 400。"""
    finding, _mapping = _seed(session)

    response = client.patch(
        f"/api/v1/findings/{finding.id}",
        params={"status": "invalid"},
    )

    assert response.status_code == 400


def test_review_mapping(
    client: TestClient,
    session: Session,
) -> None:
    """映射复核状态与备注应落库。"""
    _finding, mapping = _seed(session)

    response = client.patch(
        f"/api/v1/mappings/{mapping.id}",
        params={"review_status": "accepted", "review_note": "证据充分"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["review_status"] == "accepted"
    assert payload["review_note"] == "证据充分"

    session.refresh(mapping)
    assert mapping.review_status == "accepted"


def test_review_mapping_rejects_invalid_status(
    client: TestClient,
    session: Session,
) -> None:
    """非法复核状态应返回 400。"""
    _finding, mapping = _seed(session)

    response = client.patch(
        f"/api/v1/mappings/{mapping.id}",
        params={"review_status": "invalid"},
    )

    assert response.status_code == 400


def test_review_unknown_ids_return_404(client: TestClient) -> None:
    """不存在的问题/映射应返回 404。"""
    assert client.patch(
        f"/api/v1/findings/{uuid.uuid4()}",
        params={"status": "confirmed"},
    ).status_code == 404
    assert client.patch(
        f"/api/v1/mappings/{uuid.uuid4()}",
        params={"review_status": "accepted"},
    ).status_code == 404
