"""分析运行流水线：解析 → 单元/要素 → 规则 → 完成。"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy import inspect as sa_inspect
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import engine
from app.domain import BlockKind, DesignKind, Heading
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
from app.services.checks import (
    FindingDraft,
    RuleContext,
    register_builtin_rules,
    run_rules,
)
from app.services.design import (
    extract_page,
    extract_table_element,
    extract_text_element,
    infer_domain,
    judge_blocks,
    rule_kind,
)
from app.services.docx_reader import iter_blocks
from app.services.llm import (
    EmbeddingError,
    LLMError,
    build_client,
    build_embedding_client,
)
from app.services.mapping import (
    apply_cross_domain_guard,
    collect_findings,
    finalize_links,
    judge_atom,
    validate_evidence,
    validate_refs,
)
from app.services.parsing import assign_sections
from app.services.requirements import (
    AtomDraft,
    build_atoms,
    prepare_atoms_for_merge,
    split_atoms,
)
from app.services.retrieval import BM25FieldIndex, CandidateRetriever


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


def _page_range_for(
    analysis: Analysis,
    role: str,
    default_start: int,
    default_end: int | None,
) -> tuple[int, int | None]:
    """配置优先，否则使用 .env 页范围。"""
    role_config = (analysis.config or {}).get(role)
    if not isinstance(role_config, dict):
        return default_start, default_end
    start = int(role_config.get("page_start", default_start))
    end_value = role_config.get("page_end", default_end or 0)
    end = int(end_value) if end_value not in (None, 0) else None
    return max(1, start), end


def _read_units(
    pairs,
    analysis_id: uuid.UUID,
) -> list[RequirementUnit]:
    """从需求表或英文条款段落抽取单元。"""

    def is_description_label(value: str) -> bool:
        label = (value or "").strip()
        normalized = re.sub(r"\s+", "", label).lower()
        return (
            "需求描述" in label
            or normalized in {"requirementdescription", "description"}
        )

    def unit_number(index: int) -> str:
        return f"REQ-{index:03d}"

    def unit_domain(section, description: str) -> str | None:
        path = " ".join(section.path) if section.path else section.title
        return infer_domain(path) or infer_domain(description)

    units: list[RequirementUnit] = []
    for block, section in pairs:
        if block.kind != BlockKind.TABLE or not block.table:
            continue

        header = block.table[0] if block.table else []
        description_index = next(
            (
                index
                for index, cell in enumerate(header)
                if is_description_label(cell)
            ),
            None,
        )
        if description_index is not None:
            for row in block.table[1:]:
                if len(row) <= description_index:
                    continue
                description = row[description_index].strip()
                if not description:
                    continue
                units.append(
                    RequirementUnit(
                        analysis_id=analysis_id,
                        unit_key=unit_number(len(units) + 1),
                        title=section.title or None,
                        description=description,
                        raw_text=description,
                        section_no=section.number or None,
                        section_title=section.title or None,
                        domain=unit_domain(section, description),
                        order_index=block.index + len(units),
                    )
                )
            continue

        if not any(
            row and row[0] and is_description_label(row[0])
            for row in block.table
        ):
            continue

        description = ""
        for row in block.table:
            if len(row) >= 2 and is_description_label(row[0]):
                description = row[1].strip()
                break
        if not description:
            continue

        units.append(
            RequirementUnit(
                analysis_id=analysis_id,
                unit_key=unit_number(len(units) + 1),
                title=section.title or None,
                description=description,
                raw_text=description,
                section_no=section.number or None,
                section_title=section.title or None,
                domain=unit_domain(section, description),
                order_index=block.index,
            )
        )

    if units:
        return units

    for block, section in pairs:
        if block.kind != BlockKind.PARAGRAPH:
            continue
        text = block.text.strip()
        if len(text) < 20 or not re.search(
            r"\b(shall|must|should)\b",
            text,
            re.IGNORECASE,
        ):
            continue
        units.append(
            RequirementUnit(
                analysis_id=analysis_id,
                unit_key=unit_number(len(units) + 1),
                title=section.title or None,
                description=text,
                raw_text=text,
                section_no=section.number or None,
                section_title=section.title or None,
                domain=unit_domain(section, text),
                order_index=block.index,
            )
        )
        if len(units) >= 50:
            break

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


DESIGN_BATCH_SIZE = 20


class AnalysisCancelled(Exception):
    """用户请求停止当前解析。"""


def _check_cancelled(
    session: Session,
    analysis_id: uuid.UUID,
    run_id: str | None = None,
) -> None:
    # 取消请求来自另一个请求/会话，必须绕过当前 Session 的 identity map
    session.expire_all()
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        return
    stats = analysis.stats or {}
    if run_id is not None and stats.get("parse_run_id") != run_id:
        raise AnalysisCancelled
    if stats.get("cancel_requested"):
        raise AnalysisCancelled


def _check_run_cancelled(
    session: Session,
    analysis_id: uuid.UUID,
    run_id: str,
) -> None:
    """一致性分析的协作式停止检查。

    被请求停止，或已被新一轮运行接管时抛 AnalysisCancelled。
    """
    session.expire_all()
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        return
    stats = analysis.stats or {}
    if stats.get("run_id") != run_id:
        raise AnalysisCancelled
    if stats.get("cancel_requested"):
        raise AnalysisCancelled


def _snapshot_consistency_results(
    session: Session,
    analysis_id: uuid.UUID,
) -> dict[str, list[dict[str, Any]]]:
    """把当前一致性结果读成字典快照，供中途停止时恢复。"""
    snapshot: dict[str, list[dict[str, Any]]] = {}
    for model in (Finding, AtomMapping, ParseDecision):
        rows = session.exec(
            select(model).where(model.analysis_id == analysis_id)
        ).all()
        snapshot[model.__name__] = [row.model_dump() for row in rows]
    return snapshot


def _restore_consistency_results(
    session: Session,
    analysis_id: uuid.UUID,
    snapshot: dict[str, list[dict[str, Any]]],
) -> None:
    """停止分析后把上一次的结果写回，页面继续展示原来的数据。"""
    _clear_consistency_results(session, analysis_id)
    for model in (Finding, AtomMapping, ParseDecision):
        rows = snapshot.get(model.__name__, [])
        if rows:
            session.add_all([model(**row) for row in rows])
    session.commit()


_PARSE_RESTORE_ORDER = (
    RequirementUnit,
    AtomicRequirement,
    AtomSource,
    DesignElement,
    AtomMapping,
    Finding,
    ParseDecision,
)


def _missing_documents(session: Session, analysis_id: uuid.UUID) -> list[str]:
    """返回磁盘上已丢失的源文档文件名。"""
    rows = session.exec(
        select(AnalysisDocument).where(
            AnalysisDocument.analysis_id == analysis_id
        )
    ).all()
    return [
        row.filename for row in rows if not Path(row.stored_path).exists()
    ]

def _snapshot_parse_scope(
    session: Session,
    analysis_id: uuid.UUID,
    scope: str,
) -> dict[str, list[dict[str, Any]]]:
    """按解析范围把即将被清理的行读成字典快照。"""
    snapshot: dict[str, list[dict[str, Any]]] = {}

    def take(model, statement) -> None:
        snapshot[model.__name__] = [
            row.model_dump() for row in session.exec(statement).all()
        ]

    if scope in {"all", "requirements"}:
        take(
            RequirementUnit,
            select(RequirementUnit).where(
                RequirementUnit.analysis_id == analysis_id
            ),
        )
        take(
            AtomicRequirement,
            select(AtomicRequirement).where(
                AtomicRequirement.analysis_id == analysis_id
            ),
        )
        unit_ids = select(RequirementUnit.id).where(
            RequirementUnit.analysis_id == analysis_id
        )
        take(AtomSource, select(AtomSource).where(AtomSource.unit_id.in_(unit_ids)))
    if scope in {"all", "design"}:
        take(
            DesignElement,
            select(DesignElement).where(
                DesignElement.analysis_id == analysis_id
            ),
        )

    take(Finding, select(Finding).where(Finding.analysis_id == analysis_id))
    take(AtomMapping, select(AtomMapping).where(AtomMapping.analysis_id == analysis_id))

    decision_statement = select(ParseDecision).where(
        ParseDecision.analysis_id == analysis_id
    )
    if scope == "requirements":
        decision_statement = decision_statement.where(
            ParseDecision.role == "requirements"
        )
    elif scope == "design":
        decision_statement = decision_statement.where(
            ParseDecision.role == "design"
        )
    take(ParseDecision, decision_statement)
    return snapshot


def _restore_parse_scope(
    session: Session,
    analysis_id: uuid.UUID,
    scope: str,
    snapshot: dict[str, list[dict[str, Any]]],
) -> None:
    """取消解析后把快照按外键顺序写回。"""
    if scope == "requirements":
        _clear_requirement_results(session, analysis_id)
    elif scope == "design":
        _clear_design_results(session, analysis_id)
    else:
        _clear_results(session, analysis_id)

    # 逐表落库：同一次 flush 不保证按外键顺序插入，AtomSource 可能先于原子写入。
    # 清理后旧实例仍留在 identity map 里，同主键的新实例会被丢弃，
    # 因此先按主键把快照涉及的那几行摘出去，不动调用方手里的其他对象。
    for model in _PARSE_RESTORE_ORDER:
        rows = snapshot.get(model.__name__, [])
        if not rows:
            continue
        ids = {row["id"] for row in rows}
        for stale in list(session.identity_map.values()):
            state = sa_inspect(stale, raiseerr=False)
            if (
                state is not None
                and state.mapper.class_ is model
                and state.identity
                and state.identity[0] in ids
            ):
                session.expunge(stale)
        session.add_all([model(**row) for row in rows])
        session.flush()
    session.commit()


def _with_section_domain(
    element: DesignElement,
    section,
) -> DesignElement:
    path = " ".join(section.path) if section.path else section.title
    element.domain = infer_domain(path) or infer_domain(section.title)
    return element


def _iter_elements(
    pairs,
    analysis_id: uuid.UUID,
    client=None,
    batch_size: int = DESIGN_BATCH_SIZE,
):
    """按批产出设计要素，表格直接成要素，正文按批交给 LLM。"""
    for start in range(0, len(pairs), batch_size):
        chunk = pairs[start : start + batch_size]
        text_blocks = []
        text_titles = []
        for block, section in chunk:
            if (
                block.kind == BlockKind.PARAGRAPH
                and block.text
                and block.text.strip() != section.title.strip()
            ):
                text_blocks.append(block)
                text_titles.append(section.title or "")

        text_decisions = {}
        if client is not None and text_blocks:
            try:
                decisions = judge_blocks(
                    client,
                    text_blocks,
                    text_titles,
                    batch_size=12,
                    force=True,
                )
                text_decisions = {
                    decision.index: decision for decision in decisions
                }
            except LLMError:
                text_decisions = {}

        batch: list[DesignElement] = []
        text_index = 0
        for block, section in chunk:
            if block.kind == BlockKind.TABLE:
                batch.append(
                    _with_section_domain(
                        extract_table_element(
                            analysis_id,
                            block,
                            section_no=section.number or None,
                            section_title=section.title or None,
                        ),
                        section,
                    )
                )
                continue

            if block.kind != BlockKind.PARAGRAPH or not block.text:
                continue
            if block.text.strip() == section.title.strip():
                continue

            current_index = text_index
            text_index += 1
            kind = rule_kind(block, section.title)
            if client is None and kind == DesignKind.PAGE:
                batch.append(
                    _with_section_domain(
                        extract_page(
                            analysis_id,
                            block,
                            section_no=section.number or None,
                            section_title=section.title or None,
                        ),
                        section,
                    )
                )
                continue

            decision = text_decisions.get(current_index)
            if decision is None or decision.verdict != "element":
                continue
            try:
                element_kind = DesignKind(decision.kind)
            except (TypeError, ValueError):
                element_kind = kind or DesignKind.MODULE
            batch.append(
                _with_section_domain(
                    extract_text_element(
                        analysis_id,
                        block,
                        element_kind,
                        section_no=section.number or None,
                        section_title=section.title or None,
                    ),
                    section,
                )
            )

        yield batch


def _read_elements(
    pairs,
    analysis_id: uuid.UUID,
    client=None,
) -> list[DesignElement]:
    """读取全部设计要素，供测试和一次性调用。"""
    return [
        element
        for batch in _iter_elements(pairs, analysis_id, client)
        for element in batch
    ]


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
    scope: str = "all",
) -> list[ParseDecision]:
    """为审计页生成规则层面的块判定。"""
    decisions: list[ParseDecision] = []

    if scope in {"all", "requirements"}:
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
                    verdict=(
                        "requirement" if is_requirement else "not_requirement"
                    ),
                    kind="requirement" if is_requirement else None,
                    reason=(
                        "需求描述表"
                        if is_requirement
                        else "页范围内非需求描述表"
                    ),
                    order_index=block.index,
                )
            )

    if scope in {"all", "design"}:
        for block, section in design_pairs:
            if block.kind == BlockKind.TABLE:
                kind = rule_kind(block, section.title) or DesignKind.MODULE
                verdict = "element"
                reason = f"设计表按 {kind.value} 抽取"
            else:
                kind = rule_kind(block, section.title)
                verdict = "element" if kind else "not_element"
                reason = (
                    f"规则识别为 {kind.value}"
                    if kind
                    else "正文/图片/图题/公式，未进入规则抽取"
                )
            decisions.append(
                ParseDecision(
                    analysis_id=analysis_id,
                    role="design",
                    block_index=block.index,
                    section_no=section.number or None,
                    section_title=section.title or None,
                    text=block.text or "",
                    verdict=verdict,
                    kind=kind.value if kind else None,
                    reason=reason,
                    order_index=block.index,
                )
            )

    return decisions


def _clear_results(session: Session, analysis_id: uuid.UUID) -> None:
    """清空全部派生数据，保留上传文档。"""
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


def _clear_consistency_results(
    session: Session,
    analysis_id: uuid.UUID,
) -> None:
    """只清理一致性结果，保留手动编辑的单元/要素/原子。"""
    for model in (Finding, AtomMapping, ParseDecision):
        session.exec(
            delete(model).where(model.analysis_id == analysis_id)
        )
    session.commit()


def _clear_requirement_results(
    session: Session,
    analysis_id: uuid.UUID,
) -> None:
    """只清理需求侧结果，保留设计要素。"""
    session.exec(
        delete(Finding).where(Finding.analysis_id == analysis_id)
    )
    session.exec(
        delete(AtomMapping).where(AtomMapping.analysis_id == analysis_id)
    )
    session.exec(
        delete(ParseDecision).where(
            ParseDecision.analysis_id == analysis_id,
            ParseDecision.role == "requirements",
        )
    )
    unit_ids = select(RequirementUnit.id).where(
        RequirementUnit.analysis_id == analysis_id
    )
    session.exec(
        delete(AtomSource).where(AtomSource.unit_id.in_(unit_ids))
    )
    session.exec(
        delete(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis_id
        )
    )
    session.exec(
        delete(RequirementUnit).where(
            RequirementUnit.analysis_id == analysis_id
        )
    )
    session.commit()


def _clear_design_results(
    session: Session,
    analysis_id: uuid.UUID,
) -> None:
    """只清理设计侧结果，保留需求单元和原子。"""
    session.exec(
        delete(Finding).where(Finding.analysis_id == analysis_id)
    )
    session.exec(
        delete(AtomMapping).where(AtomMapping.analysis_id == analysis_id)
    )
    session.exec(
        delete(ParseDecision).where(
            ParseDecision.analysis_id == analysis_id,
            ParseDecision.role == "design",
        )
    )
    session.exec(
        delete(DesignElement).where(
            DesignElement.analysis_id == analysis_id
        )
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


def _create_fallback_atoms(
    session: Session,
    analysis_id: uuid.UUID,
    units: list[RequirementUnit],
) -> list[AtomicRequirement]:
    """为每个尚无来源的单元创建一条兜底原子。"""
    if not units:
        return []

    unit_ids = [unit.id for unit in units]
    existing_sources = list(
        session.exec(
            select(AtomSource.unit_id).where(
                AtomSource.unit_id.in_(unit_ids)
            )
        ).all()
    )
    covered = set(existing_sources)

    atoms: list[AtomicRequirement] = []
    sources: list[AtomSource] = []
    for unit in units:
        if unit.id in covered:
            continue
        text = (unit.raw_text or unit.description or "").strip()
        if not text:
            continue
        atom = AtomicRequirement(
            analysis_id=analysis_id,
            text=text,
            search_text=text,
            kind=(unit.category or "other")[:32],
            variant_count=1,
            merge_method="unit_fallback",
            order_index=len(atoms),
        )
        atoms.append(atom)
        sources.append(
            AtomSource(
                atom_id=atom.id,
                unit_id=unit.id,
                seq=0,
                span_text=text[:500],
            )
        )

    if not atoms:
        return []
    session.add_all(atoms)
    session.flush()
    session.add_all(sources)
    session.commit()
    return atoms


def _atoms_for_units(
    session: Session,
    units: list[RequirementUnit],
) -> list[AtomicRequirement]:
    """按单元顺序加载其来源原子（每个单元取第一个）。"""
    if not units:
        return []
    unit_ids = [unit.id for unit in units]
    sources = list(
        session.exec(
            select(AtomSource)
            .where(AtomSource.unit_id.in_(unit_ids))
            .order_by(AtomSource.seq)
        ).all()
    )
    atom_ids = [source.atom_id for source in sources]
    if not atom_ids:
        return []
    atoms = {
        atom.id: atom
        for atom in session.exec(
            select(AtomicRequirement).where(
                AtomicRequirement.id.in_(atom_ids)
            )
        ).all()
    }
    by_unit: dict[uuid.UUID, AtomicRequirement] = {}
    for source in sources:
        if source.unit_id not in by_unit and source.atom_id in atoms:
            by_unit[source.unit_id] = atoms[source.atom_id]
    return [
        by_unit[unit.id]
        for unit in units
        if unit.id in by_unit
    ]


def _run_semantic_stage(
    session: Session,
    analysis: Analysis,
    units: list[RequirementUnit],
    elements: list[DesignElement],
    run_id: str | None = None,
) -> dict:
    """对全部原子做 BM25 召回与 LLM 裁决，生成多对多映射。"""
    if not units or not elements:
        return {"enabled": False, "atoms": 0, "mappings": 0}

    client = build_client(settings)
    unit_by_id = {unit.id: unit for unit in units}
    unit_ids = list(unit_by_id)
    sources = list(
        session.exec(
            select(AtomSource)
            .where(AtomSource.unit_id.in_(unit_ids))
            .order_by(AtomSource.seq)
        ).all()
    )
    atom_ids = [source.atom_id for source in sources]
    atoms_by_id = {
        atom.id: atom
        for atom in session.exec(
            select(AtomicRequirement).where(
                AtomicRequirement.id.in_(atom_ids)
            )
        ).all()
    }

    atom_pairs: list[tuple[AtomicRequirement, RequirementUnit]] = []
    seen_atoms: set[uuid.UUID] = set()
    for source in sources:
        atom = atoms_by_id.get(source.atom_id)
        unit = unit_by_id.get(source.unit_id)
        if atom is None or unit is None or atom.id in seen_atoms:
            continue
        seen_atoms.add(atom.id)
        title = unit.title or unit.section_title or ""
        atom.search_text = f"{atom.text} {title}".strip()
        atom_pairs.append((atom, unit))

    if not atom_pairs:
        return {"enabled": False, "atoms": 0, "mappings": 0}

    session.add_all([atom for atom, _unit in atom_pairs])
    session.commit()

    index = BM25FieldIndex(
        [
            {
                "id": element.id,
                "element_key": element.element_key,
                "kind": element.kind,
                "name": element.name,
                "caption": element.caption or "",
                "description": element.description or "",
                "fields": element.fields or [],
            }
            for element in elements
        ]
    )
    retriever = CandidateRetriever(session, index)
    elements_by_key = {
        element.element_key: element
        for element in elements
    }

    mappings: list[AtomMapping] = []
    for atom, unit in atom_pairs:
        if run_id is not None:
            _check_run_cancelled(session, analysis.id, run_id)
        candidates = retriever.for_atom(analysis.id, atom, k=5)
        if not candidates:
            continue
        try:
            verdict = judge_atom(
                client,
                atom.text,
                unit.title or unit.section_title or "",
                candidates,
            )
        except LLMError:
            continue
        verdict = validate_refs(verdict, candidates)
        texts = {
            candidate.element_key: (
                candidate.text
                or elements_by_key.get(candidate.element_key).description
                or ""
            )
            for candidate in candidates
            if elements_by_key.get(candidate.element_key) is not None
        }
        verdict = validate_evidence(verdict, atom.text, texts)
        domain = unit.domain or infer_domain(unit.title or "")
        verdict = apply_cross_domain_guard(
            verdict,
            domain,
            {
                key: element.domain or ""
                for key, element in elements_by_key.items()
            },
        )
        verdict = finalize_links(verdict)

        for link in verdict.links:
            element = elements_by_key.get(link.element)
            if element is None:
                continue
            mappings.append(
                AtomMapping(
                    analysis_id=analysis.id,
                    atom_id=atom.id,
                    element_id=element.id,
                    relation=link.relation,
                    confidence=link.confidence,
                    method="llm",
                    rationale=link.rationale,
                    evidence={
                        "atom": link.evidence.atom,
                        "element": link.evidence.element,
                    },
                    review_status="open",
                )
            )

    session.add_all(mappings)
    session.commit()

    semantic_findings = collect_findings(
        analysis.id,
        [atom for atom, _unit in atom_pairs],
        elements,
        mappings,
    )
    session.add_all(semantic_findings)
    session.commit()

    return {
        "enabled": True,
        "units": len(units),
        "atoms": len(atom_pairs),
        "mappings": len(mappings),
        "findings": len(semantic_findings),
    }


def _load_blocks(
    session: Session,
    analysis: Analysis,
) -> tuple[list, list]:
    """加载两份文档，保留完整章节上下文后按页范围过滤。"""
    documents = list(
        session.exec(
            select(AnalysisDocument).where(
                AnalysisDocument.analysis_id == analysis.id
            )
        ).all()
    )
    if len(documents) != 2:
        raise ValueError("分析必须包含需求与设计两份文档")
    by_role = {document.role: document for document in documents}
    if "requirements" not in by_role or "design" not in by_role:
        raise ValueError("缺少 requirements 或 design 文档")

    requirement_start, requirement_end = _page_range_for(
        analysis,
        "requirements",
        settings.REQUIREMENT_PAGE_START,
        settings.REQUIREMENT_PAGE_END or None,
    )
    design_start, design_end = _page_range_for(
        analysis,
        "design",
        settings.DESIGN_PAGE_START,
        settings.DESIGN_PAGE_END or None,
    )
    def load_pairs(path, start: int, end: int | None):
        pairs = list(assign_sections(list(iter_blocks(path))))
        return [
            pair
            for pair in pairs
            if pair[0].page >= start
            and (end is None or pair[0].page <= end)
        ]

    requirement_blocks = load_pairs(
        by_role["requirements"].stored_path,
        requirement_start,
        requirement_end,
    )
    design_blocks = load_pairs(
        by_role["design"].stored_path,
        design_start,
        design_end,
    )
    return requirement_blocks, design_blocks


def _atomize_units(
    session: Session,
    units: list[RequirementUnit],
    start_order: int,
    client,
    embedder,
    run_id: str | None = None,
) -> int:
    """逐单元调用 LLM 拆原子并分类，批量生成 embedding 后落库。"""
    atoms: list[AtomicRequirement] = []
    sources: list[AtomSource] = []
    titles: dict[uuid.UUID, str] = {}
    drafts_by_unit: dict[uuid.UUID, list[AtomDraft]] = {}

    if client is not None:
        workers = max(1, min(settings.LLM_CONCURRENCY, len(units)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for unit in units:
                text = (unit.raw_text or unit.description or "").strip()
                if not text:
                    continue
                context = (
                    f"{unit.section_title or ''} {unit.title or ''}"
                ).strip()
                futures[
                    pool.submit(split_atoms, client, text, context)
                ] = unit.id
            for future in as_completed(futures):
                unit_id = futures[future]
                try:
                    drafts_by_unit[unit_id] = future.result()
                except LLMError:
                    drafts_by_unit[unit_id] = []

    for unit in units:
        text = (unit.raw_text or unit.description or "").strip()
        if not text:
            continue

        drafts = drafts_by_unit.get(unit.id, [])
        if not drafts:
            drafts = [
                AtomDraft(
                    text=text,
                    spans=[text],
                    kind="other",
                    note="LLM 未返回原子，整段兜底",
                )
            ]

        unit_atoms, unit_sources = build_atoms(unit, drafts)
        for atom in unit_atoms:
            titles[atom.id] = unit.title or unit.section_title or ""
        atoms.extend(unit_atoms)
        sources.extend(unit_sources)

    if not atoms:
        return 0

    for offset, atom in enumerate(atoms):
        atom.order_index = start_order + offset

    if embedder is not None:
        try:
            prepare_atoms_for_merge(atoms, embedder, titles)
        except EmbeddingError:
            # 向量服务暂时不可用时仍保留原子，后续可重跑向量化
            pass

    if run_id is not None and units:
        _check_cancelled(session, units[0].analysis_id, run_id)

    session.add_all(atoms)
    session.flush()
    session.add_all(sources)
    session.commit()
    return len(atoms)


def _parse_design_batches(
    session: Session,
    analysis: Analysis,
    design_blocks,
    analysis_id: uuid.UUID,
    design_client,
    run_id: str,
) -> int:
    """分批抽取并提交设计要素，返回本批数量。"""
    table_pairs = [
        pair for pair in design_blocks if pair[0].kind == BlockKind.TABLE
    ]
    text_pairs = [
        pair for pair in design_blocks if pair[0].kind != BlockKind.TABLE
    ]
    table_batches = max(
        1,
        (len(table_pairs) + DESIGN_BATCH_SIZE - 1) // DESIGN_BATCH_SIZE,
    )
    text_batches = max(
        1,
        (len(text_pairs) + DESIGN_BATCH_SIZE - 1) // DESIGN_BATCH_SIZE,
    )
    element_count = 0

    for batch_index, batch in enumerate(
        _iter_elements(table_pairs, analysis_id, client=None),
        start=1,
    ):
        _check_cancelled(session, analysis_id, run_id)
        if batch:
            session.add_all(batch)
            session.commit()
            element_count += len(batch)
        analysis.stats = {
            **(analysis.stats or {}),
            "elements": element_count,
        }
        progress = 80 + int(5 * min(batch_index, table_batches) / table_batches)
        _update(session, analysis, progress, "design")

    for batch_index, batch in enumerate(
        _iter_elements(text_pairs, analysis_id, design_client),
        start=1,
    ):
        _check_cancelled(session, analysis_id, run_id)
        if batch:
            session.add_all(batch)
            session.commit()
            element_count += len(batch)
        analysis.stats = {
            **(analysis.stats or {}),
            "elements": element_count,
        }
        progress = 85 + int(
            10 * min(batch_index, text_batches) / text_batches
        )
        _update(session, analysis, progress, "design")

    return element_count


def parse_structure(
    session: Session,
    analysis_id: uuid.UUID,
    scope: str = "all",
) -> Analysis:
    """按范围执行结构解析：all / requirements / design。"""
    if scope not in {"all", "requirements", "design"}:
        raise ValueError("scope 必须是 all、requirements 或 design")
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise ValueError("分析不存在")

    previous_stats = dict(analysis.stats or {})
    # 快照在清理前才生成；None 表示还没动过数据，被取消时不需要恢复
    previous_results: dict[str, list[dict[str, Any]]] | None = None
    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "parsing"
    analysis.error = None
    analysis.finished_at = None
    stats = dict(previous_stats)
    stats.pop("cancel_requested", None)
    stats["cancelled"] = False
    # parsing 标记"正在结构解析"，用于区分一致性分析运行中（两者 status 都是 running）
    stats["parsing"] = True
    run_id = uuid.uuid4().hex
    stats["parse_run_id"] = run_id
    analysis.stats = stats
    session.add(analysis)
    session.commit()

    try:
        _check_cancelled(session, analysis_id, run_id)
        # 源文档被删掉时先给出明确提示，别让 python-docx 抛英文的
        # “Package not found” 混进流水线错误里
        missing = _missing_documents(session, analysis_id)
        if missing:
            raise ValueError(
                f"源文档已丢失：{'、'.join(missing)}，请重新上传后再解析"
            )
        _update(session, analysis, 5, "clear")
        # 清理前先做快照：中途被取消时写回，页面继续展示原来的数据
        previous_results = _snapshot_parse_scope(session, analysis_id, scope)
        if scope == "requirements":
            _clear_requirement_results(session, analysis_id)
        elif scope == "design":
            _clear_design_results(session, analysis_id)
        else:
            _clear_results(session, analysis_id)

        _update(session, analysis, 20, "parse")
        requirement_blocks, design_blocks = _load_blocks(session, analysis)

        client = build_client(settings) if settings.llm_enabled else None
        design_client = (
            build_client(
                settings,
                timeout=min(settings.LLM_TIMEOUT, 30),
                max_retries=0,
            )
            if settings.llm_enabled
            else None
        )
        embedder = (
            build_embedding_client(settings)
            if settings.embedding_enabled
            else None
        )

        atom_count = 0
        if scope in {"all", "requirements"}:
            _update(session, analysis, 45, "units")
            units = _read_units(requirement_blocks, analysis_id)
            if units:
                batch_size = max(1, settings.EXTRACT_BATCH_SIZE * 2)
                for offset in range(0, len(units), batch_size):
                    _check_cancelled(session, analysis_id, run_id)
                    batch = units[offset : offset + batch_size]
                    session.add_all(batch)
                    session.commit()
                    atom_count += _atomize_units(
                        session,
                        batch,
                        atom_count,
                        client,
                        embedder,
                        run_id,
                    )
                    progress = 45 + int(
                        30
                        * min(offset + len(batch), len(units))
                        / len(units)
                    )
                    _update(session, analysis, progress, "atoms")

        _update(session, analysis, 80, "design")
        if scope in {"all", "design"}:
            _parse_design_batches(
                session,
                analysis,
                design_blocks,
                analysis_id,
                design_client,
                run_id,
            )

        _check_cancelled(session, analysis_id, run_id)
        _update(session, analysis, 95, "audit")
        decisions = _build_decisions(
            analysis_id,
            requirement_blocks,
            design_blocks,
            scope=scope,
        )
        session.add_all(decisions)
        session.commit()

        unit_count = len(
            session.exec(
                select(RequirementUnit.id).where(
                    RequirementUnit.analysis_id == analysis_id
                )
            ).all()
        )
        atom_count = len(
            session.exec(
                select(AtomicRequirement.id).where(
                    AtomicRequirement.analysis_id == analysis_id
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
        requirements_parsed = scope in {"all", "requirements"} or bool(
            previous_stats.get("requirements_parsed")
            or previous_stats.get("structure_parsed")
        )
        design_parsed = scope in {"all", "design"} or bool(
            previous_stats.get("design_parsed")
            or previous_stats.get("structure_parsed")
        )

        analysis.stats = {
            **(analysis.stats or {}),
            "structure_parsed": bool(requirements_parsed and design_parsed),
            "requirements_parsed": requirements_parsed,
            "design_parsed": design_parsed,
            "units": unit_count,
            "elements": element_count,
            "atoms": atom_count,
            "findings": 0,
            "dirty": False,
            "parsing": False,
            "parsed_at": datetime.now(UTC).isoformat(),
        }
        analysis.progress = 100
        analysis.stage = "parsed"
        analysis.status = "parsed"
        analysis.finished_at = datetime.now(UTC)
        session.add(analysis)
        session.commit()
        session.refresh(analysis)
        return analysis
    except AnalysisCancelled:
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            current = dict(analysis.stats or {})
            if current.get("parse_run_id") not in (None, run_id):
                return analysis
            if previous_results is not None:
                _restore_parse_scope(session, analysis_id, scope, previous_results)
                analysis = session.get(Analysis, analysis_id)
            analysis.stats = {
                **previous_stats,
                "parsing": False,
                "cancelled": True,
                "cancel_requested": False,
            }
            analysis.status = "cancelled"
            analysis.stage = "cancelled"
            analysis.error = (
                "已停止解析，已恢复上一次解析结果"
                if previous_results is not None
                else "已停止解析"
            )
            analysis.finished_at = datetime.now(UTC)
            session.add(analysis)
            session.commit()
            session.refresh(analysis)
            return analysis
        raise
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            current = dict(analysis.stats or {})
            if current.get("parse_run_id") in (None, run_id):
                # 解析失败：和停止一样把数据恢复成解析前的样子，
                # 否则旧结果被清空后就再也找不回来了
                if previous_results is not None:
                    _restore_parse_scope(session, analysis_id, scope, previous_results)
                    analysis = session.get(Analysis, analysis_id)
                failed_stats = dict(previous_stats)
                failed_stats["parsing"] = False
                failed_stats["cancel_requested"] = False
                failed_stats["cancelled"] = False
                failed_stats["failed"] = True
                analysis.stats = failed_stats
                analysis.status = "failed"
                analysis.stage = "failed"
                analysis.error = str(exc)[:2000]
                analysis.finished_at = datetime.now(UTC)
                session.add(analysis)
                session.commit()
        raise


def validate_run_ready(
    session: Session,
    analysis_id: uuid.UUID,
) -> tuple[list[uuid.UUID], list[uuid.UUID], list[uuid.UUID]]:
    """运行一致性前确认结构数据齐全，不自动补解析。"""
    unit_ids = list(
        session.exec(
            select(RequirementUnit.id)
            .where(RequirementUnit.analysis_id == analysis_id)
            .order_by(RequirementUnit.order_index)
        ).all()
    )
    if not unit_ids:
        raise ValueError("需求单元为空，请先在需求页解析")
    atom_ids = list(
        session.exec(
            select(AtomicRequirement.id)
            .where(AtomicRequirement.analysis_id == analysis_id)
            .order_by(AtomicRequirement.order_index)
        ).all()
    )
    if not atom_ids:
        raise ValueError("需求原子为空，请重新解析需求")
    element_ids = list(
        session.exec(
            select(DesignElement.id)
            .where(DesignElement.analysis_id == analysis_id)
            .order_by(DesignElement.order_index)
        ).all()
    )
    if not element_ids:
        raise ValueError("设计要素为空，请先在设计页解析")
    return unit_ids, atom_ids, element_ids


def run_pipeline(session: Session, analysis_id: uuid.UUID) -> Analysis:
    """同步执行规则流水线，期间持续写进度。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise ValueError("分析不存在")
    unit_ids, atom_ids, element_ids = validate_run_ready(
        session,
        analysis_id,
    )
    snapshot = {
        "unit_ids": [str(value) for value in unit_ids],
        "atom_ids": [str(value) for value in atom_ids],
        "element_ids": [str(value) for value in element_ids],
    }

    run_id = uuid.uuid4().hex
    stats = dict(analysis.stats or {})
    stats["run_id"] = run_id
    stats["cancel_requested"] = False
    stats["cancelled"] = False
    stats["parsing"] = False
    analysis.stats = stats
    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    analysis.finished_at = None
    session.add(analysis)
    session.commit()

    # 先把上一次的结果读成快照：中途被停止时写回，页面继续展示原来的数据
    previous_results = _snapshot_consistency_results(session, analysis_id)

    try:
        missing = _missing_documents(session, analysis_id)
        if missing:
            raise ValueError(
                f"源文档已丢失：{'、'.join(missing)}，请重新上传后再解析"
            )
        _update(session, analysis, 5, "clear")
        _check_run_cancelled(session, analysis_id, run_id)
        _clear_consistency_results(session, analysis_id)

        _update(session, analysis, 15, "parse")
        _check_run_cancelled(session, analysis_id, run_id)
        requirement_blocks, design_blocks = _load_blocks(session, analysis)

        _update(session, analysis, 35, "load_units")
        _check_run_cancelled(session, analysis_id, run_id)
        units = list(
            session.exec(
                select(RequirementUnit)
                .where(RequirementUnit.analysis_id == analysis_id)
                .order_by(RequirementUnit.order_index)
            ).all()
        )

        _update(session, analysis, 55, "load_design")
        _check_run_cancelled(session, analysis_id, run_id)
        elements = list(
            session.exec(
                select(DesignElement)
                .where(DesignElement.analysis_id == analysis_id)
                .order_by(DesignElement.order_index)
            ).all()
        )

        semantic_stats: dict = {"enabled": False}
        semantic_enabled = (analysis.config or {}).get("semantic", True)
        if semantic_enabled and settings.llm_enabled:
            _update(session, analysis, 60, "semantic")
            semantic_stats = _run_semantic_stage(
                session,
                analysis,
                units,
                elements,
                run_id=run_id,
            )

        _update(session, analysis, 65, "audit")
        _check_run_cancelled(session, analysis_id, run_id)
        decisions = _build_decisions(
            analysis_id,
            requirement_blocks,
            design_blocks,
        )
        session.add_all(decisions)
        session.commit()

        _update(session, analysis, 75, "rules")
        _check_run_cancelled(session, analysis_id, run_id)
        headings = _read_headings(requirement_blocks)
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
        _check_run_cancelled(session, analysis_id, run_id)

        findings_by_code_source = list(
            session.exec(
                select(Finding).where(Finding.analysis_id == analysis_id)
            ).all()
        )
        findings_by_code = Counter(
            item.code for item in findings_by_code_source
        )
        findings_by_severity = Counter(
            item.severity for item in findings_by_code_source
        )
        atom_count = len(
            session.exec(
                select(AtomicRequirement.id).where(
                    AtomicRequirement.analysis_id == analysis_id
                )
            ).all()
        )
        analysis.stats = {
            **(analysis.stats or {}),
            "units": len(units),
            "elements": len(elements),
            "findings": len(findings_by_code_source),
            "atoms": atom_count,
            "structure_parsed": True,
            "parsing": False,
            "dirty": False,
            "findings_by_code": dict(findings_by_code),
            "findings_by_severity": dict(findings_by_severity),
            "semantic": semantic_stats,
            "run_snapshot": snapshot,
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
    except AnalysisCancelled:
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is None:
            raise
        stats = dict(analysis.stats or {})
        if stats.get("run_id") not in (None, run_id):
            # 已被新一轮运行接管，交给新一轮处理
            return analysis
        _restore_consistency_results(session, analysis_id, previous_results)
        stats = dict(analysis.stats or {})
        stats["cancelled"] = True
        stats["cancel_requested"] = False
        stats["parsing"] = False
        analysis.stats = stats
        analysis.status = "cancelled"
        analysis.stage = "cancelled"
        analysis.error = "用户已停止分析，已恢复上一次的结果"
        analysis.finished_at = datetime.now(UTC)
        session.add(analysis)
        session.commit()
        session.refresh(analysis)
        return analysis
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            stats = dict(analysis.stats or {})
            if stats.get("run_id") in (None, run_id):
                # 分析失败：把上一次的问题与映射写回，避免清空后找不回
                _restore_consistency_results(session, analysis_id, previous_results)
                analysis = session.get(Analysis, analysis_id)
                stats = dict(analysis.stats or {})
                stats["cancelled"] = False
                stats["cancel_requested"] = False
                stats["parsing"] = False
                stats["failed"] = True
                analysis.stats = stats
                analysis.status = "failed"
                analysis.stage = "failed"
                analysis.error = str(exc)[:2000]
                analysis.finished_at = datetime.now(UTC)
                session.add(analysis)
                session.commit()
        raise


def run_pipeline_task(analysis_id: uuid.UUID, bind=None) -> None:
    """BackgroundTasks 入口：使用独立数据库会话。"""
    with Session(bind or engine) as session:
        run_pipeline(session, analysis_id)


def rerun_pipeline_task(analysis_id: uuid.UUID, bind=None) -> None:
    """复检入口：先解析新分析，再运行一致性。"""
    with Session(bind or engine) as session:
        parse_structure(session, analysis_id)
        run_pipeline(session, analysis_id)


def parse_structure_task(
    analysis_id: uuid.UUID,
    scope: str = "all",
    bind=None,
) -> None:
    """BackgroundTasks 入口：使用独立数据库会话执行结构解析。"""
    with Session(bind or engine) as session:
        parse_structure(session, analysis_id, scope)
