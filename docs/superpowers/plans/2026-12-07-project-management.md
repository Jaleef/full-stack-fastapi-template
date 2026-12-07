# 项目管理页 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增项目管理层：项目管理页（选/建项目）+ 项目详情页（管文档、选文档发起解析、看解析历史），分析结果继续走现有四个页签。

**Architecture:** 新增 `project` / `project_document` 两张表，`analysis` 加 `project_id` 外键。项目文档是素材库（上传一次、多次解析复用）；发起解析时把选中的两份复制进分析目录，生成分析自己的 `document` 行，历史分析自包含。后端新增 `app/api/routes/projects.py`，前端新增 `/projects` 与 `/projects/$projectId` 两个页面与 `useProjects` hooks。

**Tech Stack:** FastAPI + SQLModel + Alembic + PostgreSQL(pgvector)；React + TypeScript + TanStack Router/Query + shadcn/ui；后端 pytest，前端只有 tsc 与 biome。

## Global Constraints

- 仓库中文注释与用户可见文案；后端命令在 `backend/` 下用 `uv run`，前端在 `frontend/` 下用 `pnpm`。
- 测试只连 `TEST_DATABASE_URL` 指向的独立库；不静默降级，失败要抛出明确错误。
- 提交由用户自己执行，Agent 不执行 `git commit`。
- 后端注释与 docstring 用中文；字符串字面量用双引号（ruff format 风格）。
- 任何含 `$` 的文件路径（`frontend/src/routes/_layout/projects.$projectId.tsx`）不能用 read/write/edit/grep 工具直接操作，必须用 Python 脚本写文件、写完 `rm <script>` 删除脚本。
- 迁移文件新增 `backend/app/alembic/versions/0002_projects.py`，`down_revision = "0001_initial"`。
- 时间列一律 `sa.DateTime(timezone=True)`，与 `0001_initial` 一致。

---

## File Structure

| 文件 | 责任 |
| --- | --- |
| `backend/app/models.py` | 新增 `Project`、`ProjectDocument` 模型；`Analysis` 加 `project_id` |
| `backend/app/alembic/versions/0002_projects.py` | 建两表、加列、回填默认项目 |
| `backend/app/services/documents.py` | 文档落盘、结构解析、版本提示、内容哈希（分析与项目文档共用） |
| `backend/app/services/analysis_creation.py` | 建分析 + 写文档行（可带 project_id） |
| `backend/app/api/routes/projects.py` | 项目 CRUD、文档库、发起解析 |
| `backend/app/api/routes/analyses.py` | 改用上面两个 service，行为不变 |
| `backend/app/api/main.py` | 注册 projects 路由 |
| `backend/tests/conftest.py` | `APP_TABLES` 增加 `project`、`project_document` |
| `backend/tests/api/test_projects.py` | 项目、文档、解析的接口测试 |
| `frontend/openapi.json` + `frontend/src/client/**` | 重新生成，拿到 `Project` / `ProjectDocument` / `ProjectSummary` 类型 |
| `frontend/src/hooks/useProjects.ts` | 项目相关查询与变更 hooks |
| `frontend/src/components/Projects/**` | 项目列表、项目详情、文档面板、解析弹窗、设置弹窗 |
| `frontend/src/routes/_layout/projects.tsx` | 项目管理页路由 |
| `frontend/src/routes/_layout/projects.$projectId.tsx` | 项目详情页路由（用脚本写） |
| `frontend/src/components/Sidebar/AppSidebar.tsx` | 侧边栏加“项目管理” |

---

### Task 1: 数据模型与迁移

**Files:**
- Modify: `backend/app/models.py`（新增两个模型 + Analysis 加列）
- Create: `backend/app/alembic/versions/0002_projects.py`
- Modify: `backend/tests/conftest.py`（`APP_TABLES`）
- Test: `backend/tests/api/test_projects.py`

**Interfaces:**
- Consumes: 无
- Produces: `app.models.Project`（字段 `id`/`name`/`description`/`created_at`/`updated_at`）、`app.models.ProjectDocument`（字段 `id`/`project_id`/`role`/`filename`/`stored_path`/`sha256`/`size`/`version_hint`/`warnings`/`created_at`）、`Analysis.project_id: uuid.UUID | None`。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/api/test_projects.py`：

```python
"""项目接口测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import Project, ProjectDocument


def test_project_tables_exist(session: Session) -> None:
    """迁移已建表：能直接写入项目与项目文档。"""
    project = Project(name="项目A", description="说明")
    session.add(project)
    session.commit()
    session.refresh(project)

    document = ProjectDocument(
        project_id=project.id,
        role="requirements",
        filename="需求.docx",
        stored_path="/tmp/需求.docx",
        sha256="abc",
        size=10,
    )
    session.add(document)
    session.commit()

    assert session.exec(select(Project)).all() == [project]
    assert session.exec(select(ProjectDocument)).all() == [document]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: FAIL —— `ImportError: cannot import name 'Project' from 'app.models'`

- [ ] **Step 3: 写模型**

在 `backend/app/models.py` 的 `class Analysis` **之前**插入：

```python
class Project(SQLModel, table=True):
    """项目：文档素材与多次解析的容器。

    文档存项目里（project_document），发起解析时复制一份进分析目录；
    每次解析生成一条 analysis，通过 project_id 归属到项目。
    """

    __tablename__ = "project"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=255, unique=True)
    description: str | None = Field(default=None, max_length=2000)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ProjectDocument(SQLModel, table=True):
    """项目素材：上传一次，供该项目下多次解析复用。"""

    __tablename__ = "project_document"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    project_id: uuid.UUID = Field(
        foreign_key="project.id", ondelete="CASCADE", index=True
    )
    role: str = Field(max_length=16)  # requirements 或 design
    filename: str = Field(max_length=512)
    stored_path: str = Field(max_length=1024)
    sha256: str = Field(max_length=64)
    size: int = Field(default=0)
    version_hint: str | None = Field(default=None, max_length=64)
    warnings: list[str] = Field(default_factory=list, sa_type=JSON)
    created_at: datetime = Field(default_factory=utcnow)
```

在 `class Analysis` 的 `previous_id` 字段之后插入：

```python
    # 归属项目；项目被删除时置空，历史分析不丢
    project_id: uuid.UUID | None = Field(
        default=None, foreign_key="project.id", ondelete="SET NULL", index=True
    )
```

并把文件顶部的关系说明补一行（`analysis 1 ──< document` 之前）：

```python
    project 1 ──< project_document      项目素材（上传一次、多次解析复用）
    project 1 ──< analysis              归属项目的分析
```

- [ ] **Step 4: 写迁移**

新建 `backend/app/alembic/versions/0002_projects.py`：

```python
"""项目表与归属：新增 project / project_document，analysis 挂到项目上。

Revision ID: 0002_projects
Revises: 0001_initial
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_projects"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

# 既有分析统一归入这个项目；固定 UUID 便于测试与回滚定位。
DEFAULT_PROJECT_ID = "00000000-0000-4000-8000-000000000001"


def upgrade() -> None:
    """建两张表、给 analysis 加列，并把既有分析归入默认项目。"""
    op.create_table(
        "project",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "project_document",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("stored_path", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("version_hint", sa.String(length=64), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_document_project_id", "project_document", ["project_id"]
    )

    op.add_column("analysis", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_analysis_project_id",
        "analysis",
        "project",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_analysis_project_id", "analysis", ["project_id"])

    op.execute(
        sa.text(
            "INSERT INTO project (id, name, description, created_at, updated_at) "
            f"VALUES ('{DEFAULT_PROJECT_ID}', '默认项目', 
            f"'历史分析归入此项目', now(), now())"
        )
    )
    op.execute(
        sa.text(
            "UPDATE analysis SET project_id = :pid WHERE project_id IS NULL"
        ).bindparams(pid=DEFAULT_PROJECT_ID)
    )


def downgrade() -> None:
    """先摘掉 analysis 的项目归属，再删两张表。"""
    op.drop_index("ix_analysis_project_id", table_name="analysis")
    op.drop_constraint(
        "fk_analysis_project_id", "analysis", type_="foreignkey"
    )
    op.drop_column("analysis", "project_id")
    op.drop_index("ix_project_document_project_id", table_name="project_document")
    op.drop_table("project_document")
    op.drop_table("project")
```

- [ ] **Step 5: 补测试库清表清单**

在 `backend/tests/conftest.py` 的 `APP_TABLES` 里，"analysis" 之前加两行：

```python
APP_TABLES = (
    "project",
    "project_document",
    "analysis",
```

- [ ] **Step 6: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: PASS（1 passed）

- [ ] **Step 7: 静态检查**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

---

### Task 2: 项目 CRUD 接口

**Files:**
- Create: `backend/app/api/routes/projects.py`
- Modify: `backend/app/api/main.py`（注册路由）
- Test: `backend/tests/api/test_projects.py`

**Interfaces:**
- Consumes: Task 1 的 `app.models.Project`。
- Produces: `app.api.routes.projects.router`（prefix `/projects`，tag `projects`）、请求体模型 `ProjectCreate` / `ProjectUpdate`、响应模型 `ProjectSummary`、辅助函数 `_project_or_404(session, project_id) -> Project`、`_unique_name(session, name) -> str`。

- [ ] **Step 1: 写失败测试**

追加到 `backend/tests/api/test_projects.py`：

```python
def test_create_and_list_projects(client: TestClient) -> None:
    """创建项目后能在列表里看到，统计初始为 0。"""
    response = client.post(
        "/api/v1/projects", json={"name": "某某项目", "description": "说明"}
    )
    assert response.status_code == 200
    created = response.json()
    assert created["name"] == "某某项目"

    listing = client.get("/api/v1/projects").json()
    summary = next(item for item in listing if item["id"] == created["id"])
    assert summary["document_count"] == 0
    assert summary["analysis_count"] == 0
    assert summary["last_status"] is None


def test_create_project_rejects_duplicate_name(client: TestClient) -> None:
    """项目名重复返回 409。"""
    assert client.post("/api/v1/projects", json={"name": "同名项目"}).status_code == 200
    assert client.post("/api/v1/projects", json={"name": "同名项目"}).status_code == 409


def test_create_project_rejects_blank_name(client: TestClient) -> None:
    """空项目名返回 400。"""
    assert client.post("/api/v1/projects", json={"name": "   "}).status_code == 400


def test_update_and_delete_project(client: TestClient) -> None:
    """改名、改说明、删除项目。"""
    project_id = client.post("/api/v1/projects", json={"name": "待改名"}).json()["id"]

    updated = client.patch(
        f"/api/v1/projects/{project_id}", json={"name": "新名字", "description": "备注"}
    ).json()
    assert updated["name"] == "新名字"
    assert updated["description"] == "备注"

    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}").status_code == 404


def test_get_unknown_project_returns_404(client: TestClient) -> None:
    """取不存在的项目返回 404。"""
    response = client.get(
        "/api/v1/projects/00000000-0000-4000-8000-0000000000ff"
    )
    assert response.status_code == 404
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: FAIL —— 404（路由不存在）

- [ ] **Step 3: 写路由模块**

新建 `backend/app/api/routes/projects.py`：

```python
"""项目接口：项目管理、项目文档库、从项目文档发起解析。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from app.api.deps import SessionDep
from app.models import Analysis, Project, ProjectDocument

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
    session.delete(project)
    session.commit()
    return {"detail": "项目已删除"}
```

- [ ] **Step 4: 注册路由**

在 `backend/app/api/main.py` 里，把导入改成：

```python
from app.api.routes import analyses, elements, findings, mappings, projects, units, utils
```

并在 `api_router.include_router(analyses.router)` 之后加一行：

```python
api_router.include_router(projects.router)
```

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: PASS（5 passed）

- [ ] **Step 6: 静态检查**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

---
### Task 3: 文档服务抽取与项目文档库

**Files:**
- Create: `backend/app/services/documents.py`
- Modify: `backend/app/api/routes/analyses.py`（`_version_hint` / `_parse_document` 改用 service）
- Modify: `backend/app/api/routes/projects.py`（加文档库接口）
- Test: `backend/tests/api/test_projects.py`

**Interfaces:**
- Consumes: Task 1 的模型；Task 2 的 `project_or_404`。
- Produces: `app.services.documents` 提供 `DocumentError`、`version_hint(filename) -> str | None`、`default_page_range(role) -> tuple[int, int | None]`、`save_upload(target_dir, role, filename, content, target_name=None) -> Path`、`document_stats(role, filename, path) -> dict[str, Any]`、`file_hash(content) -> str`；`app.api.routes.projects` 增加 `list_project_documents`、`upload_project_document`、`delete_project_document`。

- [ ] **Step 1: 写失败测试**

追加到 `backend/tests/api/test_projects.py`：

```python
def sample_bytes(name: str) -> bytes:
    """取内置样例文档内容。"""
    return (settings.SAMPLE_DIR / name).read_bytes()


def upload_document(
    client: TestClient, project_id: str, role: str, filename: str
) -> dict:
    """上传一份项目文档，返回接口返回体。"""
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (filename, sample_bytes(filename), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"role": role},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_and_delete_project_document(
    client: TestClient, tmp_path
) -> None:
    """上传、列出、删除项目文档。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post("/api/v1/projects", json={"name": "文档项目"}).json()["id"]

    document = upload_document(client, project_id, "requirements", "requirements.docx")
    assert document["role"] == "requirements"
    assert Path(document["stored_path"]).exists()

    listing = client.get(f"/api/v1/projects/{project_id}/documents").json()
    assert [item["id"] for item in listing] == [document["id"]]

    assert client.delete(
        f"/api/v1/projects/{project_id}/documents/{document['id']}"
    ).status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}/documents").json() == []


def test_upload_project_document_rejects_non_docx(
    client: TestClient, tmp_path
) -> None:
    """非 .docx 上传返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post("/api/v1/projects", json={"name": "文档项目"}).json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"role": "requirements"},
    )
    assert response.status_code == 400


def test_upload_project_document_rejects_unknown_role(
    client: TestClient, tmp_path
) -> None:
    """角色非法返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post("/api/v1/projects", json={"name": "文档项目"}).json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": ("requirements.docx", sample_bytes("requirements.docx"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"role": "unknown"},
    )
    assert response.status_code == 400
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: FAIL —— 404（文档库接口还没实现）

- [ ] **Step 3: 写文档服务**

新建 `backend/app/services/documents.py`：

```python
"""文档落盘与结构解析：分析文档与项目文档共用同一套逻辑。"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.docx_reader import iter_blocks


class DocumentError(ValueError):
    """文档不可用：格式不对、解析失败等。"""


def version_hint(filename: str) -> str | None:
    """从文件名里提取版本号。"""
    match = re.search(r"(?:v|版本|ver)[-_ ]?([0-9][0-9A-Za-z.\-_]*)", filename, re.I)
    return match.group(1) if match else None


def default_page_range(role: str) -> tuple[int, int | None]:
    """该角色的默认页范围。"""
    if role == "requirements":
        return (
            settings.REQUIREMENT_PAGE_START,
            settings.REQUIREMENT_PAGE_END or None,
        )
    return (settings.DESIGN_PAGE_START, settings.DESIGN_PAGE_END or None)


def save_upload(
    target_dir: Path,
    role: str,
    filename: str,
    content: bytes,
    target_name: str | None = None,
) -> Path:
    """把上传内容写到目标目录，返回落盘路径。"""
    if not filename.lower().endswith(".docx"):
        raise DocumentError(f"{role} 必须是 .docx")
    if not content:
        raise DocumentError(f"{role} 文件为空")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / (target_name or f"{role}.docx")
    target.write_bytes(content)
    return target


def document_stats(role: str, filename: str, path: Path) -> dict[str, Any]:
    """解析文档并返回统计信息。"""
    page_start, page_end = default_page_range(role)
    try:
        blocks = list(
            iter_blocks(path, page_start=page_start, page_end=page_end)
        )
    except Exception as exc:  # noqa: BLE001
        raise DocumentError(f"{role} 文档解析失败：{exc}") from exc

    kinds = Counter(block.kind.value for block in blocks)
    pages = max((block.page for block in blocks), default=0)
    warnings: list[str] = []
    if not blocks:
        warnings.append("页范围内没有解析到结构块")
    return {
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


def file_hash(content: bytes) -> str:
    """内容哈希，用于去重与校验。"""
    return hashlib.sha256(content).hexdigest()
```

- [ ] **Step 4: 让 analyses.py 改用 service**

在 `backend/app/api/routes/analyses.py` 中：

1. 删除本地 `_version_hint`；若 `re` 与 `hashlib` 在该文件里不再被使用，就一并删掉这两个 import。
2. 删除本地 `_parse_document`，改成：

```python
def _parse_document(
    role: str,
    filename: str,
    content: bytes,
    analysis_id: uuid.UUID,
) -> tuple[AnalysisDocument, dict[str, Any]]:
    """保存文档并做结构解析。"""
    target_dir = settings.DATA_DIR / "uploads" / str(analysis_id)
    try:
        target = save_upload(target_dir, role, filename, content)
        stats = document_stats(role, filename, target)
    except DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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
```

3. 在文件顶部补 import：

```python
from app.services.documents import (
    DocumentError,
    document_stats,
    file_hash,
    save_upload,
    version_hint,
)
```

- [ ] **Step 5: 写项目文档库接口**

在 `backend/app/api/routes/projects.py` 追加（同时补 `from fastapi import File, Form, UploadFile` 与 `from app.core.config import settings`、`from app.services.documents import DocumentError, document_stats, file_hash, save_upload, version_hint`）：

```python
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
```

- [ ] **Step 6: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_projects.py tests/api/test_analyses.py -q`
Expected: PASS

- [ ] **Step 7: 静态检查**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

---

### Task 4: 从项目文档发起解析

**Files:**
- Create: `backend/app/services/analysis_creation.py`
- Modify: `backend/app/api/routes/analyses.py`（`_create_analysis` 移到 service）
- Modify: `backend/app/api/routes/projects.py`（加 parse 与 analyses 接口）
- Test: `backend/tests/api/test_projects.py`

**Interfaces:**
- Consumes: Task 1 的 `Analysis.project_id`；Task 3 的文档服务。
- Produces: `app.services.analysis_creation.create_analysis_with_documents(session, title, files, project_id=None) -> Analysis`（`files` 为 `[(role, filename, content)]`）；`app.api.routes.projects` 增加 `parse_project` 与 `list_project_analyses`。

- [ ] **Step 1: 写失败测试**

追加到 `backend/tests/api/test_projects.py`：

```python
def test_parse_project_creates_analysis(
    client: TestClient, tmp_path, wait_until_settled
) -> None:
    """用项目文档发起解析：分析归属项目，文档复制进分析目录。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post("/api/v1/projects", json={"name": "解析项目"}).json()["id"]
    requirements = upload_document(client, project_id, "requirements", "requirements.docx")
    design = upload_document(client, project_id, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{project_id}/parse",
        json={
            "requirements_document_id": requirements["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 200, response.text
    analysis = response.json()
    assert analysis["status"] == "running"
    assert analysis["stats"]["parsing"] is True
    assert analysis["project_id"] == project_id

    settled = wait_until_settled(analysis["id"])
    assert settled["status"] == "parsed"

    documents = client.get(f"/api/v1/analyses/{analysis['id']}/documents").json()
    assert len(documents) == 2
    for document in documents:
        assert Path(document["stored_path"]).exists()
        assert str(tmp_path) in document["stored_path"]

    analyses = client.get(f"/api/v1/projects/{project_id}/analyses").json()
    assert [item["id"] for item in analyses] == [analysis["id"]]


def test_parse_project_rejects_wrong_role(
    client: TestClient, tmp_path
) -> None:
    """把设计文档当需求文档传，返回 400。"""
    settings.DATA_DIR = tmp_path
    project_id = client.post("/api/v1/projects", json={"name": "解析项目"}).json()["id"]
    design = upload_document(client, project_id, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{project_id}/parse",
        json={
            "requirements_document_id": design["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 400


def test_parse_project_rejects_foreign_document(
    client: TestClient, tmp_path
) -> None:
    """文档不属于该项目，返回 404。"""
    settings.DATA_DIR = tmp_path
    first = client.post("/api/v1/projects", json={"name": "甲"}).json()["id"]
    second = client.post("/api/v1/projects", json={"name": "乙"}).json()["id"]
    requirements = upload_document(client, first, "requirements", "requirements.docx")
    design = upload_document(client, second, "design", "design.docx")

    response = client.post(
        f"/api/v1/projects/{first}/parse",
        json={
            "requirements_document_id": requirements["id"],
            "design_document_id": design["id"],
        },
    )
    assert response.status_code == 404
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: FAIL —— 404（接口还没实现）

- [ ] **Step 3: 抽 service**

新建 `backend/app/services/analysis_creation.py`：

```python
"""创建分析：保存两份文档并写入解析统计。"""

from __future__ import annotations

import uuid
from pathlib import Path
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
    """保存文档并做结构解析。"""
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

    document_stats_list: list[dict[str, Any]] = []
    for role, filename, content in files:
        document, stats = parse_document(role, filename, content, analysis.id)
        session.add(document)
        document_stats_list.append(stats)

    analysis.stats = {
        "documents": document_stats_list,
        "total_blocks": sum(item["blocks"] for item in document_stats_list),
        "total_tables": sum(item["tables"] for item in document_stats_list),
    }
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis
```

在 `backend/app/api/routes/analyses.py` 中：

1. 删除本地 `_parse_document` 与 `_create_analysis`。
2. 新增 route 层薄封装，把 service 抛的 `ValueError` 转成 400：

```python
def _create_analysis(
    session: SessionDep,
    title: str,
    files: list[tuple[str, str, bytes]],
) -> Analysis:
    """创建分析并保存两份文档。"""
    try:
        return create_analysis_with_documents(session, title, files)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
```

3. import 改成：

```python
from app.services.analysis_creation import create_analysis_with_documents
```

`create_analysis` 与 `create_sample_analysis` 两处调用继续用 `_create_analysis(...)`，调用点不用改。

- [ ] **Step 4: 写发起解析接口**

在 `backend/app/api/routes/projects.py` 追加（补 import `BackgroundTasks`、
`from app.services.analysis_creation import create_analysis_with_documents`、
`from app.services.pipeline import parse_structure_task`）：

```python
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
```

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_projects.py -q`
Expected: PASS

- [ ] **Step 6: 静态检查**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

---
### Task 5: 前端类型与 hooks

**Files:**
- Modify: `frontend/openapi.json`（重新导出）
- Modify: `frontend/src/client/**`（`pnpm generate-client` 重新生成）
- Create: `frontend/src/hooks/useProjects.ts`

**Interfaces:**
- Consumes: Task 2-4 的接口。
- Produces: `frontend/src/client/types.gen.ts` 里的 `Project`、`ProjectDocument`、`ProjectSummary`；`frontend/src/hooks/useProjects.ts` 导出 `useProjects`、`useProject`、`useProjectDocuments`、`useProjectAnalyses`、`useCreateProject`、`useUpdateProject`、`useDeleteProject`、`useUploadProjectDocument`、`useDeleteProjectDocument`、`useParseProject`。

- [ ] **Step 1: 导出 OpenAPI**

在 `backend/` 下执行（直接把文件写到 `frontend/openapi.json`，避免 PowerShell 的 BOM 问题）：

```powershell
cd backend
uv run python -c "import json; from pathlib import Path; from app.main import app; Path('../frontend/openapi.json').write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding='utf-8')"
```

- [ ] **Step 2: 重新生成客户端**

```powershell
cd frontend
pnpm generate-client
```

验证：`frontend/src/client/types.gen.ts` 里应出现 `Project`、`ProjectDocument`、`ProjectSummary` 三个类型。

- [ ] **Step 3: 写 hooks**

新建 `frontend/src/hooks/useProjects.ts`：

```ts
// 项目相关查询与变更 hooks。

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { client } from "@/client/client.gen"
import type {
  Analysis,
  Project,
  ProjectDocument,
  ProjectSummary,
} from "@/client/types.gen"

const PROJECTS_KEY = ["projects"] as const

/** 项目列表：含文档数、分析数与最近状态。 */
export function useProjects() {
  return useQuery({
    queryKey: PROJECTS_KEY,
    queryFn: async () => {
      const response = await client.get<ProjectSummary[]>({
        url: "/api/v1/projects",
      })
      return response.data ?? []
    },
  })
}

/** 项目详情。 */
export function useProject(projectId: string) {
  return useQuery({
    queryKey: ["project", projectId],
    queryFn: async () => {
      const response = await client.get<Project>({
        url: `/api/v1/projects/${projectId}`,
      })
      return response.data as Project
    },
    enabled: Boolean(projectId),
  })
}

/** 项目文档库。 */
export function useProjectDocuments(projectId: string) {
  return useQuery({
    queryKey: ["project-documents", projectId],
    queryFn: async () => {
      const response = await client.get<ProjectDocument[]>({
        url: `/api/v1/projects/${projectId}/documents`,
      })
      return response.data ?? []
    },
    enabled: Boolean(projectId),
  })
}

/** 项目下的解析历史。 */
export function useProjectAnalyses(projectId: string) {
  return useQuery({
    queryKey: ["project-analyses", projectId],
    queryFn: async () => {
      const response = await client.get<Analysis[]>({
        url: `/api/v1/projects/${projectId}/analyses`,
      })
      return response.data ?? []
    },
    enabled: Boolean(projectId),
  })
}

/** 项目相关的缓存刷新。 */
function invalidateProjects(
  queryClient: ReturnType<typeof useQueryClient>,
  projectId?: string,
) {
  queryClient.invalidateQueries({ queryKey: PROJECTS_KEY })
  if (!projectId) return
  queryClient.invalidateQueries({ queryKey: ["project", projectId] })
  queryClient.invalidateQueries({ queryKey: ["project-documents", projectId] })
  queryClient.invalidateQueries({ queryKey: ["project-analyses", projectId] })
}

/** 创建项目。 */
export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { name: string; description?: string }) => {
      const response = await client.post<Project>({
        url: "/api/v1/projects",
        body: { name: body.name, description: body.description ?? null },
      })
      return response.data as Project
    },
    onSuccess: () => invalidateProjects(queryClient),
  })
}

/** 修改项目。 */
export function useUpdateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      name?: string
      description?: string
    }) => {
      const response = await client.patch<Project>({
        url: `/api/v1/projects/${params.projectId}`,
        body: {
          name: params.name ?? null,
          description: params.description ?? null,
        },
      })
      return response.data as Project
    },
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 删除项目。 */
export function useDeleteProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (projectId: string) => {
      await client.delete({ url: `/api/v1/projects/${projectId}` })
    },
    onSuccess: () => invalidateProjects(queryClient),
  })
}

/** 上传项目文档。 */
export function useUploadProjectDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      file: File
      role: "requirements" | "design"
    }) => {
      const body = new FormData()
      body.append("file", params.file)
      body.append("role", params.role)
      const response = await client.post<ProjectDocument>({
        url: `/api/v1/projects/${params.projectId}/documents`,
        body,
        headers: { "Content-Type": "multipart/form-data" },
      })
      return response.data as ProjectDocument
    },
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 删除项目文档。 */
export function useDeleteProjectDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { projectId: string; documentId: string }) => {
      await client.delete({
        url: `/api/v1/projects/${params.projectId}/documents/${params.documentId}`,
      })
    },
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 从项目文档发起解析。 */
export function useParseProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      requirementsDocumentId: string
      designDocumentId: string
      title?: string
    }) => {
      const response = await client.post<Analysis>({
        url: `/api/v1/projects/${params.projectId}/parse`,
        body: {
          requirements_document_id: params.requirementsDocumentId,
          design_document_id: params.designDocumentId,
          title: params.title ?? "",
        },
      })
      return response.data as Analysis
    },
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}
```

- [ ] **Step 4: 类型检查**

Run: `cd frontend; pnpm exec tsc -p tsconfig.build.json --noEmit`
Expected: 无输出（类型通过）

---
### Task 6: 项目管理页

**Files:**
- Create: `frontend/src/routes/_layout/projects.tsx`
- Create: `frontend/src/components/Projects/ProjectList.tsx`

**Interfaces:**
- Consumes: Task 5 的 `useProjects`、`useCreateProject`。
- Produces: 路由 `/projects`；组件 `ProjectList({ onOpen: (projectId: string) => void })`。

- [ ] **Step 1: 写路由**

新建 `frontend/src/routes/_layout/projects.tsx`：

```tsx
import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { ProjectList } from "@/components/Projects/ProjectList"

export const Route = createFileRoute("/_layout/projects")({
  component: ProjectsRoute,
  head: () => ({
    meta: [{ title: "项目管理" }],
  }),
})

function ProjectsRoute() {
  const navigate = useNavigate()
  return (
    <ProjectList
      onOpen={(projectId) =>
        navigate({ to: "/projects/$projectId", params: { projectId } })
      }
    />
  )
}
```

- [ ] **Step 2: 写列表组件**

新建 `frontend/src/components/Projects/ProjectList.tsx`：

```tsx
import { FolderPlus, Layers } from "lucide-react"
import { useState } from "react"

import type { ProjectSummary } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { useCreateProject, useProjects } from "@/hooks/useProjects"
useCustomToast from "@/hooks/useCustomToast"

interface ProjectListProps {
  onOpen: (projectId: string) => void
}

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
  running: "运行中",
  done: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

export function ProjectList({ onOpen }: ProjectListProps) {
  const { data: projects = [], isLoading } = useProjects()
  const createMutation = useCreateProject()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")

  const create = () => {
    if (!name.trim()) {
      showErrorToast("请填写项目名")
      return
    }
    createMutation.mutate(
      { name: name.trim(), description: description.trim() },
      {
        onSuccess: (project) => {
          showSuccessToast("项目已创建")
          setCreating(false)
          setName("")
          setDescription("")
          onOpen(project.id)
        },
        onError: (error) =>
          showErrorToast(
            error instanceof Error ? error.message : "创建项目失败",
          ),
      },
    )
  }


  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <Layers className="size-3.5" />
            Projects
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">项目管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            选择已有项目，或新建项目后在项目里上传文档并发起解析。
          </p>
        </div>
        <Button
          type="button"
          onClick={() => setCreating((value) => !value)}
        >
          <FolderPlus className="size-4" />
          新建项目
        </Button>
      </div>

      {creating && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">新建项目</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <Input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="项目名，如：XXX 需求规格"
              disabled={createMutation.isPending}
            />
            <Input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="项目说明（可选）"
              disabled={createMutation.isPending}
            />
            <div className="flex gap-2">
              <Button
                type="button"
                onClick={create}
                disabled={createMutation.isPending}
              >
                {createMutation.isPending ? "创建中..." : "创建项目"}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => setCreating(false)}
              >
                取消
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {isLoading && (
        <p className="text-sm text-muted-foreground">加载项目列表...</p>
      )}

      {!isLoading && projects.length === 0 && (
        <p className="text-sm text-muted-foreground">
          还没有项目，点右上角“新建项目”开始。
        </p>
      )}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {projects.map((project: ProjectSummary) => (
          <Card
            key={project.id}
            className="cursor-pointer transition-colors hover:border-primary/60"
            onClick={() => onOpen(project.id)}
          >
            <CardHeader>
              <CardTitle className="text-base">{project.name}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              {project.description && (
                <p className="line-clamp-2 text-xs">{project.description}</p>
              )}
              <p className="text-xs">
                文档 {project.document_count} 份 · 解析 {project.analysis_count} 次
              </p>
              {project.last_status && (
                <p className="text-xs">
                  最近状态：
                  {STATUS_LABELS[project.last_status] ?? project.last_status}
                </p>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}
```

- [ ] **Step 3: 生成路由树并类型检查**

```powershell
cd frontend
pnpm exec vite build
pnpm exec tsc -p tsconfig.build.json --noEmit
```

Expected: tsc 无输出；`frontend/src/routeTree.gen.ts` 里出现 `/projects` 路由。

---
### Task 7: 项目详情页

**Files:**
- Modify: `frontend/src/components/Analysis/UploadPanel.tsx`（导出 `DropZone`）
- Create: `frontend/src/components/Projects/ProjectDocumentPanel.tsx`
- Create: `frontend/src/components/Projects/ProjectParseDialog.tsx`
- Create: `frontend/src/components/Projects/ProjectSettingsDialog.tsx`
- Create: `frontend/src/components/Projects/ProjectDetail.tsx`
- Create: `frontend/src/routes/_layout/projects.$projectId.tsx`（路径含 `$`，用脚本写）

**Interfaces:**
- Consumes: Task 5 的 hooks；Task 6 的 `ProjectList` 跳转目标 `/projects/$projectId`。
- Produces: 路由 `/projects/$projectId`；组件 `ProjectDocumentPanel({ projectId })`、`ProjectParseDialog({ open, projectId, documents, onOpenChange, onStarted })`、`ProjectSettingsDialog({ open, project, onOpenChange, onDeleted })`、`ProjectDetail({ projectId })`。

- [ ] **Step 1: 导出 DropZone**

在 `frontend/src/components/Analysis/UploadPanel.tsx` 里，把
`interface DropZoneProps {` 改成 `export interface DropZoneProps {`，
把 `function DropZone({` 改成 `export function DropZone({`。

- [ ] **Step 2: 写文档面板**

新建 `frontend/src/components/Projects/ProjectDocumentPanel.tsx`：

```tsx
import { FileText, Trash2 } from "lucide-react"
import { useState } from "react"

import type { ProjectDocument } from "@/client/types.gen"
import { DropZone } from "@/components/Analysis/UploadPanel"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  useDeleteProjectDocument,
  useProjectDocuments,
  useUploadProjectDocument,
} from "@/hooks/useProjects"
useCustomToast from "@/hooks/useCustomToast"

interface ProjectDocumentPanelProps {
  projectId: string
}

const ROLE_LABELS: Record<string, string> = {
  requirements: "需求文档",
  design: "设计文档",
}

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export function ProjectDocumentPanel({ projectId }: ProjectDocumentPanelProps) {
  const { data: documents = [], isLoading } = useProjectDocuments(projectId)
  const uploadMutation = useUploadProjectDocument()
  const deleteMutation = useDeleteProjectDocument()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [requirementsFile, setRequirementsFile] = useState<File | null>(null)
  const [designFile, setDesignFile] = useState<File | null>(null)

  const upload = (role: "requirements" | "design", file: File | null) => {
    if (!file) return
    uploadMutation.mutate(
      { projectId, file, role },
      {
        onSuccess: () => {
          showSuccessToast("文档已上传")
          if (role === "requirements") setRequirementsFile(null)
          else setDesignFile(null)
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "上传失败"),
      },
    )
  }

  const remove = (document: ProjectDocument) => {
    deleteMutation.mutate(
      { projectId, documentId: document.id },
      {
        onSuccess: () => showSuccessToast("文档已删除"),
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "删除失败"),
      },
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">项目文档</CardTitle>
        <p className="text-xs text-muted-foreground">
          上传一次，项目下多次解析都能复用。
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <DropZone
            label="需求文档"
            hint="需求规格说明 .docx"
            file={requirementsFile}
            onFile={setRequirementsFile}
            disabled={uploadMutation.isPending}
          />
          <DropZone
            label="设计文档"
            hint="设计说明 .docx"
            file={designFile}
            onFile={setDesignFile}
            disabled={uploadMutation.isPending}
          />
        </div>
        <div className="flex gap-2">
          <Button
            type="button"
            onClick={() => upload("requirements", requirementsFile)}
            disabled={!requirementsFile || uploadMutation.isPending}
          >
            上传需求文档
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => upload("design", designFile)}
            disabled={!designFile || uploadMutation.isPending}
          >
            上传设计文档
          </Button>
        </div>

        {isLoading && (
          <p className="text-sm text-muted-foreground">加载文档列表...</p>
        )}
        {!isLoading && documents.length === 0 && (
          <p className="text-sm text-muted-foreground">还没有上传文档。</p>
        )}
        <ul className="space-y-2">
          {documents.map((document) => (
            <li
              key={document.id}
              className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm"
            >
              <FileText className="size-4 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate">
                {document.filename}
              </span>
              <Badge variant="secondary">
                {ROLE_LABELS[document.role] ?? document.role}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {formatSize(document.size)}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="删除文档"
                onClick={() => remove(document)}
                disabled={deleteMutation.isPending}
              >
                <Trash2 className="size-3.5" />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}
```

- [ ] **Step 3: 写解析弹窗**

新建 `frontend/src/components/Projects/ProjectParseDialog.tsx`：

```tsx
import { Play } from "lucide-react"
import { useState } from "react"

import type { ProjectDocument } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { useParseProject } from "@/hooks/useProjects"
useCustomToast from "@/hooks/useCustomToast"

interface ProjectParseDialogProps {
  open: boolean
  projectId: string
  documents: ProjectDocument[]
  onOpenChange: (open: boolean) => void
  onStarted: (analysisId: string) => void
}

export function ProjectParseDialog({
  open,
  projectId,
  documents,
  onOpenChange,
  onStarted,
}: ProjectParseDialogProps) {
  const requirements = documents.filter((item) => item.role === "requirements")
  const design = documents.filter((item) => item.role === "design")
  const [requirementsId, setRequirementsId] = useState("")
  const [designId, setDesignId] = useState("")
  const [title, setTitle] = useState("")
  const parseMutation = useParseProject()
  const { showErrorToast } = useCustomToast()

  const start = () => {
    if (!requirementsId || !designId) {
      showErrorToast("请各选一份需求文档与设计文档")
      return
    }
    parseMutation.mutate(
      {
        projectId,
        requirementsDocumentId: requirementsId,
        designDocumentId: designId,
        title: title.trim(),
      },
      {
        onSuccess: (analysis) => {
          onOpenChange(false)
          onStarted(analysis.id)
        },
        onError: (error) =>
          showErrorToast(
            error instanceof Error ? error.message : "解析启动失败",
          ),
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>开始解析</DialogTitle>
          <DialogDescription>
            从项目文档里各选一份需求文档与设计文档，解析在后台执行。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="解析名称（可选，默认取需求文件名）"
          />
          <select
            value={requirementsId}
            onChange={(event) => setRequirementsId(event.target.value)}
            aria-label="需求文档"
            className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">选择需求文档</option>
            {requirements.map((item) => (
              <option key={item.id} value={item.id}>
                {item.filename}
              </option>
            ))}
          </select>
          <select
            value={designId}
            onChange={(event) => setDesignId(event.target.value)}
            aria-label="设计文档"
            className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">选择设计文档</option>
            {design.map((item) => (
              <option key={item.id} value={item.id}>
                {item.filename}
              </option>
            ))}
          </select>
        </div>
        <DialogFooter>
          <Button
            type="button"
            onClick={start}
            disabled={
              parseMutation.isPending ||
              requirements.length === 0 ||
              design.length === 0
            }
          >
            <Play className="size-4" />
            {parseMutation.isPending ? "启动中..." : "开始解析"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
```

- [ ] **Step 4: 写项目设置弹窗**

新建 `frontend/src/components/Projects/ProjectSettingsDialog.tsx`：

```tsx
import { useEffect, useState } from "react"

import type { Project } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { useDeleteProject, useUpdateProject } from "@/hooks/useProjects"
useCustomToast from "@/hooks/useCustomToast"

interface ProjectSettingsDialogProps {
  open: boolean
  project: Project
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}

export function ProjectSettingsDialog({
  open,
  project,
  onOpenChange,
  onDeleted,
}: ProjectSettingsDialogProps) {
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description ?? "")
  const updateMutation = useUpdateProject()
  const deleteMutation = useDeleteProject()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  useEffect(() => {
    setName(project.name)
    setDescription(project.description ?? "")
  }, [project])

  const save = () => {
    updateMutation.mutate(
      {
        projectId: project.id,
        name: name.trim(),
        description: description.trim(),
      },
      {
        onSuccess: () => {
          showSuccessToast("项目已更新")
          onOpenChange(false)
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "更新失败"),
      },
    )
  }

  const remove = () => {
    if (
      !window.confirm(
        "删除项目会一并删除项目文档，历史分析会保留。确定删除吗？",
      )
    ) {
      return
    }
    deleteMutation.mutate(project.id, {
      onSuccess: () => {
        showSuccessToast("项目已删除")
        onOpenChange(false)
        onDeleted()
      },
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "删除失败"),
    })
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>项目设置</DialogTitle>
          <DialogDescription>改名、改说明，或删除整个项目。</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="项目名"
          />
          <Input
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="项目说明"
          />
        </div>
        <DialogFooter className="gap-2">
          <Button
            type="button"
            variant="destructive"
            onClick={remove}
            disabled={deleteMutation.isPending}
          >
            删除项目
          </Button>
          <Button
            type="button"
            onClick={save}
            disabled={updateMutation.isPending || !name.trim()}
          >
            {updateMutation.isPending ? "保存中..." : "保存"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
```

- [ ] **Step 5: 写项目详情组件**

新建 `frontend/src/components/Projects/ProjectDetail.tsx`：

```tsx
import { useNavigate } from "@tanstack/react-router"
import { Play, Settings } from "lucide-react"
import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { ProjectDocumentPanel } from "@/components/Projects/ProjectDocumentPanel"
import { ProjectParseDialog } from "@/components/Projects/ProjectParseDialog"
import { ProjectSettingsDialog } from "@/components/Projects/ProjectSettingsDialog"
import {
  useProject,
  useProjectAnalyses,
  useProjectDocuments,
} from "@/hooks/useProjects"
useCustomToast from "@/hooks/useCustomToast"

interface ProjectDetailProps {
  projectId: string
}

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
  running: "运行中",
  done: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

export function ProjectDetail({ projectId }: ProjectDetailProps) {
  const { data: project } = useProject(projectId)
  const { data: documents = [] } = useProjectDocuments(projectId)
  const { data: analyses = [] } = useProjectAnalyses(projectId)
  const navigate = useNavigate()
  const { showSuccessToast } = useCustomToast()
  const [parseOpen, setParseOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

  if (!project) {
    return <p className="text-sm text-muted-foreground">加载项目中...</p>
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            {project.name}
          </h1>
          {project.description && (
            <p className="mt-1 text-sm text-muted-foreground">
              {project.description}
            </p>
          )}
        </div>
        <div className="flex gap-2">
          <Button type="button" onClick={() => setParseOpen(true)}>
            <Play className="size-4" />
            开始解析
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => setSettingsOpen(true)}
          >
            <Settings className="size-4" />
            项目设置
          </Button>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <ProjectDocumentPanel projectId={projectId} />
        <Card>
          <CardHeader>
            <CardTitle className="text-base">解析历史</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {analyses.length === 0 && (
              <p className="text-sm text-muted-foreground">
                还没有解析记录。
              </p>
            )}
            {analyses.map((analysis) => (
              <button
                key={analysis.id}
                type="button"
                className="flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm hover:border-primary/60"
                onClick={() =>
                  navigate({
                    to: "/analysis/$analysisId/requirements",
                    params: { analysisId: analysis.id },
                  })
                }
              >
                <span className="min-w-0 flex-1 truncate">
                  {analysis.title}
                </span>
                <Badge variant="secondary">
                  {STATUS_LABELS[analysis.status] ?? analysis.status}
                </Badge>
              </button>
            ))}
          </CardContent>
        </Card>
      </div>

      <ProjectParseDialog
        open={parseOpen}
        projectId={projectId}
        documents={documents}
        onOpenChange={setParseOpen}
        onStarted={(analysisId) => {
          showSuccessToast("解析已开始")
          navigate({
            to: "/analysis/$analysisId/requirements",
            params: { analysisId },
          })
        }}
      />
      <ProjectSettingsDialog
        open={settingsOpen}
        project={project}
        onOpenChange={setSettingsOpen}
        onDeleted={() => navigate({ to: "/projects" })}
      />
    </div>
  )
}
```

- [ ] **Step 6: 写路由文件（路径含 `$`）**

路由文件名里带 `$`，权限规则会拒掉直接写文件，改用脚本：

1. 在仓库根目录新建 `write_route.py`：

```python
from pathlib import Path

dollar = chr(36)
target = Path("frontend/src/routes/_layout") / f"projects.{dollar}projectId.tsx"
target.write_text(
    '''import { createFileRoute } from "@tanstack/react-router"

import { ProjectDetail } from "@/components/Projects/ProjectDetail"

export const Route = createFileRoute("/_layout/projects/$projectId")({
  component: ProjectDetailRoute,
  head: () => ({
    meta: [{ title: "项目详情" }],
  }),
})

function ProjectDetailRoute() {
  const { projectId } = Route.useParams()
  return <ProjectDetail projectId={projectId} />
}
''',
    encoding="utf-8",
)
print("written", target)
```

2. 执行并清理：

```powershell
uv run --project backend python write_route.py
rm write_route.py
```

Expected: 输出 `written frontend/src/routes/_layout/projects.$projectId.tsx`。

- [ ] **Step 7: 生成路由树并类型检查**

```powershell
cd frontend
pnpm exec vite build
pnpm exec tsc -p tsconfig.build.json --noEmit
pnpm exec biome check src/components/Projects src/routes/_layout/projects.tsx src/hooks/useProjects.ts
```

Expected: tsc 无输出；biome 只报仓库既有的两处老问题（`consistency.tsx` 的 `canStart` 行过长、
布局路由 import 排序），不出现新问题。

---

### Task 8: 侧边栏入口与文档

**Files:**
- Modify: `frontend/src/components/Sidebar/AppSidebar.tsx`
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 6 的 `/projects` 路由。
- Produces: 侧边栏第一项“项目管理”。

- [ ] **Step 1: 改侧边栏**

在 `frontend/src/components/Sidebar/AppSidebar.tsx` 中，把 `items` 改成：

```tsx
  const items: Item[] = [
    { icon: FolderKanban, title: "项目管理", path: "/projects" },
    { icon: LayoutDashboard, title: "工作台", path: "/" },
    ...(analysisId
      ? [
          {
            icon: ListChecks,
            title: "需求单元",
            path: `/analysis/${analysisId}/requirements`,
          },
          {
            icon: Layers,
            title: "设计要素",
            path: `/analysis/${analysisId}/design`,
          },
          {
            icon: FileSearch,
            title: "一致性分析",
            path: `/analysis/${analysisId}/consistency`,
          },
          {
            icon: Download,
            title: "导出报告",
            path: `/analysis/${analysisId}/report`,
          },
        ]
      : []),
  ]
```

并在 lucide-react 的 import 里加上 `FolderKanban`：

```tsx
import {
  Download,
  FileSearch,
  FolderKanban,
  LayoutDashboard,
  Layers,
  ListChecks,
} from "lucide-react"
```

- [ ] **Step 2: 更新 README**

在 `README.md` 的页面/功能说明里，在“工作台”之后补一条：

```markdown
- **项目管理**：选择或新建项目，在项目内上传需求/设计文档并发起解析；项目下可复用文档、查看历次解析。
```

- [ ] **Step 3: 类型检查与 lint**

```powershell
cd frontend
pnpm exec tsc -p tsconfig.build.json --noEmit
pnpm exec biome check src/components/Sidebar/AppSidebar.tsx
```

Expected: tsc 无输出；biome 无新问题。

---

### Task 9: 回归验证与迁移

**Files:**
- 无新增文件。

- [ ] **Step 1: 后端全量回归**

```powershell
cd backend
uv run pytest tests/api -q
uv run ruff check app tests scripts
```

Expected: 全部通过（原有 79 个 + 新增项目用例）。

- [ ] **Step 2: 前端检查**

```powershell
cd frontend
pnpm exec tsc -p tsconfig.build.json --noEmit
```

Expected: 无输出。

- [ ] **Step 3: 业务库迁移（需用户确认后执行）**

这一步会改业务库结构，必须先征得用户同意：

```powershell
cd backend
uv run alembic upgrade head
```

Expected: 升级到 `0002_projects`；既有分析归入“默认项目”（ID `00000000-0000-4000-8000-000000000001`）。

- [ ] **Step 4: 手动验证清单（交给用户）**

1. 侧边栏点“项目管理”→ 空列表提示，点“新建项目”→ 创建后自动进入项目详情页。
2. 详情页上传一份需求文档与一份设计文档 → 文档列表出现两条，磁盘上有文件。
3. 点“开始解析”→ 各选一份 → 确认 → 跳到需求单元页，顶部进度条从 0 开始。
4. 解析完成后回到项目详情页，“解析历史”出现这条记录，状态为已解析。
5. 再上传一份新的需求文档 → 点“开始解析” → 选新文档 → 解析完成，历史里出现第二条。
6. 删掉一个项目文档 → 列表更新；删除项目 → 项目消失，历史分析仍能打开。

- [ ] **Step 5: 给出提交建议**

把改动文件清单与建议的 commit 信息交给用户，由用户自己执行提交：

```
feat: 新增项目管理页与项目详情页

- 新增 project / project_document 两表，analysis 挂到项目上，既有分析归入默认项目
- 新增项目 CRUD、文档库与从项目文档发起解析的接口
- 新增 /projects 与 /projects/$projectId 页面，侧边栏增加项目管理入口
```