"""问题状态接口。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from app.api.deps import SessionDep
from app.domain import FindingStatus
from app.models import Finding

router = APIRouter(prefix="/findings", tags=["findings"])

FINDING_STATUSES = {item.value for item in FindingStatus}


@router.patch("/{finding_id}", response_model=Finding)
def update_finding(
    session: SessionDep,
    finding_id: uuid.UUID,
    status: str,
    note: str | None = None,
) -> Finding:
    """更新问题的处理状态或复核备注。"""
    finding = session.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="问题不存在")

    value = status.strip().lower()
    if value not in FINDING_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"status 必须是 {sorted(FINDING_STATUSES)}",
        )

    finding.status = value
    if note is not None:
        finding.note = note
    finding.updated_at = datetime.now(UTC)
    session.add(finding)
    session.commit()
    session.refresh(finding)
    return finding
