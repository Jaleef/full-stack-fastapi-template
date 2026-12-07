"""创建分析：保存两份文档并写入解析统计。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlmodel import Session

from app.core.config import settings
from app.models import Analysis, AnalysisDocument
from app.services.documents import (
    DocumentError,
    document_stats,
    file_hash,
    save_upload,
    version_hint,
)


def parse_document(
    role: str,
    filename: str,
    content: bytes,
    analysis_id: uuid.UUID,
) -> tuple[AnalysisDocument, dict[str, Any]]:
    """保存文档并做结构解析；失败抛 ValueError。"""
    target_dir = settings.DATA_DIR / "uploads" / str(analysis_id)
    try:
        target = save_upload(target_dir, role, filename, content)
        stats = document_stats(role, filename, target)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc

    document = AnalysisDocument(
        analysis_id=analysis_id,
        role=role,
        filename=filename,
        stored_path=str(target),
        sha256=file_hash(content),
        size=len(content),
        version_hint=version_hint(filename),
        warnings=stats["warnings"],
    )
    return document, stats


def create_analysis_with_documents(
    session: Session,
    title: str,
    files: list[tuple[str, str, bytes]],
    project_id: uuid.UUID | None = None,
) -> Analysis:
    """创建分析并保存两份文档。"""
    analysis = Analysis(
        title=title.strip() or "未命名分析",
        status="parsed",
        profile="generic",
        project_id=project_id,
        llm_enabled=settings.llm_enabled,
        model=settings.LLM_MODEL if settings.llm_enabled else None,
        embedding_model=(
            settings.EMBEDDING_MODEL if settings.embedding_enabled else None
        ),
        embedding_dim=settings.EMBEDDING_DIM,
    )
    session.add(analysis)
    session.flush()

    stats_list: list[dict[str, Any]] = []
    for role, filename, content in files:
        document, stats = parse_document(role, filename, content, analysis.id)
        session.add(document)
        stats_list.append(stats)

    analysis.stats = {
        "documents": stats_list,
        "total_blocks": sum(item["blocks"] for item in stats_list),
        "total_tables": sum(item["tables"] for item in stats_list),
    }
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis
