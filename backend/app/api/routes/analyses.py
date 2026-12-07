"""分析任务接口：上传、解析、运行、查询与导出。"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import Counter
from datetime import UTC, datetime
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
    AtomSource,
    DesignElement,
    Finding,
    ParseDecision,
    RequirementUnit,
)
from app.services.docx_reader import iter_blocks
from app.services.exporters import render_csv, render_markdown, safe_filename
from app.services.pipeline import (
    parse_structure_task,
    rerun_pipeline_task,
    run_pipeline_task,
    validate_run_ready,
)

router = APIRouter(prefix="/analyses", tags=["analyses"])

VERSION_RE = re.compile(r"V(\d+(?:\.\d+)+)", re.IGNORECASE)
SOURCE_VALUES = {"all", "tables", "paragraphs", "images"}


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
        "source": "all",
        "warnings": warnings,
    }
    return document, stats


def _filter_blocks(blocks, source: str):
    """按配置的抽取来源过滤结构块。"""
    if source == "all":
        return blocks
    return [block for block in blocks if block.kind.value == source[:-1]]


def _role_config(config: dict[str, Any], role: str) -> dict[str, Any]:
    """读取角色的重解析配置。"""
    value = config.get(role)
    return value if isinstance(value, dict) else {}


def _validate_source(source: Any) -> str:
    """校验来源枚举。"""
    value = str(source or "all").strip().lower()
    if value not in SOURCE_VALUES:
        raise HTTPException(
            status_code=400,
            detail=f"source 必须是 {sorted(SOURCE_VALUES)}",
        )
    return value


def _config_page_range(
    role: str,
    role_config: dict[str, Any],
) -> tuple[int, int | None]:
    """配置优先，否则用 .env 页范围。"""
    default_start, default_end = _page_range(role)
    start = int(role_config.get("page_start", default_start))
    end_value = role_config.get("page_end", default_end)
    end = int(end_value) if end_value not in (None, 0) else None
    if start < 1:
        raise HTTPException(status_code=400, detail="page_start 必须 >= 1")
    if end is not None and end < start:
        raise HTTPException(status_code=400, detail="page_end 不能小于 page_start")
    return start, end


def _reparse_document(
    document: AnalysisDocument,
    role_config: dict[str, Any],
) -> dict[str, Any]:
    """按配置重新切块并返回新统计。"""
    source = _validate_source(role_config.get("source", "all"))
    fields = role_config.get("fields")
    if fields is not None and not (
        isinstance(fields, list)
        and all(isinstance(item, str) for item in fields)
    ):
        raise HTTPException(status_code=400, detail="fields 必须是字符串数组")

    page_start, page_end = _config_page_range(document.role, role_config)
    blocks = list(
        iter_blocks(
            document.stored_path,
            page_start=page_start,
            page_end=page_end,
        )
    )
    filtered = _filter_blocks(blocks, source)
    kinds = Counter(block.kind.value for block in filtered)
    return {
        "role": document.role,
        "filename": document.filename,
        "blocks": len(filtered),
        "tables": kinds.get("table", 0),
        "paragraphs": kinds.get("paragraph", 0),
        "images": kinds.get("image", 0),
        "pages": max((block.page for block in filtered), default=0),
        "page_start": page_start,
        "page_end": page_end,
        "source": source,
        "fields": fields or [],
        "warnings": [],
    }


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
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")

    documents = list(
        session.exec(
            select(AnalysisDocument).where(
                AnalysisDocument.analysis_id == analysis_id
            )
        ).all()
    )
    if len(documents) != 2:
        raise HTTPException(status_code=400, detail="分析缺少文档")

    merged: dict[str, Any] = dict(analysis.config or {})
    role_keys = {"source", "fields", "page_start", "page_end"}
    if any(role in config for role in ("requirements", "design")):
        for role in ("requirements", "design"):
            incoming = config.get(role)
            if incoming is None:
                continue
            if not isinstance(incoming, dict):
                raise HTTPException(status_code=400, detail=f"{role} 配置必须是对象")
            merged[role] = {**_role_config(merged, role), **incoming}
        for key, value in config.items():
            if key not in {"requirements", "design"}:
                merged[key] = value
    else:
        role_config = {
            key: value
            for key, value in config.items()
            if key in role_keys
        }
        for key, value in config.items():
            if key not in role_keys:
                merged[key] = value
        for role in ("requirements", "design"):
            merged[role] = {**_role_config(merged, role), **role_config}

    by_role = {document.role: document for document in documents}
    document_stats: list[dict[str, Any]] = []
    for role, document in by_role.items():
        role_config = _role_config(merged, role)
        _validate_source(role_config.get("source", "all"))
        document_stats.append(_reparse_document(document, role_config))

    analysis.config = merged
    analysis.stats = {
        **(analysis.stats or {}),
        "documents": document_stats,
        "total_blocks": sum(item["blocks"] for item in document_stats),
        "total_tables": sum(item["tables"] for item in document_stats),
        "reparsed": True,
    }
    analysis.status = "parsed"
    analysis.progress = 0
    analysis.stage = "reparsed"
    analysis.error = None
    analysis.finished_at = None
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def _start_parse(
    session: SessionDep,
    analysis_id: uuid.UUID,
    scope: str,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """置为解析中并交给后台任务，立即返回。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status == "running":
        raise HTTPException(status_code=409, detail="分析正在运行")

    stats = dict(analysis.stats or {})
    stats["parsing"] = True
    stats["cancel_requested"] = False
    stats["cancelled"] = False
    analysis.stats = stats
    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    analysis.finished_at = None
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    background_tasks.add_task(
        parse_structure_task,
        analysis.id,
        scope,
        session.get_bind(),
    )
    return analysis


@router.post("/{analysis_id}/parse", response_model=Analysis)
def parse_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台解析文档结构，生成需求单元与设计要素。"""
    return _start_parse(session, analysis_id, "all", background_tasks)


@router.post("/{analysis_id}/parse/requirements", response_model=Analysis)
def parse_requirements(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台只重新解析需求单元与原子，保留设计要素。"""
    return _start_parse(session, analysis_id, "requirements", background_tasks)


@router.post("/{analysis_id}/parse/design", response_model=Analysis)
def parse_design(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台只重新解析设计要素，保留需求单元与原子。"""
    return _start_parse(session, analysis_id, "design", background_tasks)


@router.post("/{analysis_id}/cancel", response_model=Analysis)
def cancel_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
) -> Analysis:
    """请求停止正在执行的解析。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status != "running":
        return analysis

    stats = dict(analysis.stats or {})
    stats["cancel_requested"] = True
    analysis.stats = stats
    analysis.status = "cancelled"
    analysis.stage = "cancelled"
    analysis.error = "用户已停止解析"
    analysis.finished_at = datetime.now(UTC)
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


@router.post("/{analysis_id}/cancel/run", response_model=Analysis)
def cancel_run_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
) -> Analysis:
    """请求停止正在执行的一致性分析。

    协作式停止：只写停止标记，由流水线在下一次检查点退出并恢复上一次的结果。
    结构解析运行中不适用（解析用 /cancel）。
    """
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    stats = dict(analysis.stats or {})
    if analysis.status != "running" or stats.get("parsing"):
        return analysis

    stats["cancel_requested"] = True
    analysis.stats = stats
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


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

    try:
        validate_run_ready(session, analysis_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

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
    previous = session.get(Analysis, analysis_id)
    if previous is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if previous.status == "running":
        raise HTTPException(status_code=409, detail="分析正在运行")

    documents = list(
        session.exec(
            select(AnalysisDocument).where(
                AnalysisDocument.analysis_id == analysis_id
            )
        ).all()
    )
    if len(documents) != 2:
        raise HTTPException(status_code=400, detail="分析缺少文档")

    analysis = Analysis(
        title=f"{previous.title}（复检）"[:255],
        status="running",
        progress=0,
        stage="queued",
        profile=previous.profile,
        config=dict(previous.config or {}),
        llm_enabled=previous.llm_enabled,
        model=previous.model,
        prompt_version=previous.prompt_version,
        embedding_model=previous.embedding_model,
        embedding_dim=previous.embedding_dim,
        previous_id=previous.id,
        stats=dict(previous.stats or {}),
    )
    session.add(analysis)
    session.flush()
    for document in documents:
        session.add(
            AnalysisDocument(
                analysis_id=analysis.id,
                role=document.role,
                filename=document.filename,
                stored_path=document.stored_path,
                sha256=document.sha256,
                size=document.size,
                version_hint=document.version_hint,
                warnings=list(document.warnings or []),
            )
        )
    session.commit()
    session.refresh(analysis)

    background_tasks.add_task(
        rerun_pipeline_task,
        analysis.id,
        session.get_bind(),
    )
    return analysis


@router.delete("/{analysis_id}")
def delete_analysis(session: SessionDep, analysis_id: uuid.UUID) -> dict[str, str]:
    """删除分析记录及其存储文件。"""
    ...


@router.get("/{analysis_id}/parse-decisions", response_model=list[ParseDecision])
def list_parse_decisions(
    session: SessionDep,
    analysis_id: uuid.UUID,
    role: str | None = None,
    skip: int = 0,
    limit: int = 200,
) -> list[ParseDecision]:
    """返回解析审计用的块级判定结果。"""
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = select(ParseDecision).where(
        ParseDecision.analysis_id == analysis_id
    )
    if role:
        statement = statement.where(ParseDecision.role == role)
    statement = (
        statement.order_by(ParseDecision.order_index)
        .offset(offset)
        .limit(size)
    )
    return list(session.exec(statement).all())


def _require_analysis(session: SessionDep, analysis_id: uuid.UUID) -> None:
    """确认分析存在。"""
    if session.get(Analysis, analysis_id) is None:
        raise HTTPException(status_code=404, detail="分析不存在")


def _page(skip: int, limit: int) -> tuple[int, int]:
    """限制分页参数。"""
    return max(0, skip), min(max(1, limit), 1000)


@router.get("/{analysis_id}/units", response_model=list[RequirementUnit])
def list_units(
    session: SessionDep,
    analysis_id: uuid.UUID,
    uncovered: bool = False,
    skip: int = 0,
    limit: int = 100,
) -> list[RequirementUnit]:
    """返回需求单元。"""
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = (
        select(RequirementUnit)
        .where(RequirementUnit.analysis_id == analysis_id)
        .order_by(RequirementUnit.order_index)
        .offset(offset)
        .limit(size)
    )
    if uncovered:
        statement = statement.where(
            RequirementUnit.id.not_in(select(AtomSource.unit_id))
        )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/atoms", response_model=list[AtomicRequirement])
def list_atoms(
    session: SessionDep,
    analysis_id: uuid.UUID,
    with_sources: bool = False,
    skip: int = 0,
    limit: int = 100,
) -> list[AtomicRequirement]:
    """返回合并后的原子需求。"""
    _ = with_sources
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = (
        select(AtomicRequirement)
        .where(AtomicRequirement.analysis_id == analysis_id)
        .order_by(AtomicRequirement.order_index)
        .offset(offset)
        .limit(size)
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/atom-sources", response_model=list[AtomSource])
def list_atom_sources(
    session: SessionDep,
    analysis_id: uuid.UUID,
) -> list[AtomSource]:
    """返回原子需求的来源单元关联。"""
    _require_analysis(session, analysis_id)
    statement = (
        select(AtomSource)
        .join(
            AtomicRequirement,
            AtomSource.atom_id == AtomicRequirement.id,
        )
        .where(AtomicRequirement.analysis_id == analysis_id)
        .order_by(AtomSource.seq)
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/elements", response_model=list[DesignElement])
def list_elements(
    session: SessionDep,
    analysis_id: uuid.UUID,
    kind: str | None = None,
    domain: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[DesignElement]:
    """返回设计要素。"""
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = select(DesignElement).where(
        DesignElement.analysis_id == analysis_id
    )
    if kind:
        statement = statement.where(DesignElement.kind == kind)
    if domain:
        statement = statement.where(DesignElement.domain == domain)
    statement = (
        statement.order_by(DesignElement.order_index)
        .offset(offset)
        .limit(size)
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/mappings", response_model=list[AtomMapping])
def list_mappings(
    session: SessionDep,
    analysis_id: uuid.UUID,
    relation: str | None = None,
    domain: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[AtomMapping]:
    """返回原子与要素的映射。"""
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = select(AtomMapping).join(
        DesignElement,
        AtomMapping.element_id == DesignElement.id,
    ).where(AtomMapping.analysis_id == analysis_id)
    if relation:
        statement = statement.where(AtomMapping.relation == relation)
    if domain:
        statement = statement.where(DesignElement.domain == domain)
    statement = (
        statement.order_by(AtomMapping.created_at)
        .offset(offset)
        .limit(size)
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/findings", response_model=list[Finding])
def list_findings(
    session: SessionDep,
    analysis_id: uuid.UUID,
    severity: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[Finding]:
    """返回问题清单，支持按严重度、维度和状态过滤。"""
    _require_analysis(session, analysis_id)
    offset, size = _page(skip, limit)
    statement = select(Finding).where(Finding.analysis_id == analysis_id)
    if severity:
        statement = statement.where(Finding.severity == severity)
    if dimension:
        statement = statement.where(Finding.dimension == dimension)
    if status:
        statement = statement.where(Finding.status == status)
    statement = (
        statement.order_by(Finding.updated_at.desc())
        .offset(offset)
        .limit(size)
    )
    return list(session.exec(statement).all())


@router.get("/{analysis_id}/export")
def export_analysis(
    session: SessionDep, analysis_id: uuid.UUID, format: str = "md"
) -> Response:
    """导出 Markdown 或 CSV 报告。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")

    value = (format or "md").strip().lower()
    if value not in {"md", "csv"}:
        raise HTTPException(status_code=400, detail="format 必须是 md 或 csv")

    if value == "csv":
        content = render_csv(session, analysis_id)
        filename = f"{safe_filename(analysis.title)}.csv"
        media_type = "text/csv; charset=utf-8"
    else:
        content = render_markdown(session, analysis_id).encode("utf-8")
        filename = f"{safe_filename(analysis.title)}.md"
        media_type = "text/markdown; charset=utf-8"

    from urllib.parse import quote

    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(filename)}"
            )
        },
    )
