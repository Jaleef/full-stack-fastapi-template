"""G1 分析上传与查询接口测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.core.config import settings


def test_create_sample_analysis(client: TestClient, tmp_path) -> None:
    """样例分析应落盘、切块并返回统计。"""
    settings.DATA_DIR = tmp_path

    response = client.post("/api/v1/analyses/sample")

    assert response.status_code == 200
    analysis = response.json()
    assert analysis["status"] == "parsed"
    assert analysis["stats"]["total_blocks"] > 0
    assert len(analysis["stats"]["documents"]) == 2

    analyses = client.get("/api/v1/analyses").json()
    assert any(item["id"] == analysis["id"] for item in analyses)

    documents = client.get(
        f"/api/v1/analyses/{analysis['id']}/documents"
    ).json()
    assert {item["role"] for item in documents} == {"requirements", "design"}
    assert all(item["sha256"] for item in documents)


def test_upload_analysis(client: TestClient, tmp_path) -> None:
    """上传两份 docx 应返回 200 和块统计。"""
    settings.DATA_DIR = tmp_path
    requirements = settings.SAMPLE_DIR / "requirements.docx"
    design = settings.SAMPLE_DIR / "design.docx"

    response = client.post(
        "/api/v1/analyses",
        data={"title": "上传测试"},
        files={
            "requirements": (
                "requirements.docx",
                requirements.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
            "design": (
                "design.docx",
                design.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["title"] == "上传测试"
    assert payload["stats"]["total_blocks"] > 0
    roles = {
        item["role"]
        for item in payload["stats"]["documents"]
    }
    assert roles == {"requirements", "design"}


def test_upload_rejects_non_docx(client: TestClient, tmp_path) -> None:
    """非 docx 文件应返回 400。"""
    settings.DATA_DIR = tmp_path
    response = client.post(
        "/api/v1/analyses",
        files={
            "requirements": ("requirements.txt", b"not a docx", "text/plain"),
            "design": ("design.txt", b"not a docx", "text/plain"),
        },
    )

    assert response.status_code == 400


def test_run_requires_parsed_structure(client: TestClient, tmp_path) -> None:
    """未解析结构时运行应拒绝，而不是自动重新解析。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    response = client.post(f"/api/v1/analyses/{analysis_id}/run")

    assert response.status_code == 409
    assert "解析" in response.json()["detail"]
    current = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert current["status"] == "parsed"


def test_run_pipeline_reaches_done(
    client: TestClient,
    tmp_path,
    wait_until_settled,
) -> None:
    """运行接口应在后台推进到 done。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "parsed"

    started = client.post(f"/api/v1/analyses/{analysis_id}/run")
    assert started.status_code == 200

    status = started.json()
    for _ in range(60):
        if status["status"] in {"done", "failed"}:
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()

    assert status["status"] == "done"
    assert status["progress"] == 100
    assert status["stats"]["units"] > 0
    assert status["stats"]["elements"] > 0
    assert status["stats"]["findings"] > 0


def test_update_config_changes_block_counts(
    client: TestClient,
    tmp_path,
) -> None:
    """切换抽取来源后，两份文档的块数应变化。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    response = client.patch(
        f"/api/v1/analyses/{analysis_id}/config",
        json={
            "requirements": {"source": "tables"},
            "design": {"source": "paragraphs"},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    documents = {
        item["role"]: item
        for item in payload["stats"]["documents"]
    }
    requirements = documents["requirements"]
    design = documents["design"]

    assert requirements["source"] == "tables"
    assert requirements["blocks"] == requirements["tables"]
    assert requirements["paragraphs"] == 0
    assert design["source"] == "paragraphs"
    assert design["blocks"] == design["paragraphs"]
    assert design["tables"] == 0
    assert payload["stats"]["total_blocks"] != created["stats"]["total_blocks"]
    assert payload["stage"] == "reparsed"


def test_update_config_rejects_invalid_source(
    client: TestClient,
    tmp_path,
) -> None:
    """非法 source 应返回 400。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()

    response = client.patch(
        f"/api/v1/analyses/{created['id']}/config",
        json={"source": "unknown"},
    )

    assert response.status_code == 400
