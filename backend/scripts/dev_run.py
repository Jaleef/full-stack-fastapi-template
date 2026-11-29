"""无头开发运行脚本：两份 docx → 规则问题摘要。
用法：
    cd backend
    uv run python scripts/dev_run.py
    uv run python scripts/dev_run.py --min-findings 7

说明：
- 读取 .env 的 REQUIREMENT_PAGE_* / DESIGN_PAGE_*；
- 解析需求表为 RequirementUnit；
- 规则抽取设计要素；
- 执行 F1–F4 确定性规则；
- 输出问题统计与 backend/artifacts/dev_run_findings.json；
- 不调用 LLM，不做语义映射。
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime

from app.core.config import BACKEND_DIR, settings
from app.domain import BlockKind, DesignKind, Heading
from app.models import DesignElement, RequirementUnit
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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

REQUIREMENTS = BACKEND_DIR / "samples" / "requirements.docx"
DESIGN = BACKEND_DIR / "samples" / "design.docx"
ARTIFACT = BACKEND_DIR / "artifacts" / "dev_run_findings.json"


def _read_requirement_units(blocks) -> list[RequirementUnit]:
    """从需求表抽取需求单元。"""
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
                analysis_id=uuid.uuid4(),
                unit_key=f"req:{section.number}:{block.index}",
                external_id=external_id or None,
                parent_external_id=parent_id or None,
                title=section.title,
                description=description,
                raw_text=description,
                section_no=section.number or None,
                order_index=block.index,
            )
        )
    return units


def _read_headings(pairs) -> list[Heading]:
    """从章节信息构造标题列表。"""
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


def _read_design_elements(blocks) -> list[DesignElement]:
    """规则抽取设计要素。"""
    analysis_id = uuid.uuid4()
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


def _finding_brief(finding: FindingDraft) -> dict:
    """序列化一条问题。"""
    return {
        "code": finding.code,
        "dimension": finding.dimension.value,
        "severity": finding.severity.value,
        "title": finding.title,
        "detail": finding.detail,
        "unit_refs": finding.unit_refs,
        "atom_refs": finding.atom_refs,
        "element_refs": finding.element_refs,
    }


def main() -> int:
    """执行无头规则检查。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-findings", type=int, default=7)
    args = parser.parse_args()

    if not REQUIREMENTS.exists() or not DESIGN.exists():
        raise SystemExit("需求或设计 docx 不存在")

    requirement_blocks = list(
        iter_blocks(
            REQUIREMENTS,
            page_start=settings.REQUIREMENT_PAGE_START,
            page_end=settings.REQUIREMENT_PAGE_END or None,
        )
    )
    design_blocks = list(
        iter_blocks(
            DESIGN,
            page_start=settings.DESIGN_PAGE_START,
            page_end=settings.DESIGN_PAGE_END or None,
        )
    )

    units = _read_requirement_units(requirement_blocks)
    headings = _read_headings(
        list(assign_sections(requirement_blocks))
    )
    elements = _read_design_elements(design_blocks)

    register_builtin_rules()
    context = RuleContext(
        units=units,
        elements=elements,
        headings=headings,
    )
    findings = run_rules(context)

    by_code = Counter(finding.code for finding in findings)
    by_severity = Counter(finding.severity.value for finding in findings)
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "page_ranges": {
            "requirements": [
                settings.REQUIREMENT_PAGE_START,
                settings.REQUIREMENT_PAGE_END or None,
            ],
            "design": [
                settings.DESIGN_PAGE_START,
                settings.DESIGN_PAGE_END or None,
            ],
        },
        "requirement_units": len(units),
        "design_elements": len(elements),
        "headings": len(headings),
        "finding_count": len(findings),
        "by_code": dict(by_code),
        "by_severity": dict(by_severity),
        "note": (
            "需求页范围不是全量，RQ-PARENT-MISSING 可能是截断造成"
            if settings.REQUIREMENT_PAGE_END
            else ""
        ),
        "findings": [_finding_brief(item) for item in findings],
    }
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"需求单元：{len(units)}")
    print(f"设计要素：{len(elements)}")
    print(f"标题：{len(headings)}")
    print(f"问题总数：{len(findings)}")
    print("按 code：")
    for code, count in by_code.most_common():
        print(f"  {code}: {count}")
    print("按严重度：")
    for severity, count in by_severity.most_common():
        print(f"  {severity}: {count}")
    print(f"结果文件：{ARTIFACT}")
    if settings.REQUIREMENT_PAGE_END:
        print("注意：需求页范围不是全量，RQ-PARENT-MISSING 可能是截断造成")

    if len(findings) < args.min_findings:
        print(f"未达到最少问题数 {args.min_findings}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
