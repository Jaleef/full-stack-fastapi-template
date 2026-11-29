"""确定性一致性规则。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.domain import Dimension, Severity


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


def check_unit_id_duplicates(context: Any) -> list[Any]:
    """检查需求编号重复。"""
    ...


def check_parent_self(context: Any) -> list[Any]:
    """检查父需求编号指向自身。"""
    ...


def check_parent_missing(context: Any) -> list[Any]:
    """检查父需求编号不存在。"""
    ...


def check_parent_cross(context: Any) -> list[Any]:
    """检查父需求跨域或前向引用。"""
    ...


def check_empty_sections(context: Any) -> list[Any]:
    """检查有标题但没有需求单元的章节。"""
    ...


def check_missing_fields(context: Any) -> list[Any]:
    """检查设计要素缺少关键字段。"""
    ...


def check_element_code_duplicates(context: Any) -> list[Any]:
    """检查设计要素编号重复。"""
    ...


def check_caption_mismatch(context: Any) -> list[Any]:
    """检查表题与要素名称或描述不一致。"""
    ...


def check_version_refs(context: Any) -> list[Any]:
    """检查引用文档版本与实际版本不一致。"""
    ...


def check_constraints(context: Any) -> list[Any]:
    """检查技术选型或环境约束冲突。"""
    ...


def check_term_drift(context: Any) -> list[Any]:
    """检查同一实体使用了不同名称。"""
    ...


def check_placeholders(context: Any) -> list[Any]:
    """检查文档中残留的 XX 占位符。"""
    ...


def check_perf_placeholder(context: Any) -> list[Any]:
    """检查设计性能字段仍为占位符。"""
    ...


def check_perf_mismatch(context: Any) -> list[Any]:
    """检查需求与设计的性能指标不一致。"""
    ...


def check_data_tables_missing(context: Any) -> list[Any]:
    """检查需求中的数据表在设计里缺失。"""
    ...
