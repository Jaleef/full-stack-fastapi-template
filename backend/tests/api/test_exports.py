"""G6 导出接口测试。"""

from __future__ import annotations

import csv
import io
import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import Analysis, Finding
from app.services.exporters import safe_filename


def _seed(session: Session) -> Analysis:
    """写入一条带问题的分析。"""
    analysis = Analysis(
        title="导出/测试",
        status="done",
        progress=100,
        stats={
            "documents": [
                {
                    "role": "requirements",
                    "blocks": 10,
                }
            ]
        },
    )
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    session.add(
        Finding(
            analysis_id=analysis.id,
            code="T-001",
            dimension="structural",
            severity="major",
            title="测试问题",
            detail="问题详情",
            status="confirmed",
            unit_refs=["u1"],
        )
    )
    session.commit()
    return analysis


def test_safe_filename() -> None:
    """文件名应去掉路径分隔符。"""
    assert safe_filename("导出/测试") == "导出_测试"
    assert safe_filename("  ") == "analysis"


def test_export_markdown(client: TestClient, session: Session) -> None:
    """Markdown 应包含标题、问题状态和下载头。"""
    analysis = _seed(session)

    response = client.get(
        f"/api/v1/analyses/{analysis.id}/export?format=md"
    )

    assert response.status_code == 200
    text = response.content.decode("utf-8")
    assert "# 一致性分析报告" in text
    assert "## 需求单元" in text
    assert "## 设计要素" in text
    assert "测试问题" in text
    assert "confirmed" in text
    assert "attachment;" in response.headers["content-disposition"]
    assert ".md" in response.headers["content-disposition"]


def test_export_csv_has_bom_and_status(
    client: TestClient,
    session: Session,
) -> None:
    """CSV 应有 UTF-8 BOM、状态列和问题行。"""
    analysis = _seed(session)

    response = client.get(
        f"/api/v1/analyses/{analysis.id}/export?format=csv"
    )

    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    text = response.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0][:4] == ["code", "severity", "dimension", "status"]
    assert rows[1][0] == "T-001"
    assert rows[1][3] == "confirmed"
    assert ".csv" in response.headers["content-disposition"]


def test_export_unknown_analysis_and_format(
    client: TestClient,
    session: Session,
) -> None:
    """未知分析 404，非法格式 400。"""
    analysis = _seed(session)

    assert client.get(
        f"/api/v1/analyses/{uuid.uuid4()}/export"
    ).status_code == 404
    assert client.get(
        f"/api/v1/analyses/{analysis.id}/export?format=pdf"
    ).status_code == 400
