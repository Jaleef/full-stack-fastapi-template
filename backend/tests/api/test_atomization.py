"""需求单元与原子需求分离生成测试。"""

from __future__ import annotations

import uuid

from sqlmodel import Session, select

from app.models import Analysis, AtomicRequirement, AtomSource, RequirementUnit
from app.services.pipeline import _atomize_units
from app.services.requirements import AtomDraft


def _analysis(session: Session) -> Analysis:
    analysis = Analysis(title="原子化测试", status="parsed")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def _unit(
    session: Session,
    analysis_id: uuid.UUID,
    index: int,
    text: str,
) -> RequirementUnit:
    unit = RequirementUnit(
        analysis_id=analysis_id,
        unit_key=f"REQ-{index:03d}",
        title=f"单元 {index}",
        description=text,
        raw_text=text,
        order_index=index,
    )
    session.add(unit)
    session.commit()
    session.refresh(unit)
    return unit


def test_atomize_units_writes_atoms_and_sources_in_one_batch(
    session: Session,
    monkeypatch,
) -> None:
    """一批单元应生成多条原子，分类来自 LLM 拆分结果。"""
    analysis = _analysis(session)
    first = _unit(session, analysis.id, 1, "系统应支持登录。登录失败时应提示错误。")
    second = _unit(session, analysis.id, 2, "系统应记录审计日志。")

    def fake_split(_client, text: str, _context: str) -> list[AtomDraft]:
        if "登录" in text:
            return [
                AtomDraft(text="系统应支持登录。", spans=["系统应支持登录。"], kind="functional"),
                AtomDraft(
                    text="登录失败时应提示错误。",
                    spans=["登录失败时应提示错误。"],
                    kind="ui",
                ),
            ]
        return [
            AtomDraft(text="系统应记录审计日志。", spans=["系统应记录审计日志。"], kind="security")
        ]

    monkeypatch.setattr("app.services.pipeline.split_atoms", fake_split)

    count = _atomize_units(
        session,
        [first, second],
        start_order=0,
        client=object(),
        embedder=None,
    )

    assert count == 3
    atoms = session.exec(
        select(AtomicRequirement)
        .where(AtomicRequirement.analysis_id == analysis.id)
        .order_by(AtomicRequirement.order_index)
    ).all()
    assert [atom.kind for atom in atoms] == ["functional", "ui", "security"]
    assert [atom.order_index for atom in atoms] == [0, 1, 2]
    assert first.category is None
    assert second.category is None

    sources = session.exec(
        select(AtomSource).where(
            AtomSource.atom_id.in_([atom.id for atom in atoms])
        )
    ).all()
    assert len(sources) == 3
    assert {source.unit_id for source in sources} == {first.id, second.id}


def test_atomize_units_keeps_one_fallback_atom_per_unit(
    session: Session,
    monkeypatch,
) -> None:
    """LLM 未返回原子时，每个单元仍保留一条 other 兜底原子。"""
    analysis = _analysis(session)
    unit = _unit(session, analysis.id, 1, "系统应支持查询。")

    def empty_split(_client, _text: str, _context: str) -> list[AtomDraft]:
        return []

    monkeypatch.setattr("app.services.pipeline.split_atoms", empty_split)

    assert _atomize_units(
        session,
        [unit],
        start_order=5,
        client=object(),
        embedder=None,
    ) == 1

    atom = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).one()
    assert atom.kind == "other"
    assert atom.order_index == 5
