"""G8 主链路 API 测试：上传 → 运行 → 审计 → 复核 → 导出。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.core.config import settings


def test_full_analysis_workflow(
    client: TestClient,
    tmp_path,
    wait_until_settled,
) -> None:
    """主链路应能完成并导出复核后的问题。"""
    settings.DATA_DIR = tmp_path

    created = client.post("/api/v1/analyses/sample")
    assert created.status_code == 200
    analysis_id = created.json()["id"]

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

    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=5"
    ).json()
    elements = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?limit=5"
    ).json()
    findings = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?limit=5"
    ).json()

    assert units
    assert elements
    assert findings

    finding_id = findings[0]["id"]
    reviewed = client.patch(
        f"/api/v1/findings/{finding_id}",
        params={"status": "confirmed", "note": "端到端复核"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "confirmed"

    confirmed = client.get(
        f"/api/v1/analyses/{analysis_id}/findings?status=confirmed"
    ).json()
    assert any(item["id"] == finding_id for item in confirmed)

    markdown = client.get(
        f"/api/v1/analyses/{analysis_id}/export?format=md"
    )
    csv_response = client.get(
        f"/api/v1/analyses/{analysis_id}/export?format=csv"
    )

    assert markdown.status_code == 200
    assert "confirmed" in markdown.content.decode("utf-8")
    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert "confirmed" in csv_response.content.decode("utf-8-sig")
