"""J8 解析→编辑→运行工作流测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.core.config import settings


def test_run_preserves_manual_unit_and_element_edits(
    client: TestClient,
    tmp_path,
    no_llm,
    wait_until_settled,
) -> None:
    """一致性运行不得清空解析后手动编辑的单元和要素。"""
    _ = no_llm
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert wait_until_settled(analysis_id)["status"] == "parsed"
    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=200"
    ).json()
    assert units

    unit_id = units[0]["id"]
    edited_description = "手工编辑后的需求描述，必须在运行后保留。"
    edited = client.patch(
        f"/api/v1/analyses/{analysis_id}/units/{unit_id}",
        json={
            "description": edited_description,
            "raw_text": edited_description,
        },
    )
    assert edited.status_code == 200

    element = client.post(
        f"/api/v1/analyses/{analysis_id}/elements",
        json={
            "kind": "module",
            "name": "手工新增模块",
            "description": "运行后不能丢失。",
        },
    )
    assert element.status_code == 200
    element_id = element.json()["id"]

    before_units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=1000"
    ).json()
    before_elements = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?limit=1000"
    ).json()
    before_unit_ids = {item["id"] for item in before_units}
    before_element_ids = {item["id"] for item in before_elements}

    started = client.post(f"/api/v1/analyses/{analysis_id}/run")
    assert started.status_code == 200
    status = started.json()
    for _ in range(90):
        if status["status"] in {"done", "failed"}:
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()

    assert status["status"] == "done"
    assert status["stats"]["dirty"] is False
    assert status["stats"]["findings"] > 0

    units_after = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=200"
    ).json()
    edited_after = next(item for item in units_after if item["id"] == unit_id)
    assert edited_after["description"] == edited_description
    assert edited_after["raw_text"] == edited_description

    elements_after = client.get(
        f"/api/v1/analyses/{analysis_id}/elements?limit=1000"
    ).json()
    assert any(item["id"] == element_id for item in elements_after)
    assert {item["id"] for item in units_after} == before_unit_ids
    assert {item["id"] for item in elements_after} == before_element_ids
