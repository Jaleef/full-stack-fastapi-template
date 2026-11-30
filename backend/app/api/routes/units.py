"""需求单元 CRUD 接口。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete
from sqlmodel import select

from app.api.deps import SessionDep
from app.api.schemas import UnitCreate, UnitUpdate
from app.models import (
    Analysis,
    AtomicRequirement,
    AtomMapping,
    AtomSource,
    RequirementUnit,
)
from app.services.entities import mark_structure_dirty

router = APIRouter(prefix="/analyses", tags=["units"])


def _analysis_or_404(session: SessionDep, analysis_id: uuid.UUID) -> Analysis:
    """确认分析存在。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status == "running":
        raise HTTPException(status_code=409, detail="分析正在运行，暂不能编辑")
    return analysis


def _unit_or_404(
    session: SessionDep,
    analysis_id: uuid.UUID,
    unit_id: uuid.UUID,
) -> RequirementUnit:
    """确认单元属于指定分析。"""
    unit = session.get(RequirementUnit, unit_id)
    if unit is None or unit.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail="需求单元不存在")
    return unit


def _next_order(session: SessionDep, analysis_id: uuid.UUID) -> int:
    """返回下一个单元顺序号。"""
    latest = session.exec(
        select(RequirementUnit.order_index)
        .where(RequirementUnit.analysis_id == analysis_id)
        .order_by(RequirementUnit.order_index.desc())
        .limit(1)
    ).first()
    return (latest or 0) + 1


def _create_fallback_atom(
    session: SessionDep,
    analysis_id: uuid.UUID,
    unit: RequirementUnit,
) -> None:
    """为手动创建/更新的单元维护一条兜底原子。"""
    text = (unit.raw_text or unit.description or "").strip()
    if not text:
        return

    atom = AtomicRequirement(
        analysis_id=analysis_id,
        text=text,
        search_text=text,
        kind=(unit.category or "other")[:32],
        variant_count=1,
        merge_method="unit_fallback",
        order_index=unit.order_index,
    )
    session.add(atom)
    session.flush()
    session.add(
        AtomSource(
            atom_id=atom.id,
            unit_id=unit.id,
            seq=0,
            span_text=text[:500],
        )
    )


def _sync_fallback_atom(
    session: SessionDep,
    unit: RequirementUnit,
) -> None:
    """同步该单元唯一的兜底原子。"""
    sources = list(
        session.exec(
            select(AtomSource).where(AtomSource.unit_id == unit.id)
        ).all()
    )
    atom_ids = [source.atom_id for source in sources]
    if not atom_ids:
        _create_fallback_atom(session, unit.analysis_id, unit)
        return

    atoms = list(
        session.exec(
            select(AtomicRequirement).where(
                AtomicRequirement.id.in_(atom_ids),
                AtomicRequirement.merge_method == "unit_fallback",
            )
        ).all()
    )
    if not atoms:
        return

    text = (unit.raw_text or unit.description or "").strip()
    for atom in atoms:
        atom.text = text
        atom.search_text = text
        atom.kind = (unit.category or "other")[:32]
        session.add(atom)
    for source in sources:
        source.span_text = text[:500]
        session.add(source)


@router.post("/{analysis_id}/units", response_model=RequirementUnit)
def create_unit(
    session: SessionDep,
    analysis_id: uuid.UUID,
    payload: UnitCreate,
) -> RequirementUnit:
    """在指定分析下新建需求单元。"""
    _analysis_or_404(session, analysis_id)
    raw_text = (payload.raw_text or payload.description).strip()

    unit = RequirementUnit(
        analysis_id=analysis_id,
        unit_key=f"manual:{uuid.uuid4().hex}",
        external_id=payload.external_id or None,
        parent_external_id=payload.parent_external_id or None,
        title=payload.title or None,
        description=payload.description,
        raw_text=raw_text,
        category=payload.category or None,
        domain=payload.domain or None,
        section_no=payload.section_no or None,
        section_title=payload.section_title or None,
        is_container=payload.is_container,
        order_index=_next_order(session, analysis_id),
    )
    session.add(unit)
    session.commit()
    session.refresh(unit)

    _create_fallback_atom(session, analysis_id, unit)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    session.refresh(unit)
    return unit


@router.patch("/{analysis_id}/units/{unit_id}", response_model=RequirementUnit)
def update_unit(
    session: SessionDep,
    analysis_id: uuid.UUID,
    unit_id: uuid.UUID,
    payload: UnitUpdate,
) -> RequirementUnit:
    """更新需求单元，并同步兜底原子。"""
    _analysis_or_404(session, analysis_id)
    unit = _unit_or_404(session, analysis_id, unit_id)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return unit

    if "description" in data:
        unit.description = data["description"]
    if "raw_text" not in data and "description" in data:
        unit.raw_text = data["description"]
    if "raw_text" in data and data["raw_text"] is not None:
        unit.raw_text = data["raw_text"]

    for field in (
        "external_id",
        "parent_external_id",
        "title",
        "category",
        "domain",
        "section_no",
        "section_title",
        "is_container",
    ):
        if field in data:
            setattr(unit, field, data[field])

    _sync_fallback_atom(session, unit)
    session.add(unit)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    session.refresh(unit)
    return unit


@router.delete("/{analysis_id}/units/{unit_id}")
def delete_unit(
    session: SessionDep,
    analysis_id: uuid.UUID,
    unit_id: uuid.UUID,
) -> dict[str, str]:
    """删除需求单元，并清理其原子来源与孤立原子。"""
    _analysis_or_404(session, analysis_id)
    unit = _unit_or_404(session, analysis_id, unit_id)
    sources = list(
        session.exec(
            select(AtomSource).where(AtomSource.unit_id == unit.id)
        ).all()
    )
    atom_ids = {source.atom_id for source in sources}

    session.exec(delete(AtomSource).where(AtomSource.unit_id == unit.id))

    for atom_id in atom_ids:
        remaining = session.exec(
            select(AtomSource.id).where(AtomSource.atom_id == atom_id)
        ).first()
        if remaining is not None:
            continue
        session.exec(delete(AtomMapping).where(AtomMapping.atom_id == atom_id))
        session.exec(delete(AtomicRequirement).where(AtomicRequirement.id == atom_id))

    session.delete(unit)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    return {"deleted": str(unit_id)}
