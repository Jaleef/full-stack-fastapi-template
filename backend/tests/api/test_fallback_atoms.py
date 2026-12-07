"""J5 兜底原子与编辑同步测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.core.config import settings


def _parsed_sample(client: TestClient, tmp_path) -> tuple[str, list[dict]]:
    """创建并解析样例，返回 analysis_id 与单元。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]
    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    for _ in range(240):
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()
        if status["status"] != "running":
            break
        time.sleep(0.5)
    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=200"
    ).json()
    return analysis_id, units


def test_parse_creates_one_fallback_atom_per_unit(
    client: TestClient,
    tmp_path,
    no_llm,
) -> None:
    """LLM 不可用时每个单元仍有一条兜底原子与来源。"""
    _ = no_llm
    analysis_id, units = _parsed_sample(client, tmp_path)

    atoms = client.get(
        f"/api/v1/analyses/{analysis_id}/atoms?limit=200"
    ).json()
    sources = client.get(
        f"/api/v1/analyses/{analysis_id}/atom-sources"
    ).json()

    assert len(atoms) == len(units)
    assert all(atom["kind"] == "other" for atom in atoms)
    assert len(sources) == len(units)
    assert {source["unit_id"] for source in sources} == {
        unit["id"] for unit in units
    }
    assert all(source["span_text"] for source in sources)


def test_edit_unit_keeps_llm_atom_unchanged(
    client: TestClient,
    tmp_path,
    no_llm,
) -> None:
    """编辑单元不应覆盖已经生成的原子；手工兜底同步由编辑接口负责。"""
    _ = no_llm
    analysis_id, units = _parsed_sample(client, tmp_path)
    unit = units[0]

    response = client.patch(
        f"/api/v1/analyses/{analysis_id}/units/{unit['id']}",
        json={
            "description": "手工修改后的需求描述。",
            "raw_text": "手工修改后的需求描述。",
        },
    )
    assert response.status_code == 200

    sources = client.get(
        f"/api/v1/analyses/{analysis_id}/atom-sources"
    ).json()
    atom_id = next(
        source["atom_id"]
        for source in sources
        if source["unit_id"] == unit["id"]
    )
    atoms = client.get(
        f"/api/v1/analyses/{analysis_id}/atoms?limit=200"
    ).json()
    atom = next(item for item in atoms if item["id"] == atom_id)

    assert atom["text"] != "手工修改后的需求描述。"
    assert atom["kind"] == "other"
