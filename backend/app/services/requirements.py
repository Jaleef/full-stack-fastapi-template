"""需求文档抽取：块判定、原子拆分与语义合并。"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass

from pydantic import BaseModel
from sqlmodel import Session, select

from app.domain import CandidateBlock, DocRole
from app.models import (
    AtomicRequirement,
    AtomSource,
    ParseDecision,
    RequirementUnit,
)
from app.services.llm import EmbeddingClient, LLMClient
from app.services.prompts import (
    EQUIVALENCE_VERDICTS,
    REQUIREMENT_KINDS,
    REQUIREMENT_VERDICTS,
    build_atomize_messages,
    build_equivalence_messages,
    build_requirement_extract_messages,
    build_requirement_judge_messages,
)
from app.services.retrieval import BM25FieldIndex, rrf_fuse

CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "security",
        ("安全", "权限", "认证", "授权", "加密", "解密", "登录", "口令", "审计"),
    ),
    (
        "interface",
        ("接口", "api", "http", "https", "tcp", "udp", "协议", "通信", "报文"),
    ),
    (
        "performance",
        (
            "性能",
            "响应时间",
            "响应",
            "延迟",
            "时延",
            "吞吐",
            "并发",
            "精度",
            "准确率",
            "效率",
            "实时性",
            "容量",
            "负载",
        ),
    ),
    (
        "data",
        (
            "数据",
            "数据库",
            "存储",
            "查询",
            "表",
            "字段",
            "同步",
            "备份",
            "导入",
            "导出",
            "记录",
        ),
    ),
    (
        "ui",
        ("界面", "页面", "显示", "展示", "可视化", "交互", "视图", "图表"),
    ),
    (
        "constraint",
        ("约束", "限制", "不得超过", "不少于", "兼容", "标准", "规范"),
    ),
    (
        "functional",
        (
            "功能",
            "支持",
            "实现",
            "提供",
            "能够",
            "管理",
            "监测",
            "预测",
            "控制",
            "计算",
            "处理",
            "仿真",
            "识别",
            "生成",
            "采集",
            "传输",
        ),
    ),
)


def classify_requirement(*texts: str | None) -> str:
    """按章节标题和需求描述判断需求分类。

    规则按安全、接口、性能、数据、界面、约束、功能的顺序匹配；
    没有任何关键词时归为 other。
    """
    haystack = " ".join(part for part in texts if part).lower()
    for category, keywords in CATEGORY_KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return category
    return "other"


class Decision(BaseModel):
    """一个候选块的需求判定结果。"""

    index: int
    verdict: str
    kind: str | None = None
    reason: str | None = None
    confidence: float | None = None


def _block_payload(block: CandidateBlock, index: int) -> dict:
    """把候选块转成提示词里的精简结构。"""
    return {
        "index": index,
        "text": block.block.text,
        "context": block.context,
        "reason": block.reason,
    }


def _normalize_decision(item: dict, index: int) -> Decision | None:
    """校验并规范化模型返回的一条判定。"""
    verdict = str(item.get("verdict") or "").strip().lower()
    if verdict not in REQUIREMENT_VERDICTS:
        return None

    kind = item.get("kind")
    if kind is not None:
        kind = str(kind).strip().lower()
        if kind not in REQUIREMENT_KINDS:
            kind = None

    reason = item.get("reason")
    if reason is not None:
        reason = str(reason).strip() or None

    confidence = item.get("confidence")
    if confidence is not None:
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = None

    return Decision(
        index=index,
        verdict=verdict,
        kind=kind,
        reason=reason,
        confidence=confidence,
    )


def _parse_decisions(response: dict, offset: int, batch_size: int) -> list[Decision]:
    """解析一批响应，只保留索引与枚举合法的判定。"""
    items = response.get("decisions")
    if not isinstance(items, list):
        return []

    by_index: dict[int, Decision] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            local_index = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        if local_index < 0 or local_index >= batch_size:
            continue

        decision = _normalize_decision(item, offset + local_index)
        if decision is not None:
            by_index[local_index] = decision

    return [by_index[index] for index in sorted(by_index)]


def judge_blocks(
    client: LLMClient,
    blocks: list[CandidateBlock],
    batch_size: int = 12,
) -> list[Decision]:
    """批量判定候选块是否为真实需求。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    if not blocks:
        return []

    decisions: list[Decision] = []
    for offset in range(0, len(blocks), batch_size):
        batch = blocks[offset : offset + batch_size]
        payload = {
            "blocks": [
                _block_payload(block, index)
                for index, block in enumerate(batch)
            ]
        }
        messages = build_requirement_judge_messages(payload)
        response = client.chat_json(
            messages[0]["content"],
            messages[1]["content"],
        )
        decisions.extend(
            _parse_decisions(response, offset=offset, batch_size=len(batch))
        )

    return decisions


def fill_missing(
    client: LLMClient,
    blocks: list[CandidateBlock],
    decisions: list[Decision],
) -> list[Decision]:
    """对未返回判定的块补问一次。"""
    if not blocks:
        return []

    existing = {
        decision.index: decision
        for decision in decisions
        if 0 <= decision.index < len(blocks)
    }
    missing = [index for index in range(len(blocks)) if index not in existing]
    if not missing:
        return [existing[index] for index in sorted(existing)]

    extra = judge_blocks(client, [blocks[index] for index in missing])
    for decision in extra:
        if not 0 <= decision.index < len(missing):
            continue
        global_index = missing[decision.index]
        existing[global_index] = Decision(
            index=global_index,
            verdict=decision.verdict,
            kind=decision.kind,
            reason=decision.reason,
            confidence=decision.confidence,
        )

    return [existing[index] for index in sorted(existing)]


def build_parse_decisions(
    analysis_id: uuid.UUID,
    blocks: list[CandidateBlock],
    decisions: list[Decision],
    role: DocRole = DocRole.REQUIREMENTS,
) -> list[ParseDecision]:
    """把判定结果转成可落库的 parse_decision 行。"""
    by_index = {decision.index: decision for decision in decisions}
    rows: list[ParseDecision] = []

    for order, block in enumerate(blocks):
        decision = by_index.get(order)
        if decision is None:
            continue

        text = block.block.text or block.block.caption or ""
        rows.append(
            ParseDecision(
                analysis_id=analysis_id,
                role=role.value,
                block_index=block.block.index,
                section_no=block.section.number or None,
                section_title=block.section.title or None,
                text=text,
                verdict=decision.verdict,
                kind=decision.kind,
                reason=decision.reason[:512] if decision.reason else None,
                confidence=decision.confidence,
                order_index=order,
            )
        )

    return rows


class AtomDraft(BaseModel):
    """模型拆分出的一条原子需求。"""

    text: str
    spans: list[str]
    kind: str
    note: str = ""


@dataclass(slots=True)
class BlockExtraction:
    """一次调用返回的块判定与原需求原子。"""

    index: int
    text: str
    verdict: str
    kind: str | None
    reason: str | None
    confidence: float | None
    atoms: list[AtomDraft]


def judge_and_atomize(
    client: LLMClient,
    blocks: list[CandidateBlock],
    batch_size: int = 6,
) -> list[BlockExtraction]:
    """一次 LLM 调用完成判定；requirement 直接返回原子。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    if not blocks:
        return []

    extractions: list[BlockExtraction] = []
    for offset in range(0, len(blocks), batch_size):
        batch = blocks[offset : offset + batch_size]
        payload = {
            "blocks": [
                {
                    "index": local_index,
                    "text": block.block.text,
                    "context": block.context,
                }
                for local_index, block in enumerate(batch)
            ]
        }
        messages = build_requirement_extract_messages(payload)
        response = client.chat_json(
            messages[0]["content"],
            messages[1]["content"],
        )

        items = response.get("results")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                local_index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= local_index < len(batch):
                continue

            block = batch[local_index]
            text = block.block.text
            verdict = str(item.get("verdict") or "").strip().lower()
            if verdict not in REQUIREMENT_VERDICTS:
                continue

            kind = item.get("kind")
            if kind is not None:
                kind = str(kind).strip().lower()
                if kind not in REQUIREMENT_KINDS:
                    kind = None

            confidence = item.get("confidence")
            if confidence is not None:
                try:
                    confidence = max(0.0, min(1.0, float(confidence)))
                except (TypeError, ValueError):
                    confidence = None

            atoms: list[AtomDraft] = []
            if verdict == "requirement":
                atoms = _parse_atoms(
                    {"atoms": item.get("atoms") or []},
                    text,
                )
                if not atoms:
                    atoms = [_fallback_atom(text)]

            extractions.append(
                BlockExtraction(
                    index=offset + local_index,
                    text=text,
                    verdict=verdict,
                    kind=kind,
                    reason=str(item.get("reason") or "").strip() or None,
                    confidence=confidence,
                    atoms=atoms,
                )
            )

    extractions.sort(key=lambda item: item.index)
    return extractions


def _fallback_atom(unit_text: str) -> AtomDraft:
    """模型返回 0 条原子时，把整个单元作为一条兜底原子。"""
    return AtomDraft(
        text=unit_text,
        spans=[unit_text],
        kind="other",
        note="0 原子兜底",
    )


def _parse_atoms(response: dict, unit_text: str) -> list[AtomDraft]:
    """解析并校验模型返回的原子列表。"""
    items = response.get("atoms")
    if not isinstance(items, list):
        return []

    drafts: list[AtomDraft] = []
    for item in items:
        if not isinstance(item, dict):
            continue

        text = str(item.get("text") or "").strip()
        if not text or text not in unit_text:
            continue

        raw_spans = item.get("spans")

        spans = (
            [str(span).strip() for span in raw_spans if str(span).strip()]
            if isinstance(raw_spans, list)
            else []
        )
        draft = AtomDraft(
            text=text,
            spans=[span for span in spans if span in unit_text],
            kind=str(item.get("kind") or "other").strip().lower(),
            note=str(item.get("note") or "").strip(),
        )
        if draft.kind not in REQUIREMENT_KINDS:
            draft.kind = "other"
        draft.spans = validate_spans(draft, unit_text)
        drafts.append(draft)

    return drafts


def split_atoms(
    client: LLMClient,
    unit_text: str,
    context: str,
) -> list[AtomDraft]:
    """把一个需求单元拆成原子断言。"""
    if not unit_text.strip():
        return []

    messages = build_atomize_messages(
        {"unit_text": unit_text, "context": context}
    )
    response = client.chat_json(
        messages[0]["content"],
        messages[1]["content"],
    )
    atoms = _parse_atoms(response, unit_text)
    if not atoms:
        atoms = [_fallback_atom(unit_text)]

    return dedupe_atoms(atoms)[:12]


def validate_spans(draft: AtomDraft, unit_text: str) -> list[str]:
    """只保留能在单元原文中逐字找到的片段。"""
    spans = [span for span in draft.spans if span and span in unit_text]
    if not spans and draft.text in unit_text:
        spans = [draft.text]
    return spans


def dedupe_atoms(drafts: list[AtomDraft]) -> list[AtomDraft]:
    """去掉同一单元内的重复原子。"""
    seen: set[str] = set()
    result: list[AtomDraft] = []

    for draft in drafts:
        key = re.sub(r"\s+", "", draft.text)
        if key in seen:
            continue
        seen.add(key)
        result.append(draft)

    return result


def build_atoms(
    unit: RequirementUnit,
    drafts: list[AtomDraft],
) -> tuple[list[AtomicRequirement], list[AtomSource]]:
    """把原子草稿转成 atomic_requirement 与 atom_source 行。"""
    source_text = unit.raw_text or unit.description or ""
    atoms: list[AtomicRequirement] = []
    sources: list[AtomSource] = []

    for draft in dedupe_atoms(drafts):
        if not draft.text or draft.text not in source_text:
            continue

        spans = validate_spans(draft, source_text)
        if not spans:
            continue

        seq = len(atoms)
        atom = AtomicRequirement(
            analysis_id=unit.analysis_id,
            text=draft.text,
            search_text=draft.text,
            kind=draft.kind,
            variant_count=1,
            order_index=seq,
        )
        atoms.append(atom)
        sources.append(
            AtomSource(
                atom_id=atom.id,
                unit_id=unit.id,
                seq=seq,
                span_text=spans[0],
            )
        )

    return atoms, sources


@dataclass(slots=True)
class MergeCandidate:
    """可能表达同一断言的原子对。"""

    left: int
    right: int
    score: float


def prepare_atoms_for_merge(
    atoms: list[AtomicRequirement],
    embedder: EmbeddingClient,
    unit_titles: dict[uuid.UUID, str] | None = None,
) -> None:
    """生成原子检索文本、文本哈希与向量。"""
    if not atoms:
        return

    titles = unit_titles or {}
    texts: list[str] = []
    for atom in atoms:
        title = titles.get(atom.id, "")
        atom.search_text = (
            f"{atom.text} {title}".strip() if title else atom.text
        )
        atom.text_hash = hashlib.sha256(
            atom.search_text.encode("utf-8")
        ).hexdigest()
        texts.append(atom.search_text)

    vectors = embedder.embed(texts)
    for atom, vector in zip(atoms, vectors, strict=True):
        atom.embedding = vector
        atom.embedding_model = embedder.model


def _cosine(left: list[float], right: list[float]) -> float:
    """计算两个向量的余弦相似度。"""
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def find_merge_candidates(
    atoms: list[AtomicRequirement],
    k: int = 5,
) -> list[MergeCandidate]:
    """用 BM25F 与向量召回近似重复的原子对。"""
    if len(atoms) < 2 or k <= 0:
        return []

    index = BM25FieldIndex(
        [{"name": atom.search_text or atom.text} for atom in atoms]
    )
    pair_scores: dict[tuple[int, int], float] = {}
    neighbor_k = max(k * 2, 5)

    for left_index, atom in enumerate(atoms):
        bm25_ranking = [
            index
            for index, _score in index.search(
                atom.search_text or atom.text,
                k=neighbor_k,
            )
        ]

        vector_ranking: list[int] = []
        if atom.embedding:
            scored = []
            for right_index, other in enumerate(atoms):
                if right_index == left_index or not other.embedding:
                    continue
                scored.append(
                    (
                        right_index,
                        _cosine(atom.embedding, other.embedding),
                    )
                )
            scored.sort(key=lambda item: (-item[1], item[0]))
            vector_ranking = [
                index for index, _score in scored[:neighbor_k]
            ]

        fused = rrf_fuse([bm25_ranking, vector_ranking])
        for right_index, score in fused[:k]:
            if right_index == left_index:
                continue
            pair = (
                min(left_index, right_index),
                max(left_index, right_index),
            )
            pair_scores[pair] = max(pair_scores.get(pair, 0.0), score)

    candidates = [
        MergeCandidate(left=left, right=right, score=score)
        for (left, right), score in pair_scores.items()
    ]
    candidates.sort(key=lambda item: (-item.score, item.left, item.right))
    return candidates


def confirm_equivalence(
    client: LLMClient,
    atoms: list[AtomicRequirement],
    pairs: list[MergeCandidate],
    batch_size: int = 10,
) -> list[bool]:
    """让模型确认每一对原子是否语义等价。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    if not pairs:
        return []

    confirmed = [False] * len(pairs)
    for offset in range(0, len(pairs), batch_size):
        batch = pairs[offset : offset + batch_size]
        payload = {
            "pairs": [
                {
                    "index": local_index,
                    "left": atoms[pair.left].text,
                    "right": atoms[pair.right].text,
                }
                for local_index, pair in enumerate(batch)
            ]
        }
        messages = build_equivalence_messages(payload)
        response = client.chat_json(
            messages[0]["content"],
            messages[1]["content"],
        )

        items = response.get("results")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                local_index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= local_index < len(batch):
                continue
            verdict = str(item.get("verdict") or "").strip().lower()
            if verdict in EQUIVALENCE_VERDICTS:
                confirmed[offset + local_index] = verdict == "equivalent"

    return confirmed


def _can_merge_atoms(
    left: AtomicRequirement,
    right: AtomicRequirement,
    atom_units: dict[uuid.UUID, list[RequirementUnit]] | None,
) -> bool:
    """检查 kind、domain 与父子关系，判断两条原子是否允许合并。"""
    if left.kind != right.kind:
        return False
    if not atom_units:
        return True

    left_units = atom_units.get(left.id, [])
    right_units = atom_units.get(right.id, [])
    left_domains = {unit.domain for unit in left_units if unit.domain}
    right_domains = {unit.domain for unit in right_units if unit.domain}
    if left_domains and right_domains and left_domains.isdisjoint(right_domains):
        return False

    for left_unit in left_units:
        for right_unit in right_units:
            if left_unit.id == right_unit.id:
                continue
            if (
                left_unit.external_id
                and right_unit.parent_external_id
                and left_unit.external_id == right_unit.parent_external_id
            ):
                return False
            if (
                right_unit.external_id
                and left_unit.parent_external_id
                and right_unit.external_id == left_unit.parent_external_id
            ):
                return False

    return True


def _merge_groups(
    atoms: list[AtomicRequirement],
    pairs: list[MergeCandidate],
    confirmed: list[bool],
    atom_units: dict[uuid.UUID, list[RequirementUnit]] | None = None,
) -> list[list[int]]:
    """把确认等价的同 kind、同域、非父子原子合并成连通分量。"""
    parent = list(range(len(atoms)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for index, pair in enumerate(pairs):
        if index >= len(confirmed) or not confirmed[index]:
            continue
        if not (0 <= pair.left < len(atoms) and 0 <= pair.right < len(atoms)):
            continue
        if not _can_merge_atoms(
            atoms[pair.left],
            atoms[pair.right],
            atom_units,
        ):
            continue
        union(pair.left, pair.right)

    groups: dict[int, list[int]] = {}
    for index in range(len(atoms)):
        groups.setdefault(find(index), []).append(index)
    return [sorted(group) for group in groups.values()]


def _load_atom_units(
    session: Session,
    atoms: list[AtomicRequirement],
) -> dict[uuid.UUID, list[RequirementUnit]]:
    """加载原子对应的来源单元，用于域与父子规则。"""
    atom_ids = [atom.id for atom in atoms]
    if not atom_ids:
        return {}

    links = session.exec(
        select(AtomSource).where(AtomSource.atom_id.in_(atom_ids))
    ).all()
    unit_ids = {link.unit_id for link in links}
    if not unit_ids:
        return {}

    units = session.exec(
        select(RequirementUnit).where(RequirementUnit.id.in_(unit_ids))
    ).all()
    unit_by_id = {unit.id: unit for unit in units}

    atom_units: dict[uuid.UUID, list[RequirementUnit]] = {}
    for link in links:
        unit = unit_by_id.get(link.unit_id)
        if unit is not None:
            atom_units.setdefault(link.atom_id, []).append(unit)
    return atom_units


def merge_atoms(
    atoms: list[AtomicRequirement],
    pairs: list[MergeCandidate],
    confirmed: list[bool] | None = None,
    atom_units: dict[uuid.UUID, list[RequirementUnit]] | None = None,
) -> list[AtomicRequirement]:
    """合并确认等价的原子，并保留全部来源单元。"""
    if confirmed is None:
        confirmed = [True] * len(pairs)

    groups = _merge_groups(atoms, pairs, confirmed, atom_units)
    removed: set[int] = set()

    for group in groups:
        if len(group) < 2:
            continue
        survivor = atoms[group[0]]
        survivor.variant_count = sum(
            max(atoms[index].variant_count, 1) for index in group
        )
        survivor.merge_method = "llm"
        removed.update(group[1:])

    return [
        atom for index, atom in enumerate(atoms) if index not in removed
    ]


def apply_atom_merges(
    session: Session,
    atoms: list[AtomicRequirement],
    pairs: list[MergeCandidate],
    confirmed: list[bool] | None = None,
    atom_units: dict[uuid.UUID, list[RequirementUnit]] | None = None,
) -> list[AtomicRequirement]:
    """在数据库中合并原子，并把来源并到保留原子。"""
    if confirmed is None:
        confirmed = [True] * len(pairs)
    if atom_units is None:
        atom_units = _load_atom_units(session, atoms)

    groups = _merge_groups(atoms, pairs, confirmed, atom_units)
    removed: set[int] = set()

    for group in groups:
        if len(group) < 2:
            continue
        survivor = atoms[group[0]]
        survivor.variant_count = sum(
            max(atoms[index].variant_count, 1) for index in group
        )
        survivor.merge_method = "llm"
        session.add(survivor)

        for index in group[1:]:
            merged = atoms[index]
            sources = session.exec(
                select(AtomSource).where(AtomSource.atom_id == merged.id)
            ).all()
            for source in sources:
                source.atom_id = survivor.id
                session.add(source)
            session.delete(merged)
            removed.add(index)

    session.commit()
    return [
        atom for index, atom in enumerate(atoms) if index not in removed
    ]
