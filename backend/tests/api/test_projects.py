"""项目接口测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import Project, ProjectDocument

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_project_tables_exist(session: Session) -> None:
    """迁移已建表：能直接写入项目与项目文档。"""
    project = Project(name="项目A", description="说明")
    session.add(project)
    session.commit()
    session.refresh(project)

    document = ProjectDocument(
        project_id=project.id,
        role="requirements",
        filename="需求.docx",
        stored_path="/tmp/需求.docx",
        sha256="abc",
        size=10,
    )
    session.add(document)
    session.commit()

    assert session.exec(select(Project)).all() == [project]
    assert session.exec(select(ProjectDocument)).all() == [document]

def test_create_and_list_projects(client: TestClient) -> None:
    """创建项目后能在列表里看到，统计初始为 0。"""
    response = client.post(
        "/api/v1/projects", json={"name": "某某项目", "description": "说明"}
    )
    assert response.status_code == 200
    created = response.json()
    assert created["name"] == "某某项目"

    listing = client.get("/api/v1/projects").json()
    summary = next(item for item in listing if item["id"] == created["id"])
    assert summary["document_count"] == 0
    assert summary["analysis_count"] == 0
    assert summary["last_status"] is None


def test_create_project_rejects_duplicate_name(client: TestClient) -> None:
    """项目名重复返回 409。"""
    first = client.post("/api/v1/projects", json={"name": "同名项目"})
    assert first.status_code == 200
    second = client.post("/api/v1/projects", json={"name": "同名项目"})
    assert second.status_code == 409


def test_create_project_rejects_blank_name(client: TestClient) -> None:
    """空项目名返回 400。"""
    response = client.post("/api/v1/projects", json={"name": "   "})
    assert response.status_code == 400


def test_update_and_delete_project(client: TestClient) -> None:
    """改名、改说明、删除项目。"""
    project_id = client.post("/api/v1/projects", json={"name": "待改名"}).json()["id"]

    updated = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "新名字", "description": "备注"},
    ).json()
    assert updated["name"] == "新名字"
    assert updated["description"] == "备注"

    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}").status_code == 404


def test_get_unknown_project_returns_404(client: TestClient) -> None:
    """取不存在的项目返回 404。"""
    response = client.get(
        "/api/v1/projects/00000000-0000-4000-8000-0000000000ff"
    )
    assert response.status_code == 404

def sample_bytes(name: str) -> bytes:
    """取内置样例文档内容。"""
    return (settings.SAMPLE_DIR / name).read_bytes()


def upload_document(
    client: TestClient, project_id: str, role: str, filename: str
) -> dict:
    """上传一份项目文档，返回接口返回体。"""
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={
            "file": (
                filename,
                sample_bytes(filename),
                DOCX_MIME,
            )
        },
        data={"role": role},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_and_delete_project_document(
    client: TestClient, tmp_path
) -> None:
    """上传、列出、删除项目文档。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "文档项目"}
    ).json()["id"]

    document = upload_document(client, project_id, "requirements", "requirements.docx")
    assert document["role"] == "requirements"
    assert Path(document["stored_path"]).exists()

    listing = client.get(f"/api/v1/projects/{project_id}/documents").json()
    assert [item["id"] for item in listing] == [document["id"]]

    response = client.delete(
        f"/api/v1/projects/{project_id}/documents/{document['id']}"
    )
    assert response.status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}/documents").json() == []


def test_upload_project_document_rejects_non_docx(
    client: TestClient, tmp_path
) -> None:
    """非 .docx 上传返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "文档项目"}
    ).json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"role": "requirements"},
    )
    assert response.status_code == 400


def test_upload_project_document_rejects_unknown_role(
    client: TestClient, tmp_path
) -> None:
    """角色非法返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "文档项目"}
    ).json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": ("requirements.docx", sample_bytes("requirements.docx"), DOCX_MIME)},
        data={"role": "unknown"},
    )
    assert response.status_code == 400

def test_parse_project_creates_analysis(
    client: TestClient, tmp_path, wait_until_settled
) -> None:
    """用项目文档发起解析：分析归属项目，文档复制进分析目录。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "解析项目"}
    ).json()["id"]
    requirements = upload_document(client, project_id, "requirements", "requirements.docx")
    design = upload_document(client, project_id, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{project_id}/parse",
        json={
            "requirements_document_id": requirements["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 200, response.text
    analysis = response.json()
    assert analysis["status"] == "running"
    assert analysis["stats"]["parsing"] is True
    assert analysis["project_id"] == project_id

    settled = wait_until_settled(analysis["id"])
    assert settled["status"] == "parsed"

    documents = client.get(f"/api/v1/analyses/{analysis['id']}/documents").json()
    assert len(documents) == 2
    for document in documents:
        assert Path(document["stored_path"]).exists()
        assert str(tmp_path) in document["stored_path"]

    analyses = client.get(f"/api/v1/projects/{project_id}/analyses").json()
    assert [item["id"] for item in analyses] == [analysis["id"]]


def test_parse_project_rejects_wrong_role(client: TestClient, tmp_path) -> None:
    """把设计文档当需求文档传，返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "解析项目"}
    ).json()["id"]
    design = upload_document(client, project_id, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{project_id}/parse",
        json={
            "requirements_document_id": design["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 400


def test_parse_project_rejects_foreign_document(
    client: TestClient, tmp_path
) -> None:
    """文档不属于该项目，返回 404。"""
    settings.DATA_DIR = tmp_path
    first = client.post("/api/v1/projects", json={"name": "甲"}).json()["id"]
    second = client.post("/api/v1/projects", json={"name": "乙"}).json()["id"]
    requirements = upload_document(client, first, "requirements", "requirements.docx")
    design = upload_document(client, second, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{first}/parse",
        json={
            "requirements_document_id": requirements["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 404

def test_delete_project_keeps_analyses(
    client: TestClient, tmp_path, wait_until_settled
) -> None:
    """删除项目后历史分析保留，归属置空。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post(
        "/api/v1/projects", json={"name": "待删项目"}
    ).json()["id"]
    requirements = upload_document(client, project_id, "requirements", "requirements.docx")
    design = upload_document(client, project_id, "design", "design.docx")
    analysis = client.post(
        f"/api/v1/projects/{project_id}/parse",
        json={
            "requirements_document_id": requirements["id"],
            "design_document_id": design["id"],
        },
    ).json()
    wait_until_settled(analysis["id"])

    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 200

    kept = client.get(f"/api/v1/analyses/{analysis['id']}").json()
    assert kept["id"] == analysis["id"]
    assert kept["project_id"] is None
