"""项目接口：项目管理、项目文档库、从项目文档发起解析。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from pydantic import BaseModel
from sqlmodel import Session, select

from app.api.deps import SessionDep
from app.core.config import settings
from app.models import Analysis, Project, ProjectDocument
from app.services.analysis_creation import create_analysis_with_documents
from app.services.documents import (
    DocumentError,
    document_stats,
    file_hash,
    save_upload,
    version_hint,
)
from app.services.pipeline import parse_structure_task

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    """创建项目。"""

    name: str
    description: str | None = None


class ProjectUpdate(BaseModel):
    """修改项目。"""

    name: str | None = None
    description: str | None = None


class ProjectSummary(BaseModel):
    """项目列表项：附带统计。"""

    id: uuid.UUID
    name: str
    description: str | None = None
    created_at: datetime
    updated_at: datetime
    document_count: int = 0
    analysis_count: int = 0
    last_status: str | None = None


def remove_file(stored_path: str) -> None:
    """删除磁盘文件；文件不存在不算错误。"""
    Path(stored_path).unlink(missing_ok=True)


def project_or_404(session: Session, project_id: uuid.UUID) -> Project:
    """取项目，不存在则 404。"""
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


def unique_name(session: Session, name: str) -> str:
    """校验并返回项目名；重名 409、空名 400。"""
    trimmed = name.strip()
    if not trimmed:
        raise HTTPException(status_code=400, detail="项目名不能为空")
    existing = session.exec(
        select(Project).where(Project.name == trimmed)
    ).first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="项目名已存在")
    return trimmed


@router.post("", response_model=Project)
def create_project(session: SessionDep, body: ProjectCreate) -> Project:
    """创建项目。"""
    project = Project(
        name=unique_name(session, body.name),
        description=(body.description or "").strip() or None,
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


@router.get("", response_model=list[ProjectSummary])
def list_projects(session: SessionDep) -> list[ProjectSummary]:
    """列出项目及其统计。"""
    projects = session.exec(
        select(Project).order_by(Project.created_at.desc())
    ).all()
    summaries: list[ProjectSummary] = []
    for project in projects:
        documents = session.exec(
            select(ProjectDocument).where(
                ProjectDocument.project_id == project.id
            )
        ).all()
        analyses = session.exec(
            select(Analysis).where(Analysis.project_id == project.id)
        ).all()
        latest = max(analyses, key=lambda item: item.created_at, default=None)
        summaries.append(
            ProjectSummary(
                id=project.id,
                name=project.name,
                description=project.description,
                created_at=project.created_at,
                updated_at=project.updated_at,
                document_count=len(documents),
                analysis_count=len(analyses),
                last_status=latest.status if latest else None,
            )
        )
    return summaries


@router.get("/{project_id}", response_model=Project)
def get_project(session: SessionDep, project_id: uuid.UUID) -> Project:
    """项目详情。"""
    return project_or_404(session, project_id)


@router.patch("/{project_id}", response_model=Project)
def update_project(
    session: SessionDep, project_id: uuid.UUID, body: ProjectUpdate
) -> Project:
    """改名或改说明。"""
    project = project_or_404(session, project_id)
    if body.name is not None:
        name = unique_name(session, body.name)
        if name != project.name:
            project.name = name
    if body.description is not None:
        project.description = body.description.strip() or None
    project.updated_at = datetime.now(UTC)
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


@router.delete("/{project_id}")
def delete_project(session: SessionDep, project_id: uuid.UUID) -> dict[str, str]:
    """删除项目；历史分析保留，归属置空。"""
    project = project_or_404(session, project_id)
    for document in session.exec(
        select(ProjectDocument).where(ProjectDocument.project_id == project.id)
    ).all():
        remove_file(document.stored_path)
        session.delete(document)
    # 先删文档再删项目：否则级联会先把文档行带走，ORM 删除会报“行数不匹配”
    session.flush()
    session.delete(project)
    session.commit()
    return {"detail": "项目已删除"}

@router.get("/{project_id}/documents", response_model=list[ProjectDocument])
def list_project_documents(
    session: SessionDep, project_id: uuid.UUID
) -> list[ProjectDocument]:
    """项目文档列表。"""
    project_or_404(session, project_id)
    return session.exec(
        select(ProjectDocument)
        .where(ProjectDocument.project_id == project_id)
        .order_by(ProjectDocument.created_at)
    ).all()


@router.post("/{project_id}/documents", response_model=ProjectDocument)
async def upload_project_document(
    session: SessionDep,
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    role: str = Form(...),
) -> ProjectDocument:
    """上传项目文档：上传一次，供该项目下多次解析复用。"""
    project = project_or_404(session, project_id)
    if role not in {"requirements", "design"}:
        raise HTTPException(
            status_code=400, detail="文档角色只能是 requirements 或 design"
        )

    content = await file.read()
    filename = file.filename or f"{role}.docx"
    target_dir = settings.DATA_DIR / "uploads" / "projects" / str(project.id)
    target_name = f"{role}-{uuid.uuid4().hex[:8]}.docx"
    try:
        target = save_upload(target_dir, role, filename, content, target_name)
        stats = document_stats(role, filename, target)
    except DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    document = ProjectDocument(
        project_id=project.id,
        role=role,
        filename=filename,
        stored_path=str(target),
        sha256=file_hash(content),
        size=len(content),
        version_hint=version_hint(filename),
        warnings=stats["warnings"],
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


@router.delete("/{project_id}/documents/{document_id}")
def delete_project_document(
    session: SessionDep, project_id: uuid.UUID, document_id: uuid.UUID
) -> dict[str, str]:
    """删除项目文档，同时删掉磁盘文件。"""
    project_or_404(session, project_id)
    document = session.get(ProjectDocument, document_id)
    if document is None or document.project_id != project_id:
        raise HTTPException(status_code=404, detail="文档不存在")
    remove_file(document.stored_path)
    session.delete(document)
    session.commit()
    return {"detail": "文档已删除"}

class ProjectParseRequest(BaseModel):
    """从项目文档发起解析。"""

    requirements_document_id: uuid.UUID
    design_document_id: uuid.UUID
    title: str = ""


def document_or_404(
    session: Session, project: Project, document_id: uuid.UUID
) -> ProjectDocument:
    """取项目文档，不属于该项目则 404。"""
    document = session.get(ProjectDocument, document_id)
    if document is None or document.project_id != project.id:
        raise HTTPException(status_code=404, detail="文档不存在")
    return document


@router.get("/{project_id}/analyses", response_model=list[Analysis])
def list_project_analyses(
    session: SessionDep, project_id: uuid.UUID
) -> list[Analysis]:
    """项目下的解析历史。"""
    project_or_404(session, project_id)
    return session.exec(
        select(Analysis)
        .where(Analysis.project_id == project_id)
        .order_by(Analysis.created_at.desc())
    ).all()


@router.post("/{project_id}/parse", response_model=Analysis)
def parse_project(
    session: SessionDep,
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    body: ProjectParseRequest,
) -> Analysis:
    """从项目文档发起解析：复制文档进分析目录，后台跑解析流水线。"""
    project = project_or_404(session, project_id)
    requirements = document_or_404(session, project, body.requirements_document_id)
    design = document_or_404(session, project, body.design_document_id)
    if requirements.role != "requirements":
        raise HTTPException(status_code=400, detail="请选择需求文档")
    if design.role != "design":
        raise HTTPException(status_code=400, detail="请选择设计文档")

    try:
        analysis = create_analysis_with_documents(
            session,
            body.title.strip() or Path(requirements.filename).stem,
            [
                (
                    "requirements",
                    requirements.filename,
                    Path(requirements.stored_path).read_bytes(),
                ),
                (
                    "design",
                    design.filename,
                    Path(design.stored_path).read_bytes(),
                ),
            ],
            project_id=project.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stats = dict(analysis.stats or {})
    stats["parsing"] = True
    stats["cancelled"] = False
    stats["cancel_requested"] = False
    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    analysis.finished_at = None
    analysis.stats = stats
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    background_tasks.add_task(
        parse_structure_task, analysis.id, "all", session.get_bind()
    )
    return analysis
