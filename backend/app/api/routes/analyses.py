"""分析任务接口：上传、解析、运行、查询与导出。"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
)
from sqlmodel import select

from app.api.deps import SessionDep
from app.core.config import settings
from app.models import (
    Analysis,
    AnalysisDocument,
    AtomicRequirement,
    AtomMapping,
    DesignElement,
    Finding,
    ParseDecision,
    RequirementUnit,
)
from app.services.docx_reader import iter_blocks
from app.services.pipeline import run_pipeline_task

router = APIRouter(prefix="/analyses", tags=["analyses"])

VERSION_RE = re.compile(r"V(\d+(?:\.\d+)+)", re.IGNORECASE)


def _version_hint(filename: str) -> str | None:
    """从文件名提取版本号。"""
    match = VERSION_RE.search(filename)
    return f"V{match.group(1)}" if match else None


def _page_range(role: str) -> tuple[int, int | None]:
    """按角色返回 .env 中配置的解析页范围。"""
    if role == "requirements":
        return (
            settings.REQUIREMENT_PAGE_START,
            settings.REQUIREMENT_PAGE_END or None,
        )
    return (
        settings.DESIGN_PAGE_START,
        settings.DESIGN_PAGE_END or None,
    )


def _parse_document(
    role: str,
    filename: str,
    content: bytes,
    analysis_id: uuid.UUID,
) -> tuple[AnalysisDocument, dict[str, Any]]:
    """保存文档并做结构解析。"""
    if not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail=f"{role} 必须是 .docx")
    if not content:
        raise HTTPException(status_code=400, detail=f"{role} 文件为空")

    target_dir = settings.DATA_DIR / "uploads" / str(analysis_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{role}.docx"
    target.write_bytes(content)

    page_start, page_end = _page_range(role)
    try:
        blocks = list(
            iter_blocks(
                target,
                page_start=page_start,
                page_end=page_end,
            )
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=f"{role} 文档解析失败：{exc}",
        ) from exc

    kinds = Counter(block.kind.value for block in blocks)
    pages = max((block.page for block in blocks), default=0)
    warnings: list[str] = []
    if not blocks:
        warnings.append("页范围内没有解析到结构块")

    document = AnalysisDocument(
        analysis_id=analysis_id,
        role=role,
        filename=filename,
        stored_path=str(target),
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        version_hint=_version_hint(filename),
        warnings=warnings,
    )
    stats = {
        "role": role,
        "filename": filename,
        "blocks": len(blocks),
        "tables": kinds.get("table", 0),
        "paragraphs": kinds.get("paragraph", 0),
        "images": kinds.get("image", 0),
        "pages": pages,
        "page_start": page_start,
        "page_end": page_end,
        "warnings": warnings,
    }
    return document, stats


def _create_analysis(
    session: SessionDep,
    title: str,
    files: list[tuple[str, str, bytes]],
) -> Analysis:
    """创建分析并保存两份文档。"""
    analysis = Analysis(
        title=title.strip() or "未命名分析",
        status="parsed",
        profile="generic",
        llm_enabled=settings.llm_enabled,
        model=settings.LLM_MODEL if settings.llm_enabled else None,
        embedding_model=(
            settings.EMBEDDING_MODEL
            if settings.embedding_enabled
            else None
        ),
        embedding_dim=settings.EMBEDDING_DIM,
    )
    session.add(analysis)
    session.flush()

    document_stats: list[dict[str, Any]] = []
    for role, filename, content in files:
        document, stats = _parse_document(
            role,
            filename,
            content,
            analysis.id,
        )
        session.add(document)
        document_stats.append(stats)

    analysis.stats = {
        "documents": document_stats,
        "total_blocks": sum(item["blocks"] for item in document_stats),
        "total_tables": sum(item["tables"] for item in document_stats),
    }
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


@router.post("", response_model=Analysis)
async def create_analysis(
    session: SessionDep,
    requirements: UploadFile = File(...),
    design: UploadFile = File(...),
    title: str = Form(""),
) -> Analysis:
    """上传两份文档，切块并返回解析统计。"""
    files = [
        (
            "requirements",
            requirements.filename or "requirements.docx",
            await requirements.read(),
        ),
        (
            "design",
            design.filename or "design.docx",
            await design.read(),
        ),
    ]
    return _create_analysis(
        session,
        title or Path(files[0][1]).stem,
        files,
    )


@router.post("/sample", response_model=Analysis)
def create_sample_analysis(session: SessionDep) -> Analysis:
    """使用内置样例文档创建分析。"""
    requirements = settings.SAMPLE_DIR / "requirements.docx"
    design = settings.SAMPLE_DIR / "design.docx"
    if not requirements.exists() or not design.exists():
        raise HTTPException(status_code=404, detail="内置样例文档不存在")
    return _create_analysis(
        session,
        "内置样例分析",
        [
            ("requirements", requirements.name, requirements.read_bytes()),
            ("design", design.name, design.read_bytes()),
        ],
    )


@router.get("", response_model=list[Analysis])
def list_analyses(
    session: SessionDep, skip: int = 0, limit: int = 50
) -> list[Analysis]:
    """按创建时间倒序列出分析记录。"""
    statement = (
        select(Analysis)
        .order_by(Analysis.created_at.desc())
        .offset(max(0, skip))
        .limit(min(max(1, limit), 200))
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}", response_model=Analysis)
def get_analysis(session: SessionDep, analysis_id: uuid.UUID) -> Analysis:
    """返回单次分析的进度与统计。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    return analysis


@router.get("/{analysis_id}/documents", response_model=list[AnalysisDocument])
def list_documents(
    session: SessionDep, analysis_id: uuid.UUID
) -> list[AnalysisDocument]:
    """返回该分析上传的文档信息。"""
    if session.get(Analysis, analysis_id) is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    statement = (
        select(AnalysisDocument)
        .where(AnalysisDocument.analysis_id == analysis_id)
        .order_by(AnalysisDocument.role)
    )
    return list(session.exec(statement).all())


@router.patch("/{analysis_id}/config", response_model=Analysis)
def update_analysis_config(
    session: SessionDep, analysis_id: uuid.UUID, config: dict[str, Any]
) -> Analysis:
    """更新抽取配置并重新执行结构解析。"""
    ...


@router.post("/{analysis_id}/run", response_model=Analysis)
def start_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台启动完整分析流水线。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status == "running":
        return analysis

    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    background_tasks.add_task(
        run_pipeline_task,
        analysis.id,
        session.get_bind(),
    )
    return analysis


@router.post("/{analysis_id}/rerun", response_model=Analysis)
def rerun_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """复检一次分析并计算差异。"""
    ...


@router.delete("/{analysis_id}")
def delete_analysis(session: SessionDep, analysis_id: uuid.UUID) -> dict[str, str]:
    """删除分析记录及其存储文件。"""
    ...


@router.get("/{analysis_id}/parse-decisions", response_model=list[ParseDecision])
def list_parse_decisions(
    session: SessionDep, analysis_id: uuid.UUID, role: str | None = None
) -> list[ParseDecision]:
    """返回解析审计用的块级判定结果。"""
    ...


@router.get("/{analysis_id}/units", response_model=list[RequirementUnit])
def list_units(
    session: SessionDep, analysis_id: uuid.UUID, uncovered: bool = False
) -> list[RequirementUnit]:
    """返回需求单元。"""
    ...


@router.get("/{analysis_id}/atoms", response_model=list[AtomicRequirement])
def list_atoms(
    session: SessionDep, analysis_id: uuid.UUID, with_sources: bool = False
) -> list[AtomicRequirement]:
    """返回合并后的原子需求。"""
    ...


@router.get("/{analysis_id}/elements", response_model=list[DesignElement])
def list_elements(
    session: SessionDep,
    analysis_id: uuid.UUID,
    kind: str | None = None,
    domain: str | None = None,
) -> list[DesignElement]:
    """返回设计要素。"""
    ...


@router.get("/{analysis_id}/mappings", response_model=list[AtomMapping])
def list_mappings(
    session: SessionDep,
    analysis_id: uuid.UUID,
    relation: str | None = None,
    domain: str | None = None,
) -> list[AtomMapping]:
    """返回原子与要素的映射。"""
    ...


@router.get("/{analysis_id}/findings", response_model=list[Finding])
def list_findings(
    session: SessionDep,
    analysis_id: uuid.UUID,
    severity: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
) -> list[Finding]:
    """返回问题清单，支持按严重度、维度和状态过滤。"""
    ...


@router.get("/{analysis_id}/export")
def export_analysis(
    session: SessionDep, analysis_id: uuid.UUID, format: str = "md"
) -> Response:
    """导出 Markdown 或 CSV 报告。"""
    ...
