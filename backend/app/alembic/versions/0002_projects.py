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
            f"VALUES ('{DEFAULT_PROJECT_ID}', '默认项目', "
            "'历史分析归入此项目', now(), now())"
        )
    )
    op.execute(
        sa.text(
            "UPDATE analysis SET project_id = CAST(:pid AS uuid) "
            "WHERE project_id IS NULL"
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