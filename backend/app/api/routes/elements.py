"""设计要素 CRUD 接口。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete
from sqlmodel import select

from app.api.deps import SessionDep
from app.api.schemas import ElementCreate, ElementUpdate
from app.models import Analysis, AtomMapping, DesignElement
from app.services.entities import mark_structure_dirty

router = APIRouter(prefix="/analyses", tags=["elements"])


def _analysis_or_404(session: SessionDep, analysis_id: uuid.UUID) -> Analysis:
    """确认分析存在。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status == "running":
        raise HTTPException(status_code=409, detail="分析正在运行，暂不能编辑")
    return analysis


def _element_or_404(
    session: SessionDep,
    analysis_id: uuid.UUID,
    element_id: uuid.UUID,
) -> DesignElement:
    """确认设计要素属于指定分析。"""
    element = session.get(DesignElement, element_id)
    if element is None or element.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail="设计要素不存在")
    return element


def _next_order(session: SessionDep, analysis_id: uuid.UUID) -> int:
    """返回下一个要素顺序号。"""
    latest = session.exec(
        select(DesignElement.order_index)
        .where(DesignElement.analysis_id == analysis_id)
        .order_by(DesignElement.order_index.desc())
        .limit(1)
    ).first()
    return (latest or 0) + 1


def _raw_text(payload: ElementCreate) -> str:
    """生成设计要素原文。"""
    if payload.raw_text:
        return payload.raw_text
    return "\n".join(
        part
        for part in (payload.name, payload.description or "")
        if part
    )


@router.post("/{analysis_id}/elements", response_model=DesignElement)
def create_element(
    session: SessionDep,
    analysis_id: uuid.UUID,
    payload: ElementCreate,
) -> DesignElement:
    """在指定分析下新建设计要素。"""
    _analysis_or_404(session, analysis_id)

    element = DesignElement(
        analysis_id=analysis_id,
        element_key=f"manual:{uuid.uuid4().hex}",
        kind=payload.kind.value,
        name=payload.name,
        code=payload.code or None,
        parent_code=payload.parent_code or None,
        level=payload.level or None,
        domain=payload.domain or None,
        section_no=payload.section_no or None,
        section_title=payload.section_title or None,
        caption=payload.caption or None,
        description=payload.description or None,
        interface=payload.interface or None,
        input=payload.input or None,
        output=payload.output or None,
        performance=payload.performance or None,
        constraints=payload.constraints or None,
        test_points=payload.test_points or None,
        narrative=payload.narrative or None,
        fields=list(payload.fields or []),
        attributes=dict(payload.attributes or {}),
        raw_text=_raw_text(payload),
        order_index=_next_order(session, analysis_id),
    )
    session.add(element)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    session.refresh(element)
    return element


@router.patch("/{analysis_id}/elements/{element_id}", response_model=DesignElement)
def update_element(
    session: SessionDep,
    analysis_id: uuid.UUID,
    element_id: uuid.UUID,
    payload: ElementUpdate,
) -> DesignElement:
    """更新设计要素。"""
    _analysis_or_404(session, analysis_id)
    element = _element_or_404(session, analysis_id, element_id)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return element

    for field, value in data.items():
        if field == "kind":
            if value is not None:
                element.kind = value.value
            continue
        if field in {"fields", "attributes"} and value is None:
            continue
        setattr(element, field, value)

    if (
        "raw_text" not in data
        and ("name" in data or "description" in data)
    ):
        element.raw_text = "\n".join(
            part
            for part in (element.name, element.description or "")
            if part
        )

    session.add(element)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    session.refresh(element)
    return element


@router.delete("/{analysis_id}/elements/{element_id}")
def delete_element(
    session: SessionDep,
    analysis_id: uuid.UUID,
    element_id: uuid.UUID,
) -> dict[str, str]:
    """删除设计要素，并清理其映射边。"""
    _analysis_or_404(session, analysis_id)
    element = _element_or_404(session, analysis_id, element_id)
    session.exec(
        delete(AtomMapping).where(AtomMapping.element_id == element.id)
    )
    session.delete(element)
    session.commit()
    mark_structure_dirty(session, analysis_id)
    return {"deleted": str(element_id)}
