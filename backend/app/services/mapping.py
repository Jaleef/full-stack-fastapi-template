"""原子需求与设计要素的裁决、校验、反向判定与聚合。"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from app.domain import Candidate, Dimension, Relation, Severity
from app.models import (
    AtomicRequirement,
    AtomMapping,
    DesignElement,
    Finding,
    RequirementUnit,
)
from app.services.llm import LLMClient
from app.services.prompts import (
    REVERSE_VERDICTS,
    build_mapping_judge_messages,
    build_reverse_judge_messages,
)
from app.services.retrieval import BM25FieldIndex, CandidateRetriever


class EvidenceModel(BaseModel):
    """判定所引用的双侧原文片段。"""

    atom: str = ""
    element: str = ""


def build_candidates(
    retriever: CandidateRetriever,
    analysis_id: uuid.UUID,
    atoms: Sequence[AtomicRequirement],
    k: int = 8,
) -> dict[uuid.UUID, list[Candidate]]:
    """为每个原子构造 top-K 设计要素候选。"""
    return {
        atom.id: retriever.for_atom(analysis_id, atom, k=k)
        for atom in atoms
    }


class LinkVerdict(BaseModel):
    """原子与某个候选要素之间的一条判定。"""

    element: str
    relation: str
    confidence: float
    cross_domain: bool = False
    evidence: EvidenceModel = Field(default_factory=EvidenceModel)
    rationale: str = ""


class AtomVerdict(BaseModel):
    """一个原子需求的全部判定结果。"""

    atom: str
    links: list[LinkVerdict] = Field(default_factory=list)
    unmatched: bool = False
    conflicts: list[dict[str, Any]] = Field(default_factory=list)


def judge_atom(
    client: LLMClient,
    atom_text: str,
    context: str,
    candidates: list[Candidate],
) -> AtomVerdict:
    """让模型针对候选要素裁决一个原子需求。"""
    selected = candidates[:8]
    if not selected:
        return AtomVerdict(atom=atom_text, unmatched=True)

    payload = {
        "atom": atom_text,
        "context": context,
        "candidates": [
            {
                "element": candidate.element_key,
                "name": candidate.name or candidate.element_key,
                "kind": candidate.kind,
                "text": candidate.text,
            }
            for candidate in selected
        ],
    }
    messages = build_mapping_judge_messages(payload)
    response = client.chat_json(
        messages[0]["content"],
        messages[1]["content"],
    )

    allowed = {candidate.element_key for candidate in selected}
    allowed_relations = {relation.value for relation in Relation}
    links: list[LinkVerdict] = []
    seen: set[str] = set()

    raw_verdicts = response.get("verdicts")
    if isinstance(raw_verdicts, list):
        for item in raw_verdicts:
            if not isinstance(item, dict):
                continue
            element = str(item.get("element") or "").strip()
            if element not in allowed or element in seen:
                continue

            relation = str(item.get("relation") or "").strip().lower()
            if relation not in allowed_relations:
                continue

            confidence = item.get("confidence")
            try:
                confidence = max(0.0, min(1.0, float(confidence or 0.0)))
            except (TypeError, ValueError):
                confidence = 0.0

            evidence = item.get("evidence")
            if not isinstance(evidence, dict):
                evidence = {}

            links.append(
                LinkVerdict(
                    element=element,
                    relation=relation,
                    confidence=confidence,
                    evidence=EvidenceModel(
                        atom=str(evidence.get("atom") or ""),
                        element=str(evidence.get("element") or ""),
                    ),
                    rationale=str(item.get("rationale") or "").strip(),
                )
            )
            seen.add(element)
            if len(links) >= 3:
                break

    unmatched = bool(response.get("unmatched")) and not links
    return AtomVerdict(
        atom=atom_text,
        links=links,
        unmatched=unmatched,
    )


def validate_refs(
    verdict: AtomVerdict,
    candidates: list[Candidate],
) -> AtomVerdict:
    """丢弃引用了候选集之外要素的判定。"""
    allowed = {candidate.element_key for candidate in candidates}
    verdict.links = [
        link for link in verdict.links if link.element in allowed
    ]
    if not verdict.links:
        verdict.unmatched = True
    return verdict


def _normalize_evidence(text: str) -> str:
    """NFKC 规范化并去掉空白，用于逐字比对。"""
    return re.sub(
        r"\s+",
        "",
        unicodedata.normalize("NFKC", text or ""),
    )


def validate_evidence(
    verdict: AtomVerdict,
    atom_text: str,
    element_texts: dict[str, str],
) -> AtomVerdict:
    """校验证据是否为两侧原文的逐字片段。"""
    atom_normalized = _normalize_evidence(atom_text)

    for link in verdict.links:
        atom_quote = _normalize_evidence(link.evidence.atom)
        element_quote = _normalize_evidence(link.evidence.element)
        element_text = _normalize_evidence(
            element_texts.get(link.element, "")
        )

        valid = (
            len(atom_quote) >= 8
            and len(element_quote) >= 8
            and atom_quote in atom_normalized
            and bool(element_text)
            and element_quote in element_text
        )
        if valid:
            continue

        link.relation = Relation.UNCERTAIN.value
        link.confidence = min(link.confidence, 0.3)
        suffix = "证据不可校验，降级为 uncertain"
        link.rationale = (
            f"{link.rationale}；{suffix}"
            if link.rationale
            else suffix
        )

    return verdict


CROSS_DOMAIN_CONFIDENCE_THRESHOLD = 0.7


def apply_cross_domain_guard(
    verdict: AtomVerdict,
    atom_domain: str,
    element_domains: dict[str, str],
) -> AtomVerdict:
    """把没有理由的跨域 satisfy 降级为 partial。"""
    for link in verdict.links:
        element_domain = element_domains.get(link.element, "") or ""
        cross_domain = bool(
            atom_domain
            and element_domain
            and atom_domain != element_domain
        )
        link.cross_domain = cross_domain

        if not cross_domain or link.relation != Relation.SATISFY.value:
            continue

        if (
            not link.rationale.strip()
            or link.confidence < CROSS_DOMAIN_CONFIDENCE_THRESHOLD
        ):
            link.relation = Relation.PARTIAL.value
            link.confidence = min(link.confidence, 0.5)
            suffix = "跨域且缺少充分理由，降级为 partial"
            link.rationale = (
                f"{link.rationale}；{suffix}"
                if link.rationale
                else suffix
            )

    return verdict


METRIC_RE = re.compile(
    r"(?P<op>≤|<=|不超过|不大于|小于|低于|<)?\s*"
    r"(?P<value>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>ms|毫秒|s|秒|min|分钟|%)",
    re.IGNORECASE,
)
PROTOCOL_RE = re.compile(
    r"(?<![A-Za-z])(HTTPS|HTTP|TCP|UDP|MQTT|WebSocket|WSS|WS|FTP|SFTP|SSH|gRPC)(?![A-Za-z])",
    re.IGNORECASE,
)
PLACEHOLDER_RE = re.compile(
    r"(XX|xx|待定|待补充|待确认|TBD|TODO|占位|未知)",
    re.IGNORECASE,
)


def _time_metrics(text: str) -> list[tuple[float, bool]]:
    """提取时间指标，返回 (秒, 是否上限)。"""
    metrics: list[tuple[float, bool]] = []
    for match in METRIC_RE.finditer(text or ""):
        unit = match.group("unit").lower()
        value = float(match.group("value"))
        if unit in ("ms", "毫秒"):
            value /= 1000
        elif unit in ("min", "分钟"):
            value *= 60
        elif unit == "%":
            continue
        else:
            pass
        tail = text[match.end() : match.end() + 4]
        is_cap = bool(match.group("op")) or "以内" in tail
        metrics.append((value, is_cap))
    return metrics


def apply_numeric_override(
    verdict: AtomVerdict,
    atom_text: str,
    element_text: str,
) -> AtomVerdict:
    """指标更差或缺失时用规则覆盖模型结论。"""
    atom_metrics = _time_metrics(atom_text)
    element_metrics = _time_metrics(element_text)
    if not atom_metrics or not element_metrics:
        return verdict

    atom_limit = min(value for value, _is_cap in atom_metrics)
    element_value = max(value for value, _is_cap in element_metrics)
    if element_value <= atom_limit:
        return verdict

    for link in verdict.links:
        link.relation = Relation.CONTRADICT.value
        link.confidence = 1.0
        suffix = (
            f"设计指标 {element_value:g}s 劣于需求上限 {atom_limit:g}s，"
            "规则覆盖为 contradict"
        )
        link.rationale = (
            f"{link.rationale}；{suffix}"
            if link.rationale
            else suffix
        )
    return verdict


def apply_protocol_override(
    verdict: AtomVerdict,
    atom_text: str,
    element_text: str,
) -> AtomVerdict:
    """协议不兼容时用规则覆盖模型结论。"""
    atom_protocols = {
        match.group(1).upper()
        for match in PROTOCOL_RE.finditer(atom_text or "")
    }
    element_protocols = {
        match.group(1).upper()
        for match in PROTOCOL_RE.finditer(element_text or "")
    }
    if not atom_protocols or not element_protocols:
        return verdict
    if atom_protocols & element_protocols:
        return verdict

    for link in verdict.links:
        link.relation = Relation.CONTRADICT.value
        link.confidence = 1.0
        suffix = (
            f"协议不兼容：需求 {sorted(atom_protocols)}，"
            f"设计 {sorted(element_protocols)}"
        )
        link.rationale = (
            f"{link.rationale}；{suffix}"
            if link.rationale
            else suffix
        )
    return verdict


def apply_placeholder_override(
    verdict: AtomVerdict,
    atom_text: str,
    element_text: str,
) -> AtomVerdict:
    """设计只写占位符时压低判定等级。"""
    _ = atom_text
    if not PLACEHOLDER_RE.search(element_text or ""):
        return verdict

    for link in verdict.links:
        if link.relation == Relation.SATISFY.value:
            link.relation = Relation.PARTIAL.value
            link.confidence = min(link.confidence, 0.3)
            suffix = "设计字段仍是占位符，降级为 partial"
            link.rationale = (
                f"{link.rationale}；{suffix}"
                if link.rationale
                else suffix
            )
    return verdict


def finalize_links(verdict: AtomVerdict) -> AtomVerdict:
    """去重并限制单原子最多三条边。"""
    best: dict[str, LinkVerdict] = {}
    for link in verdict.links:
        current = best.get(link.element)
        if current is None or link.confidence > current.confidence:
            best[link.element] = link

    verdict.links = sorted(
        best.values(),
        key=lambda link: (-link.confidence, link.element),
    )[:3]
    if not verdict.links:
        verdict.unmatched = True
    return verdict


class ReverseVerdict(BaseModel):
    """一个无入边设计要素的反向判定结果。"""

    element_key: str
    verdict: str
    atom_ref: str | None = None
    relation: str | None = None
    evidence: dict[str, str] = Field(default_factory=dict)


def judge_orphan_element(
    client: LLMClient,
    element: DesignElement,
    units: list[RequirementUnit],
) -> ReverseVerdict:
    """判断无入边要素是否有需求依据或属于公共能力。"""
    if not units:
        return ReverseVerdict(
            element_key=element.element_key,
            verdict="no_basis",
            evidence={"rationale": "没有需求单元可比较"},
        )

    if len(units) <= 8:
        selected = units
    else:
        index = BM25FieldIndex(
            [
                {
                    "name": f"{unit.title or ''} {unit.description or ''} {unit.raw_text}",
                }
                for unit in units
            ]
        )
        query = f"{element.name} {element.description or ''}"
        selected = [
            units[position]
            for position, _score in index.search(query, k=8)
        ]

    payload = {
        "element": {
            "element_key": element.element_key,
            "kind": element.kind,
            "name": element.name,
            "code": element.code,
            "description": element.description,
            "raw_text": element.raw_text,
        },
        "units": [
            {
                "external_id": unit.external_id,
                "title": unit.title,
                "description": unit.description,
                "raw_text": unit.raw_text,
            }
            for unit in selected
        ],
    }
    messages = build_reverse_judge_messages(payload)
    response = client.chat_json(
        messages[0]["content"],
        messages[1]["content"],
    )

    verdict = str(response.get("verdict") or "").strip().lower()
    if verdict not in REVERSE_VERDICTS:
        verdict = "no_basis"

    atom_ref = response.get("atom_ref")
    relation = response.get("relation")
    if verdict != "has_basis":
        atom_ref = None
        relation = None
    else:
        atom_ref = str(atom_ref).strip() if atom_ref else None
        relation = str(relation or "").strip().lower()
        if relation not in {item.value for item in Relation}:
            relation = None

    evidence = response.get("evidence")
    if not isinstance(evidence, dict):
        evidence = {}
    evidence = {
        str(key): str(value)
        for key, value in evidence.items()
        if value is not None
    }
    rationale = response.get("rationale")
    if rationale:
        evidence.setdefault("rationale", str(rationale))

    return ReverseVerdict(
        element_key=element.element_key,
        verdict=verdict,
        atom_ref=atom_ref,
        relation=relation,
        evidence=evidence,
    )


class Coverage(BaseModel):
    """概览页展示的覆盖率指标。"""

    atom_count: int = 0
    covered_atoms: int = 0
    atom_coverage: float = 0.0
    element_count: int = 0
    supported_elements: int = 0
    element_support: float = 0.0


COVERED_RELATIONS = {
    Relation.SATISFY.value,
    Relation.PARTIAL.value,
}


def compute_coverage(
    atoms: Sequence[Any],
    elements: Sequence[Any],
    links: Sequence[Any],
) -> Coverage:
    """计算原子覆盖率与要素支持率；共享原子按 id 只计一次。"""
    unique_atoms = {
        atom.id: atom
        for atom in atoms
        if getattr(atom, "id", None) is not None
    }
    unique_elements = {
        element.id: element
        for element in elements
        if getattr(element, "id", None) is not None
    }

    covered_atoms = {
        link.atom_id
        for link in links
        if link.relation in COVERED_RELATIONS
    }
    supported_elements = {
        link.element_id
        for link in links
        if link.relation in COVERED_RELATIONS
    }

    atom_count = len(unique_atoms)
    element_count = len(unique_elements)
    covered_count = len(covered_atoms & set(unique_atoms))
    supported_count = len(supported_elements & set(unique_elements))

    return Coverage(
        atom_count=atom_count,
        covered_atoms=covered_count,
        atom_coverage=round(covered_count / atom_count, 4) if atom_count else 0.0,
        element_count=element_count,
        supported_elements=supported_count,
        element_support=(
            round(supported_count / element_count, 4)
            if element_count
            else 0.0
        ),
    )


def collect_findings(
    analysis_id: Any,
    atoms: Sequence[Any],
    elements: Sequence[Any],
    links: Sequence[Any],
) -> list[Finding]:
    """根据判定结果生成语义类问题。"""
    _ = elements
    covered_atoms = {
        link.atom_id
        for link in links
        if link.relation in COVERED_RELATIONS
    }
    unique_atoms = {
        atom.id: atom
        for atom in atoms
        if getattr(atom, "id", None) is not None
    }

    findings: list[Finding] = []
    for atom_id, atom in unique_atoms.items():
        if atom_id in covered_atoms:
            continue
        findings.append(
            Finding(
                analysis_id=analysis_id,
                code="SEM-UNCOVERED",
                dimension=Dimension.COMPLETENESS.value,
                severity=Severity.MAJOR.value,
                title=f"需求未被设计覆盖：{atom.text[:50]}",
                detail=f"原子需求“{atom.text}”没有任何 satisfy/partial 映射。",
                atom_refs=[str(atom_id)],
                source="rule",
            )
        )

    for link in links:
        if link.relation != Relation.CONTRADICT.value:
            continue
        findings.append(
            Finding(
                analysis_id=analysis_id,
                code="SEM-CONTRADICT",
                dimension=Dimension.SEMANTIC.value,
                severity=Severity.BLOCKER.value,
                title="需求与设计冲突",
                detail=f"原子 {link.atom_id} 与设计要素 {link.element_id} 冲突。",
                atom_refs=[str(link.atom_id)],
                element_refs=[str(link.element_id)],
                source="llm",
                confidence=link.confidence,
            )
        )

    return findings


def pending_reviews(links: Sequence[AtomMapping]) -> list[AtomMapping]:
    """返回需要人工复核的映射。"""
    return [
        link
        for link in links
        if link.review_status == "open"
    ]
