"""分析运行流水线：解析 → 单元/要素 → 规则 → 完成。"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import delete
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import engine
from app.domain import BlockKind, DesignKind, Heading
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
from app.services.checks import (
    FindingDraft,
    RuleContext,
    register_builtin_rules,
    run_rules,
)
from app.services.design import (
    extract_constraint,
    extract_data_table,
    extract_module,
    extract_page,
    rule_kind,
)
from app.services.docx_reader import iter_blocks
from app.services.parsing import Profile, assign_sections


def _update(
    session: Session,
    analysis: Analysis,
    progress: int,
    stage: str,
) -> None:
    """更新进度并提交。"""
    analysis.progress = progress
    analysis.stage = stage
    session.add(analysis)
    session.commit()


def _read_units(
    blocks,
    analysis_id: uuid.UUID,
) -> list[RequirementUnit]:
    """从需求表抽取单元。"""
    units: list[RequirementUnit] = []
    for block, section in assign_sections(blocks):
        if block.kind != BlockKind.TABLE or not block.table:
            continue
        if not any(
            row and row[0] and "需求描述" in row[0]
            for row in block.table
        ):
            continue

        description = ""
        for row in block.table:
            if len(row) >= 2 and "需求描述" in row[0]:
                description = row[1].strip()
                break
        if not description:
            continue

        external_id = ""
        parent_id = ""
        for row in block.table:
            if len(row) >= 4 and "需求ID" in row[0]:
                external_id = row[1].strip()
                parent_id = row[3].strip()
                break

        units.append(
            RequirementUnit(
                analysis_id=analysis_id,
                unit_key=f"req:{section.number}:{block.index}",
                external_id=external_id or None,
                parent_external_id=parent_id or None,
                title=section.title or None,
                description=description,
                raw_text=description,
                section_no=section.number or None,
                section_title=section.title or None,
                order_index=block.index,
            )
        )
    return units


def _read_headings(pairs) -> list[Heading]:
    """构造标题列表。"""
    headings: list[Heading] = []
    seen: set[str] = set()
    for block, section in pairs:
        if not section.number or not section.title or section.number in seen:
            continue
        if block.kind != BlockKind.PARAGRAPH:
            continue
        seen.add(section.number)
        headings.append(
            Heading(
                number=section.number,
                title=section.title,
                level=section.level,
            )
        )
    return headings


def _read_elements(
    blocks,
    analysis_id: uuid.UUID,
) -> list[DesignElement]:
    """规则抽取设计要素。"""
    profile = Profile(name="generic")
    elements: list[DesignElement] = []
    last_paragraph: dict[str, str] = {}

    for block, section in assign_sections(blocks):
        if block.kind == BlockKind.PARAGRAPH and block.text:
            if block.text.strip() != section.title.strip():
                last_paragraph[section.number] = block.text

        if block.kind != BlockKind.TABLE:
            if block.kind == BlockKind.PARAGRAPH:
                kind = rule_kind(block, section.title)
                if kind == DesignKind.PAGE:
                    elements.append(
                        extract_page(
                            analysis_id,
                            block,
                            section_no=section.number or None,
                            section_title=section.title or None,
                        )
                    )
            continue

        kind = rule_kind(block, section.title)
        if kind == DesignKind.MODULE:
            elements.append(
                extract_module(
                    analysis_id,
                    block,
                    profile=profile,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            )
        elif kind == DesignKind.DATA_TABLE:
            elements.append(
                extract_data_table(
                    analysis_id,
                    block,
                    name=(
                        block.caption
                        or last_paragraph.get(section.number)
                        or section.title
                    ),
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            )
        elif kind == DesignKind.CONSTRAINT:
            elements.extend(
                extract_constraint(
                    analysis_id,
                    block,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            )
    return elements


def _to_finding(analysis_id: uuid.UUID, draft: FindingDraft) -> Finding:
    """把规则草稿转为数据库问题。"""
    return Finding(
        analysis_id=analysis_id,
        code=draft.code,
        dimension=draft.dimension.value,
        severity=draft.severity.value,
        title=draft.title,
        detail=draft.detail,
        unit_refs=draft.unit_refs,
        atom_refs=draft.atom_refs,
        element_refs=draft.element_refs,
        evidence=draft.evidence,
        suggestion=draft.suggestion,
        confidence=draft.confidence,
        source=draft.source,
        fingerprint=draft.fingerprint,
    )


def _build_decisions(
    analysis_id: uuid.UUID,
    requirement_pairs,
    design_pairs,
) -> list[ParseDecision]:
    """为审计页生成规则层面的块判定。"""
    decisions: list[ParseDecision] = []

    for block, section in requirement_pairs:
        is_requirement = (
            block.kind == BlockKind.TABLE
            and any(
                row and row[0] and "需求描述" in row[0]
                for row in (block.table or [])
            )
        )
        decisions.append(
            ParseDecision(
                analysis_id=analysis_id,
                role="requirements",
                block_index=block.index,
                section_no=section.number or None,
                section_title=section.title or None,
                text=block.text or "",
                verdict="requirement" if is_requirement else "not_requirement",
                kind="requirement" if is_requirement else None,
                reason=(
                    "需求描述表"
                    if is_requirement
                    else "页范围内非需求描述表"
                ),
                order_index=block.index,
            )
        )

    for block, section in design_pairs:
        kind = rule_kind(block, section.title)
        decisions.append(
            ParseDecision(
                analysis_id=analysis_id,
                role="design",
                block_index=block.index,
                section_no=section.number or None,
                section_title=section.title or None,
                text=block.text or "",
                verdict="element" if kind else "not_element",
                kind=kind.value if kind else None,
                reason=(
                    f"规则识别为 {kind.value}"
                    if kind
                    else "规则未识别为设计要素"
                ),
                order_index=block.index,
            )
        )

    return decisions


def _clear_results(session: Session, analysis_id: uuid.UUID) -> None:
    """清空上一次运行结果，保留上传文档。"""
    for model in (
        Finding,
        AtomMapping,
        AtomicRequirement,
        DesignElement,
        RequirementUnit,
        ParseDecision,
    ):
        session.exec(
            delete(model).where(model.analysis_id == analysis_id)
        )
    session.commit()


def _finding_brief(finding: Finding) -> dict:
    """复检 diff 中的问题摘要。"""
    return {
        "fingerprint": finding.fingerprint,
        "code": finding.code,
        "severity": finding.severity,
        "title": finding.title,
        "status": finding.status,
    }


def compute_diff(
    session: Session,
    analysis_id: uuid.UUID,
    previous_id: uuid.UUID,
) -> dict:
    """按 fingerprint 比较两次分析的问题。"""
    previous = list(
        session.exec(
            select(Finding).where(Finding.analysis_id == previous_id)
        ).all()
    )
    current = list(
        session.exec(
            select(Finding).where(Finding.analysis_id == analysis_id)
        ).all()
    )
    previous_map = {
        finding.fingerprint: finding
        for finding in previous
        if finding.fingerprint
    }
    current_map = {
        finding.fingerprint: finding
        for finding in current
        if finding.fingerprint
    }

    new_items = [
        _finding_brief(current_map[key])
        for key in sorted(current_map.keys() - previous_map.keys())
    ]
    closed_items = [
        _finding_brief(previous_map[key])
        for key in sorted(previous_map.keys() - current_map.keys())
    ]
    persisting_items = [
        _finding_brief(current_map[key])
        for key in sorted(current_map.keys() & previous_map.keys())
    ]
    return {
        "new": new_items,
        "closed": closed_items,
        "persisting": persisting_items,
        "new_count": len(new_items),
        "closed_count": len(closed_items),
        "persisting_count": len(persisting_items),
    }


def run_pipeline(session: Session, analysis_id: uuid.UUID) -> Analysis:
    """同步执行规则流水线，期间持续写进度。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise ValueError("分析不存在")

    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    analysis.finished_at = None
    session.add(analysis)
    session.commit()

    try:
        _update(session, analysis, 5, "clear")
        _clear_results(session, analysis_id)

        documents = list(
            session.exec(
                select(AnalysisDocument).where(
                    AnalysisDocument.analysis_id == analysis_id
                )
            ).all()
        )
        if len(documents) != 2:
            raise ValueError("分析必须包含需求与设计两份文档")
        by_role = {document.role: document for document in documents}
        if "requirements" not in by_role or "design" not in by_role:
            raise ValueError("缺少 requirements 或 design 文档")

        _update(session, analysis, 15, "parse")
        requirement_blocks = list(
            iter_blocks(
                by_role["requirements"].stored_path,
                page_start=settings.REQUIREMENT_PAGE_START,
                page_end=settings.REQUIREMENT_PAGE_END or None,
            )
        )
        design_blocks = list(
            iter_blocks(
                by_role["design"].stored_path,
                page_start=settings.DESIGN_PAGE_START,
                page_end=settings.DESIGN_PAGE_END or None,
            )
        )

        _update(session, analysis, 35, "units")
        units = _read_units(requirement_blocks, analysis_id)
        session.add_all(units)
        session.commit()

        _update(session, analysis, 55, "design")
        elements = _read_elements(design_blocks, analysis_id)
        session.add_all(elements)
        session.commit()

        _update(session, analysis, 65, "audit")
        decisions = _build_decisions(
            analysis_id,
            list(assign_sections(requirement_blocks)),
            list(assign_sections(design_blocks)),
        )
        session.add_all(decisions)
        session.commit()

        _update(session, analysis, 75, "rules")
        headings = _read_headings(
            list(assign_sections(requirement_blocks))
        )
        register_builtin_rules()
        findings = run_rules(
            RuleContext(
                units=units,
                elements=elements,
                headings=headings,
            )
        )
        session.add_all(
            [_to_finding(analysis_id, finding) for finding in findings]
        )
        session.commit()
        _update(session, analysis, 90, "aggregate")

        findings_by_code = Counter(item.code for item in findings)
        findings_by_severity = Counter(
            item.severity.value for item in findings
        )
        analysis.stats = {
            **(analysis.stats or {}),
            "units": len(units),
            "elements": len(elements),
            "findings": len(findings),
            "findings_by_code": dict(findings_by_code),
            "findings_by_severity": dict(findings_by_severity),
        }
        if analysis.previous_id:
            analysis.diff = compute_diff(
                session,
                analysis.id,
                analysis.previous_id,
            )
        analysis.progress = 100
        analysis.stage = "done"
        analysis.status = "done"
        analysis.finished_at = datetime.now(UTC)
        session.add(analysis)
        session.commit()
        session.refresh(analysis)
        return analysis
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            analysis.status = "failed"
            analysis.stage = "failed"
            analysis.error = str(exc)[:2000]
            session.add(analysis)
            session.commit()
        raise


def run_pipeline_task(analysis_id: uuid.UUID, bind=None) -> None:
    """BackgroundTasks 入口：使用独立数据库会话。"""
    with Session(bind or engine) as session:
        run_pipeline(session, analysis_id)
