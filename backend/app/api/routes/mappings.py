"""映射复核接口。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.deps import SessionDep
from app.domain import ReviewStatus
from app.models import AtomMapping

router = APIRouter(prefix="/mappings", tags=["mappings"])

REVIEW_STATUSES = {item.value for item in ReviewStatus}


@router.patch("/{mapping_id}", response_model=AtomMapping)
def review_mapping(
    session: SessionDep,
    mapping_id: uuid.UUID,
    review_status: str,
    review_note: str | None = None,
) -> AtomMapping:
    """接受、推翻或备注一条映射。"""
    mapping = session.get(AtomMapping, mapping_id)
    if mapping is None:
        raise HTTPException(status_code=404, detail="映射不存在")

    value = review_status.strip().lower()
    if value not in REVIEW_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"review_status 必须是 {sorted(REVIEW_STATUSES)}",
        )

    mapping.review_status = value
    if review_note is not None:
        mapping.review_note = review_note
    session.add(mapping)
    session.commit()
    session.refresh(mapping)
    return mapping
