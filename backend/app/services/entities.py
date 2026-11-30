"""结构编辑后的分析状态维护。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlmodel import Session

from app.models import Analysis


def mark_structure_dirty(
    session: Session,
    analysis_id: uuid.UUID,
) -> Analysis | None:
    """标记需求/设计已修改，旧一致性结果可能过期。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        return None

    stats = dict(analysis.stats or {})
    stats["dirty"] = True
    stats["dirty_at"] = datetime.now(UTC).isoformat()
    analysis.stats = stats
    analysis.status = "parsed"
    analysis.progress = 0
    analysis.stage = "dirty"
    analysis.error = None
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis
