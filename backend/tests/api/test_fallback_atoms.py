"""J5 兜底原子与编辑同步测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings


def _parsed_sample(client: TestClient, tmp_path) -> tuple[str, list[dict]]:
    """创建并解析样例，返回 analysis_id 与单元。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]
    parsed = client.post(f"/api/v1/analyses/{analysis_id}/parse")
    assert parsed.status_code == 200
    units = client.get(
        f"/api/v1/analyses/{analysis_id}/units?limit=200"
    ).json()
    return analysis_id, units


def test_parse_creates_one_fallback_atom_per_unit(
    client: TestClient,
    tmp_path,
) -> None:
    """解析后每个单元都应有兜底原子与来源。"""
    analysis_id, units = _parsed_sample(client, tmp_path)

    atoms = client.get(
        f"/api/v1/analyses/{analysis_id}/atoms?limit=200"
    ).json()
    sources = client.get(
        f"/api/v1/analyses/{analysis_id}/atom-sources"
    ).json()

    assert len(atoms) == len(units)
    assert all(atom["merge_method"] == "unit_fallback" for atom in atoms)
    assert len(sources) == len(units)
    assert {source["unit_id"] for source in sources} == {
        unit["id"] for unit in units
    }
    assert all(source["span_text"] for source in sources)


def test_edit_unit_syncs_fallback_atom(
    client: TestClient,
    tmp_path,
) -> None:
    """编辑单元后其兜底原子文本应同步。"""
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

    assert atom["text"] == "手工修改后的需求描述。"
    assert atom["merge_method"] == "unit_fallback"
