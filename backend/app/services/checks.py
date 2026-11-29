"""确定性一致性规则。"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.domain import DesignKind, Dimension, Heading, Severity
from app.models import AnalysisDocument, DesignElement, RequirementUnit


@dataclass(slots=True)
class RuleContext:
    """规则执行所需的文档对象。"""

    units: list[RequirementUnit] = field(default_factory=list)
    elements: list[DesignElement] = field(default_factory=list)
    headings: list[Heading] = field(default_factory=list)
    documents: list[AnalysisDocument] = field(default_factory=list)
    required_data_tables: list[str] = field(default_factory=list)


@dataclass(slots=True)
class FindingDraft:
    """规则产出的问题草稿，落库前尚未绑定 analysis_id。"""

    code: str
    dimension: Dimension
    severity: Severity
    title: str
    detail: str = ""
    unit_refs: list[str] = field(default_factory=list)
    atom_refs: list[str] = field(default_factory=list)
    element_refs: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    suggestion: str | None = None
    confidence: float | None = None
    source: str = "rule"
    fingerprint: str = ""


@dataclass(slots=True)
class Rule:
    """一条确定性规则。"""

    code: str
    dimension: Dimension
    severity: Severity
    func: Callable[[Any], list[FindingDraft]]


RULES: list[Rule] = []


def _norm(text: str) -> str:
    """去掉空白，便于表题与名称比较。"""
    return re.sub(r"\s+", "", text or "")


def register_rule(
    code: str,
    dimension: Dimension,
    severity: Severity,
) -> Callable[[Callable[[Any], list[FindingDraft]]], Callable[[Any], list[FindingDraft]]]:
    """注册一条规则，供 run_rules 统一执行。"""

    def decorator(
        func: Callable[[Any], list[FindingDraft]],
    ) -> Callable[[Any], list[FindingDraft]]:
        RULES.append(
            Rule(
                code=code,
                dimension=dimension,
                severity=severity,
                func=func,
            )
        )
        return func

    return decorator


def make_fingerprint(finding: FindingDraft) -> str:
    """生成与规则执行顺序无关的问题指纹。"""
    payload = {
        "code": finding.code,
        "dimension": finding.dimension.value,
        "unit_refs": sorted(set(finding.unit_refs)),
        "atom_refs": sorted(set(finding.atom_refs)),
        "element_refs": sorted(set(finding.element_refs)),
    }
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def run_rules(context: Any) -> list[FindingDraft]:
    """执行全部规则，并按 fingerprint 聚合重复问题。"""
    findings: list[FindingDraft] = []
    by_fingerprint: dict[str, FindingDraft] = {}

    for rule in RULES:
        for finding in rule.func(context):
            fingerprint = finding.fingerprint or make_fingerprint(finding)
            finding.fingerprint = fingerprint

            existing = by_fingerprint.get(fingerprint)
            if existing is None:
                by_fingerprint[fingerprint] = finding
                findings.append(finding)
                continue

            existing.unit_refs = sorted(
                set(existing.unit_refs) | set(finding.unit_refs)
            )
            existing.atom_refs = sorted(
                set(existing.atom_refs) | set(finding.atom_refs)
            )
            existing.element_refs = sorted(
                set(existing.element_refs) | set(finding.element_refs)
            )
            existing.evidence.extend(finding.evidence)

    return findings


def check_unit_id_duplicates(context: Any) -> list[FindingDraft]:
    """检查需求编号重复。"""
    units = getattr(context, "units", [])
    by_external: dict[str, list[RequirementUnit]] = {}
    for unit in units:
        if unit.external_id:
            by_external.setdefault(unit.external_id, []).append(unit)

    findings: list[FindingDraft] = []
    for external_id, group in by_external.items():
        if len(group) < 2:
            continue
        findings.append(
            FindingDraft(
                code="RQ-ID-DUPLICATE",
                dimension=Dimension.TRACEABILITY,
                severity=Severity.MAJOR,
                title=f"需求编号重复：{external_id}",
                detail=f"编号 {external_id} 被 {len(group)} 个需求单元使用。",
                unit_refs=[unit.unit_key for unit in group],
                evidence=[
                    {
                        "unit_key": unit.unit_key,
                        "external_id": external_id,
                        "section_no": unit.section_no,
                    }
                    for unit in group
                ],
            )
        )
    return findings


def check_parent_self(context: Any) -> list[FindingDraft]:
    """检查父需求编号指向自身。"""
    findings: list[FindingDraft] = []
    for unit in getattr(context, "units", []):
        if (
            unit.external_id
            and unit.parent_external_id
            and unit.external_id == unit.parent_external_id
        ):
            findings.append(
                FindingDraft(
                    code="RQ-PARENT-SELF",
                    dimension=Dimension.TRACEABILITY,
                    severity=Severity.MAJOR,
                    title=f"父需求指向自身：{unit.external_id}",
                    detail=f"需求 {unit.external_id} 的父需求编号与自身相同。",
                    unit_refs=[unit.external_id],
                    evidence=[
                        {
                            "unit_key": unit.unit_key,
                            "external_id": unit.external_id,
                            "parent_external_id": unit.parent_external_id,
                            "section_no": unit.section_no,
                        }
                    ],
                )
            )
    return findings


def check_parent_missing(context: Any) -> list[FindingDraft]:
    """检查父需求编号不存在。"""
    units = getattr(context, "units", [])
    known = {
        unit.external_id
        for unit in units
        if unit.external_id
    }
    findings: list[FindingDraft] = []
    for unit in units:
        parent = unit.parent_external_id
        if not parent or parent in known:
            continue
        findings.append(
            FindingDraft(
                code="RQ-PARENT-MISSING",
                dimension=Dimension.TRACEABILITY,
                severity=Severity.MAJOR,
                title=f"父需求不存在：{parent}",
                detail=f"需求 {unit.external_id or unit.unit_key} 引用了不存在的父需求 {parent}。",
                unit_refs=[unit.external_id or unit.unit_key],
                evidence=[
                    {
                        "unit_key": unit.unit_key,
                        "external_id": unit.external_id,
                        "parent_external_id": parent,
                        "section_no": unit.section_no,
                    }
                ],
            )
        )
    return findings


def check_parent_cross(context: Any) -> list[FindingDraft]:
    """检查父需求跨域或前向引用。"""
    units = getattr(context, "units", [])
    by_external = {
        unit.external_id: unit
        for unit in units
        if unit.external_id
    }
    findings: list[FindingDraft] = []

    for unit in units:
        parent_id = unit.parent_external_id
        if not parent_id or parent_id == unit.external_id:
            continue
        parent = by_external.get(parent_id)
        if parent is None:
            continue

        reasons: list[str] = []
        if (
            unit.domain
            and parent.domain
            and unit.domain != parent.domain
        ):
            reasons.append(f"跨域：{unit.domain} -> {parent.domain}")
        if parent.order_index > unit.order_index:
            reasons.append("父需求出现在子需求之后（前向引用）")
        if not reasons:
            continue

        findings.append(
            FindingDraft(
                code="RQ-PARENT-CROSS",
                dimension=Dimension.TRACEABILITY,
                severity=Severity.MINOR,
                title=f"父需求关系异常：{unit.external_id or unit.unit_key}",
                detail="；".join(reasons),
                unit_refs=[unit.external_id or unit.unit_key],
                evidence=[
                    {
                        "unit_key": unit.unit_key,
                        "external_id": unit.external_id,
                        "parent_external_id": parent_id,
                        "section_no": unit.section_no,
                    }
                ],
            )
        )
    return findings


def check_empty_sections(context: Any) -> list[FindingDraft]:
    """检查有标题但没有需求单元的章节。"""
    units = getattr(context, "units", [])
    headings = getattr(context, "headings", [])
    findings: list[FindingDraft] = []

    for heading in headings:
        if heading.level < 2:
            continue
        prefix = heading.number
        has_unit = any(
            unit.section_no
            and (
                unit.section_no == prefix
                or unit.section_no.startswith(f"{prefix}.")
            )
            for unit in units
        )
        if has_unit:
            continue
        findings.append(
            FindingDraft(
                code="RQ-SECTION-EMPTY",
                dimension=Dimension.COMPLETENESS,
                severity=Severity.MINOR,
                title=f"空章节：{heading.number} {heading.title}",
                detail="该章节有标题，但没有需求单元。",
                evidence=[
                    {
                        "section_no": heading.number,
                        "section_title": heading.title,
                    }
                ],
            )
        )

    return findings


def check_missing_fields(context: Any) -> list[FindingDraft]:
    """检查设计要素缺少关键字段。"""
    required: dict[str, tuple[str, ...]] = {
        DesignKind.MODULE.value: (
            "name",
            "description",
            "interface",
            "input",
            "output",
            "performance",
            "constraints",
        ),
        DesignKind.SUBMODULE.value: (
            "name",
            "description",
            "interface",
            "input",
            "output",
            "performance",
            "constraints",
        ),
        DesignKind.DATA_TABLE.value: ("fields",),
        DesignKind.CONSTRAINT.value: ("constraints",),
        DesignKind.PAGE.value: ("description",),
        DesignKind.INTERFACE.value: ("interface",),
        DesignKind.NFR.value: ("description",),
    }
    findings: list[FindingDraft] = []

    for element in getattr(context, "elements", []):
        fields = required.get(element.kind)
        if not fields:
            continue
        missing = [
            field
            for field in fields
            if not getattr(element, field, None)
        ]
        if not missing:
            continue
        findings.append(
            FindingDraft(
                code="DS-FIELD-MISSING",
                dimension=Dimension.COMPLETENESS,
                severity=Severity.MINOR,
                title=f"设计要素字段缺失：{element.code or element.name}",
                detail="缺少字段：" + "、".join(missing),
                element_refs=[element.element_key],
                evidence=[
                    {
                        "element_key": element.element_key,
                        "name": element.name,
                        "missing": missing,
                    }
                ],
            )
        )

    return findings


def check_element_code_duplicates(context: Any) -> list[FindingDraft]:
    """检查设计要素编号重复。"""
    by_code: dict[str, list[DesignElement]] = {}
    for element in getattr(context, "elements", []):
        if element.code:
            by_code.setdefault(element.code, []).append(element)

    findings: list[FindingDraft] = []
    for code, group in by_code.items():
        if len(group) < 2:
            continue
        findings.append(
            FindingDraft(
                code="DS-CODE-DUPLICATE",
                dimension=Dimension.TRACEABILITY,
                severity=Severity.MAJOR,
                title=f"设计要素编号重复：{code}",
                detail=f"编号 {code} 被 {len(group)} 个设计要素使用。",
                element_refs=[element.element_key for element in group],
                evidence=[
                    {
                        "element_key": element.element_key,
                        "name": element.name,
                        "section_no": element.section_no,
                    }
                    for element in group
                ],
            )
        )
    return findings


def check_caption_mismatch(context: Any) -> list[FindingDraft]:
    """检查表题与要素名称或描述不一致。"""
    findings: list[FindingDraft] = []
    for element in getattr(context, "elements", []):
        caption = (element.caption or "").strip()
        if not caption:
            continue
        core = re.sub(
            r"^表\s*[0-9]+(?:[.\-][0-9]+)*[.、\s]*",
            "",
            caption,
        ).strip()
        if not core:
            continue

        name = _norm(element.name)
        description = _norm(element.description or "")
        caption_norm = _norm(core)
        if (
            name
            and name not in caption_norm
            and caption_norm not in name
            and caption_norm not in description
        ):
            findings.append(
                FindingDraft(
                    code="DS-CAPTION-MISMATCH",
                    dimension=Dimension.COMPLETENESS,
                    severity=Severity.MINOR,
                    title=f"表题与要素不一致：{element.name}",
                    detail=f"表题“{caption}”与要素“{element.name}”不一致。",
                    element_refs=[element.element_key],
                    evidence=[
                        {
                            "element_key": element.element_key,
                            "caption": caption,
                            "name": element.name,
                        }
                    ],
                )
            )
    return findings


def check_version_refs(context: Any) -> list[FindingDraft]:
    """检查引用文档版本与实际版本不一致。"""
    version_re = re.compile(r"V(\d+(?:\.\d+)+)", re.IGNORECASE)
    documents = getattr(context, "documents", [])
    if not documents:
        return []

    text_items: list[str] = []
    for unit in getattr(context, "units", []):
        text_items.extend(
            value
            for value in (unit.raw_text, unit.description, unit.title)
            if value
        )
    for element in getattr(context, "elements", []):
        text_items.extend(
            value
            for value in (element.raw_text, element.description)
            if value
        )
    text = "\n".join(text_items)

    findings: list[FindingDraft] = []
    for document in documents:
        current = (document.version_hint or "").strip()
        if not current:
            continue
        current_key = current.lstrip("Vv")
        cited = {
            match.group(1)
            for match in version_re.finditer(text)
            if match.group(1) != current_key
        }
        for version in sorted(cited):
            findings.append(
                FindingDraft(
                    code="DOC-VERSION-MISMATCH",
                    dimension=Dimension.STRUCTURAL,
                    severity=Severity.MINOR,
                    title=f"版本引用不一致：{current} vs V{version}",
                    detail=f"当前文档版本为 {current}，正文仍引用 V{version}。",
                    evidence=[
                        {
                            "document": document.filename,
                            "current": current,
                            "cited": f"V{version}",
                        }
                    ],
                )
            )
    return findings


def check_constraints(context: Any) -> list[FindingDraft]:
    """检查技术选型或环境约束冲突。"""
    groups: dict[str, list[DesignElement]] = {}
    for element in getattr(context, "elements", []):
        if element.kind != DesignKind.CONSTRAINT.value:
            continue
        key = _norm(element.name)
        if key:
            groups.setdefault(key, []).append(element)

    findings: list[FindingDraft] = []
    for _key, group in groups.items():
        values = {
            _norm(element.constraints or "")
            for element in group
            if element.constraints
        }
        if len(values) < 2:
            continue
        findings.append(
            FindingDraft(
                code="DS-CONSTRAINT-CONFLICT",
                dimension=Dimension.STRUCTURAL,
                severity=Severity.MAJOR,
                title=f"约束冲突：{group[0].name}",
                detail="同一约束项存在不同取值：" + " / ".join(sorted(values)),
                element_refs=[element.element_key for element in group],
                evidence=[
                    {
                        "element_key": element.element_key,
                        "constraints": element.constraints,
                    }
                    for element in group
                ],
            )
        )
    return findings


def check_term_drift(context: Any) -> list[FindingDraft]:
    """检查同一实体使用了不同名称。"""
    findings: list[FindingDraft] = []

    by_code: dict[str, set[str]] = {}
    for element in getattr(context, "elements", []):
        if element.code:
            by_code.setdefault(element.code, set()).add(element.name)
    for code, names in by_code.items():
        if len(names) < 2:
            continue
        findings.append(
            FindingDraft(
                code="DS-TERM-DRIFT",
                dimension=Dimension.STRUCTURAL,
                severity=Severity.MINOR,
                title=f"设计术语漂移：{code}",
                detail="同一编号使用了不同名称：" + " / ".join(sorted(names)),
                evidence=[{"code": code, "names": sorted(names)}],
            )
        )

    by_unit: dict[str, set[str]] = {}
    for unit in getattr(context, "units", []):
        if unit.external_id and unit.title:
            by_unit.setdefault(unit.external_id, set()).add(unit.title)
    for external_id, titles in by_unit.items():
        if len(titles) < 2:
            continue
        findings.append(
            FindingDraft(
                code="DS-TERM-DRIFT",
                dimension=Dimension.STRUCTURAL,
                severity=Severity.MINOR,
                title=f"需求术语漂移：{external_id}",
                detail="同一需求编号使用了不同标题：" + " / ".join(sorted(titles)),
                evidence=[{"external_id": external_id, "titles": sorted(titles)}],
            )
        )

    return findings


def check_placeholders(context: Any) -> list[Any]:
    """检查文档中残留的 XX 占位符。"""
    ...


def check_perf_placeholder(context: Any) -> list[Any]:
    """检查设计性能字段仍为占位符。"""
    ...


def check_perf_mismatch(context: Any) -> list[Any]:
    """检查需求与设计的性能指标不一致。"""
    ...


def check_data_tables_missing(context: Any) -> list[FindingDraft]:
    """检查需求中的数据表在设计里缺失。"""
    required = getattr(context, "required_data_tables", [])
    if not required:
        return []

    design_names = [
        _norm(element.name)
        + _norm(element.description or "")
        + _norm(element.raw_text or "")
        for element in getattr(context, "elements", [])
        if element.kind == DesignKind.DATA_TABLE.value
    ]

    findings: list[FindingDraft] = []
    for table in required:
        key = _norm(table)
        if any(key and key in name for name in design_names):
            continue
        findings.append(
            FindingDraft(
                code="DS-DATA-TABLE-MISSING",
                dimension=Dimension.COMPLETENESS,
                severity=Severity.MAJOR,
                title=f"设计缺少数据表：{table}",
                detail=f"需求提到了数据表“{table}”，设计要素中未找到。",
                evidence=[{"required_table": table}],
            )
        )
    return findings


BUILTIN_RULES = (
    ("RQ-ID-DUPLICATE", Dimension.TRACEABILITY, Severity.MAJOR, check_unit_id_duplicates),
    ("RQ-PARENT-SELF", Dimension.TRACEABILITY, Severity.MAJOR, check_parent_self),
    ("RQ-PARENT-MISSING", Dimension.TRACEABILITY, Severity.MAJOR, check_parent_missing),
    ("RQ-PARENT-CROSS", Dimension.TRACEABILITY, Severity.MINOR, check_parent_cross),
    ("RQ-SECTION-EMPTY", Dimension.COMPLETENESS, Severity.MINOR, check_empty_sections),
    ("DS-FIELD-MISSING", Dimension.COMPLETENESS, Severity.MINOR, check_missing_fields),
    ("DS-CODE-DUPLICATE", Dimension.TRACEABILITY, Severity.MAJOR, check_element_code_duplicates),
    ("DS-CAPTION-MISMATCH", Dimension.COMPLETENESS, Severity.MINOR, check_caption_mismatch),
    ("DOC-VERSION-MISMATCH", Dimension.STRUCTURAL, Severity.MINOR, check_version_refs),
    ("DS-CONSTRAINT-CONFLICT", Dimension.STRUCTURAL, Severity.MAJOR, check_constraints),
    ("DS-DATA-TABLE-MISSING", Dimension.COMPLETENESS, Severity.MAJOR, check_data_tables_missing),
    ("DS-TERM-DRIFT", Dimension.STRUCTURAL, Severity.MINOR, check_term_drift),
)


def register_builtin_rules() -> None:
    """注册 F2 的编号/父级规则。"""
    existing = {rule.func for rule in RULES}
    for code, dimension, severity, func in BUILTIN_RULES:
        if func not in existing:
            RULES.append(
                Rule(
                    code=code,
                    dimension=dimension,
                    severity=severity,
                    func=func,
                )
            )


register_builtin_rules()
