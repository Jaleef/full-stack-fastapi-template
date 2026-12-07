"""I2 异构夹具：英文表格型与条款型 docx 全流程。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.core.config import settings


def _save(doc: Document, path: Path) -> bytes:
    """保存 docx 并返回内容。"""
    doc.save(path)
    return path.read_bytes()


def _requirements_table(path: Path) -> bytes:
    """英文表格型需求文档。"""
    doc = Document()
    doc.add_heading("1 Requirements", level=1)
    table = doc.add_table(rows=1, cols=4)
    header = table.rows[0].cells
    header[0].text = "Requirement ID"
    header[1].text = "Parent ID"
    header[2].text = "Requirement Description"
    header[3].text = "Test Procedure"
    for requirement_id, parent, description in [
        (
            "REQ-001",
            "",
            "The system shall allow users to log in with a username and password.",
        ),
        (
            "REQ-002",
            "REQ-001",
            "The system shall display an error message when login fails.",
        ),
        (
            "REQ-003",
            "",
            "The system shall export a report to CSV.",
        ),
    ]:
        row = table.add_row().cells
        row[0].text = requirement_id
        row[1].text = parent
        row[2].text = description
        row[3].text = "Manual test"
    return _save(doc, path)


def _requirements_clause(path: Path) -> bytes:
    """英文条款型需求文档。"""
    doc = Document()
    doc.add_heading("1 Requirements", level=1)
    doc.add_heading("1.1 Login", level=2)
    doc.add_paragraph(
        "REQ-101 The system shall allow users to log in with a username and password."
    )
    doc.add_paragraph(
        "REQ-102 The system must display an error message when login fails."
    )
    doc.add_heading("1.2 Reporting", level=2)
    doc.add_paragraph("REQ-103 The system shall export reports to CSV.")
    return _save(doc, path)


def _design(path: Path) -> bytes:
    """英文设计文档：模块表 + 字段表 + 约束表。"""
    doc = Document()
    doc.add_heading("1 Design", level=1)

    module = doc.add_table(rows=1, cols=6)
    header = module.rows[0].cells
    for index, label in enumerate(
        [
            "Module ID",
            "Module Name",
            "Description",
            "Interface",
            "Input",
            "Output",
        ]
    ):
        header[index].text = label
    row = module.add_row().cells
    for index, value in enumerate(
        [
            "MOD-001",
            "Login Module",
            "Handles user authentication and login errors.",
            "POST /api/login",
            "username, password",
            "session token",
        ]
    ):
        row[index].text = value

    fields = doc.add_table(rows=1, cols=3)
    field_header = fields.rows[0].cells
    field_header[0].text = "Field Name"
    field_header[1].text = "Field Type"
    field_header[2].text = "Field Meaning"
    for name, field_type, meaning in [
        ("username", "string", "login name"),
        ("password_hash", "string", "hashed password"),
    ]:
        field_row = fields.add_row().cells
        field_row[0].text = name
        field_row[1].text = field_type
        field_row[2].text = meaning

    constraints = doc.add_table(rows=1, cols=2)
    constraints.rows[0].cells[0].text = "Constraint"
    constraints.rows[0].cells[1].text = "Value"
    constraint_row = constraints.add_row().cells
    constraint_row[0].text = "Protocol"
    constraint_row[1].text = "HTTPS"

    return _save(doc, path)


def _run_workflow(
    client: TestClient,
    tmp_path: Path,
    requirements: bytes,
) -> dict:
    """上传、运行并轮询到完成。"""
    settings.DATA_DIR = tmp_path
    response = client.post(
        "/api/v1/analyses",
        data={"title": "I2 heterogeneous"},
        files={
            "requirements": (
                "requirements.docx",
                requirements,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
            "design": (
                "design.docx",
                _design(tmp_path / "design.docx"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        },
    )
    assert response.status_code == 200

    analysis_id = response.json()["id"]
    configured = client.patch(
        f"/api/v1/analyses/{analysis_id}/config",
        json={
            "requirements": {"page_start": 1, "page_end": 0},
            "design": {"page_start": 1, "page_end": 0},
        },
    )
    assert configured.status_code == 200
    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    for _ in range(240):
        parsed_status = client.get(f"/api/v1/analyses/{analysis_id}").json()
        if parsed_status["status"] != "running":
            break
        time.sleep(0.5)
    started = client.post(f"/api/v1/analyses/{analysis_id}/run")
    assert started.status_code == 200

    status = started.json()
    for _ in range(60):
        if status["status"] in {"done", "failed"}:
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()

    return status


@pytest.mark.parametrize("fixture", ["table", "clause"])
def test_heterogeneous_english_docs(
    client: TestClient,
    tmp_path: Path,
    fixture: str,
) -> None:
    """英文表格型/条款型需求都能走完解析与规则流水线。"""
    if fixture == "table":
        requirements = _requirements_table(tmp_path / "requirements.docx")
    else:
        requirements = _requirements_clause(tmp_path / "requirements.docx")

    status = _run_workflow(client, tmp_path, requirements)

    assert status["status"] == "done"
    assert status["progress"] == 100
    assert status["stats"]["units"] > 0
    assert status["stats"]["elements"] > 0
    assert status["stats"]["findings"] > 0

    analysis_id = status["id"]
    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=200"
    ).json()
    elements = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?limit=200"
    ).json()
    assert units
    assert any(element["kind"] == "module" for element in elements)
    assert any(element["kind"] == "data_table" for element in elements)
    assert any(element["kind"] == "constraint" for element in elements)
