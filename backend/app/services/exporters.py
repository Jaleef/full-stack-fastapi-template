"""报告导出。"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections import Counter
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.models import (
    Analysis,
    AnalysisDocument,
    AtomMapping,
    DesignElement,
    Finding,
    RequirementUnit,
)


def safe_filename(name: str) -> str:
    """生成可用于下载的文件名。"""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name or "").strip(" .")
    return cleaned[:80] or "analysis"


def _escape(text: str | None) -> str:
    """Markdown 表格转义。"""
    value = (text or "").replace("|", "\\|").replace("\n", "<br>")
    return value.strip()


def _load_analysis(session: Session, analysis_id: uuid.UUID) -> Analysis:
    """加载分析，不存在则报错。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise ValueError("分析不存在")
    return analysis


def render_markdown(session: Session, analysis_id: uuid.UUID) -> str:
    """生成 Markdown 一致性报告。"""
    analysis = _load_analysis(session, analysis_id)
    documents = list(
        session.exec(
            select(AnalysisDocument).where(
                AnalysisDocument.analysis_id == analysis_id
            )
        ).all()
    )
    findings = list(
        session.exec(
            select(Finding)
            .where(Finding.analysis_id == analysis_id)
            .order_by(Finding.severity, Finding.code)
        ).all()
    )
    unit_count = len(
        session.exec(
            select(RequirementUnit.id).where(
                RequirementUnit.analysis_id == analysis_id
            )
        ).all()
    )
    element_count = len(
        session.exec(
            select(DesignElement.id).where(
                DesignElement.analysis_id == analysis_id
            )
        ).all()
    )
    units = list(
        session.exec(
            select(RequirementUnit)
            .where(RequirementUnit.analysis_id == analysis_id)
            .order_by(RequirementUnit.order_index)
        ).all()
    )
    elements = list(
        session.exec(
            select(DesignElement)
            .where(DesignElement.analysis_id == analysis_id)
            .order_by(DesignElement.order_index)
        ).all()
    )
    mapping_count = len(
        session.exec(
            select(AtomMapping.id).where(
                AtomMapping.analysis_id == analysis_id
            )
        ).all()
    )

    stats_by_role = {
        item.get("role"): item
        for item in (analysis.stats or {}).get("documents", [])
        if isinstance(item, dict)
    }
    by_severity = Counter(finding.severity for finding in findings)
    by_status = Counter(finding.status for finding in findings)

    lines = [
        f"# 一致性分析报告：{analysis.title}",
        "",
        f"- 分析 ID：`{analysis.id}`",
        f"- 状态：{analysis.status}",
        f"- 进度：{analysis.progress}%",
        f"- 阶段：{analysis.stage or '-'}",
        f"- 生成时间：{datetime.now(UTC).isoformat()}",
        f"- 需求单元：{unit_count}",
        f"- 设计要素：{element_count}",
        f"- 映射：{mapping_count}",
        f"- 问题：{len(findings)}",
        "",
        "## 文档",
        "",
        "| 角色 | 文件名 | 版本 | 块数 | SHA-256 |",
        "|---|---|---|---:|---|",
    ]
    for document in documents:
        role_stats = stats_by_role.get(document.role, {})
        lines.append(
            "| {role} | {name} | {version} | {blocks} | `{sha}` |".format(
                role=document.role,
                name=_escape(document.filename),
                version=_escape(document.version_hint or "-"),
                blocks=role_stats.get("blocks", "-"),
                sha=(document.sha256 or "")[:16],
            )
        )

    lines.extend(
        [
            "",
            "## 需求单元",
            "",
            "| 编号 | 标题 | 描述 | 分类 | 域 | 章节 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for unit in units:
        lines.append(
            f"| {_escape(unit.external_id)} | "
            f"{_escape(unit.title or unit.description)} | "
            f"{_escape((unit.description or '')[:160])} | "
            f"{_escape(unit.category)} | {_escape(unit.domain)} | "
            f"{_escape(unit.section_no)} |"
        )
    if not units:
        lines.append("| - | 无需求单元 | - | - | - | - |")

    lines.extend(
        [
            "",
            "## 设计要素",
            "",
            "| 类型 | 编号 | 名称 | 描述 | 域 | 章节 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for element in elements:
        lines.append(
            f"| {_escape(element.kind)} | {_escape(element.code)} | "
            f"{_escape(element.name)} | "
            f"{_escape((element.description or '')[:160])} | "
            f"{_escape(element.domain)} | {_escape(element.section_no)} |"
        )
    if not elements:
        lines.append("| - | - | 无设计要素 | - | - | - |")

    lines.extend(
        [
            "",
            "## 问题概览",
            "",
            "| 严重度 | 数量 |",
            "|---|---:|",
        ]
    )
    for severity in ("blocker", "major", "minor", "info"):
        lines.append(f"| {severity} | {by_severity.get(severity, 0)} |")

    lines.extend(
        [
            "",
            "| 状态 | 数量 |",
            "|---|---:|",
        ]
    )
    for status, count in sorted(by_status.items()):
        lines.append(f"| {status} | {count} |")

    lines.extend(
        [
            "",
            "## 问题清单",
            "",
            "| 状态 | 严重度 | 维度 | 编码 | 标题 | 详情 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for finding in findings:
        lines.append(
            f"| {_escape(finding.status)} | {_escape(finding.severity)} | {_escape(finding.dimension)} | {_escape(finding.code)} | {_escape(finding.title)} | {_escape(finding.detail)} |"
        )
    if not findings:
        lines.append("| - | - | - | - | 未发现问题 | - |")

    return "\n".join(lines) + "\n"


def render_csv(session: Session, analysis_id: uuid.UUID) -> bytes:
    """生成带 UTF-8 BOM 的问题清单 CSV。"""
    _load_analysis(session, analysis_id)
    findings = list(
        session.exec(
            select(Finding)
            .where(Finding.analysis_id == analysis_id)
            .order_by(Finding.severity, Finding.code)
        ).all()
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(
        [
            "code",
            "severity",
            "dimension",
            "status",
            "title",
            "detail",
            "unit_refs",
            "element_refs",
            "suggestion",
            "fingerprint",
        ]
    )
    for finding in findings:
        writer.writerow(
            [
                finding.code,
                finding.severity,
                finding.dimension,
                finding.status,
                finding.title,
                finding.detail,
                "|".join(finding.unit_refs or []),
                "|".join(finding.element_refs or []),
                finding.suggestion or "",
                finding.fingerprint,
            ]
        )

    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
