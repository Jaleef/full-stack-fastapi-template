"""需求判定提示词与真实客户端测试。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.core.config import settings
from app.crud import save_atoms, save_decisions, save_units
from app.domain import Block, BlockKind, CandidateBlock, DocRole, Section
from app.models import (
    Analysis,
    AtomicRequirement,
    AtomSource,
    ParseDecision,
    RequirementUnit,
)
from app.services.docx_reader import iter_blocks
from app.services.parsing import Profile, split_blocks
from app.services.prompts import (
    REQUIREMENT_KINDS,
    REQUIREMENT_VERDICTS,
    build_atomize_messages,
    build_requirement_judge_messages,
)
from app.services.requirements import (
    AtomDraft,
    Decision,
    MergeCandidate,
    _fallback_atom,
    _parse_atoms,
    _parse_decisions,
    apply_atom_merges,
    build_atoms,
    build_parse_decisions,
    confirm_equivalence,
    dedupe_atoms,
    fill_missing,
    find_merge_candidates,
    judge_blocks,
    merge_atoms,
    prepare_atoms_for_merge,
    split_atoms,
    validate_spans,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAMPLE_REQUIREMENTS = BACKEND_DIR / "samples" / "requirements.docx"
JUDGEMENT_ARTIFACT = (
    BACKEND_DIR / "artifacts" / "requirement_judgement_review.json"
)


def _candidate(index: int, text: str) -> CandidateBlock:
    """构造一个最小候选块。"""
    return CandidateBlock(
        block=Block(kind=BlockKind.PARAGRAPH, text=text, index=index),
        section=Section(number="3", title="需求分析"),
        role=DocRole.REQUIREMENTS,
        reason="paragraph",
        context="章节：3 需求分析",
    )


class _CountingClient:
    """真实客户端的薄包装，只用于统计批次数。"""

    def __init__(self, client) -> None:
        self._client = client
        self.calls = 0

    def chat_json(self, system: str, user: str) -> dict:
        """透传给真实客户端并计数。"""
        self.calls += 1
        return self._client.chat_json(system, user)


def test_build_requirement_judge_messages() -> None:
    """提示词应保持通用，不绑定特定行业或模板。"""
    messages = build_requirement_judge_messages(
        {"blocks": [{"index": 0, "text": "系统应支持登录"}]}
    )

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert "任意行业" in messages[0]["content"]
    assert "not_requirement" in messages[0]["content"]
    assert "系统应支持登录" in messages[1]["content"]


def test_judge_blocks_with_real_client(real_llm) -> None:
    """真实客户端应返回 12 条合法判定。"""
    texts = [
        "目 录",
        "表3-1 登录字段",
        "系统应支持用户通过用户名和密码登录。",
        "登录失败时，系统应提示错误信息。",
        "系统应支持不少于 1000 个并发用户。",
        "系统应提供用户管理、权限分配和日志审计功能。",
        "本文档适用于系统开发、测试和维护人员。",
        "修改记录：V1.0 初稿。",
        "界面应提供登录和退出按钮。",
        "登录接口应采用 HTTPS。",
        "数据库应使用 PostgreSQL 16。",
        "系统应支持中英文界面。",
    ]
    blocks = [_candidate(index, text) for index, text in enumerate(texts)]

    decisions = judge_blocks(real_llm, blocks, batch_size=12)

    assert len(decisions) == 12
    assert {item.index for item in decisions} == set(range(12))
    assert all(item.verdict in REQUIREMENT_VERDICTS for item in decisions)
    assert all(
        item.kind is None or item.kind in REQUIREMENT_KINDS for item in decisions
    )
    assert all(
        item.confidence is None or 0.0 <= item.confidence <= 1.0
        for item in decisions
    )

    verdicts = {item.index: item.verdict for item in decisions}
    assert verdicts[0] == "not_requirement"
    assert verdicts[1] == "not_requirement"
    assert verdicts[6] == "not_requirement"
    assert verdicts[7] == "not_requirement"
    for index in (2, 3, 4, 5, 8, 9, 10, 11):
        assert verdicts[index] == "requirement"


def test_judge_blocks_splits_by_12_with_real_client(real_llm) -> None:
    """13 个块应通过真实客户端分两批判定。"""
    blocks = [
        _candidate(index, f"系统应支持功能{index}。")
        for index in range(13)
    ]
    client = _CountingClient(real_llm)

    decisions = judge_blocks(client, blocks)

    assert client.calls == 2
    assert len(decisions) == 13
    assert {item.index for item in decisions} == set(range(13))


def test_parse_decisions_filters_invalid_enums() -> None:
    """非法枚举应被丢弃，重复 index 以后出现者为准。"""
    response = {
        "decisions": [
            {
                "index": 0,
                "verdict": "requirement",
                "kind": "not-a-kind",
                "confidence": 2.0,
            },
            {"index": 1, "verdict": "maybe", "kind": "functional"},
            {"index": 0, "verdict": "group", "kind": "other"},
        ]
    }

    decisions = _parse_decisions(response, offset=10, batch_size=2)

    assert len(decisions) == 1
    assert decisions[0].index == 10
    assert decisions[0].verdict == "group"
    assert decisions[0].kind == "other"
    assert decisions[0].confidence is None


def test_judge_blocks_empty_and_invalid_batch_size(real_llm) -> None:
    """空输入返回空；非法 batch_size 抛错。"""
    assert judge_blocks(real_llm, []) == []

    with pytest.raises(ValueError, match="batch_size"):
        judge_blocks(real_llm, [_candidate(0, "系统应支持登录。")], batch_size=0)


def test_fill_missing_uses_real_client(real_llm) -> None:
    """缺少判定时应补问缺失块，已有判定保持不变。"""
    blocks = [
        _candidate(0, "系统应支持用户登录。"),
        _candidate(1, "系统应支持导出报表。"),
    ]
    existing = [
        Decision(
            index=0,
            verdict="requirement",
            kind="functional",
            reason="已有判定",
            confidence=0.9,
        )
    ]
    client = _CountingClient(real_llm)

    decisions = fill_missing(client, blocks, existing)

    assert client.calls == 1
    assert {item.index for item in decisions} == {0, 1}
    assert decisions[0] is existing[0]
    assert decisions[1].verdict in REQUIREMENT_VERDICTS


def test_fill_missing_noop_skips_client(real_llm) -> None:
    """没有缺项时不应发起补问。"""
    blocks = [_candidate(0, "系统应支持登录。"), _candidate(1, "系统应支持导出。")]
    existing = [
        Decision(index=0, verdict="requirement", kind="functional"),
        Decision(index=1, verdict="requirement", kind="functional"),
    ]
    client = _CountingClient(real_llm)

    decisions = fill_missing(client, blocks, existing)

    assert client.calls == 0
    assert [item.index for item in decisions] == [0, 1]


def test_build_and_save_parse_decisions(session) -> None:
    """判定结果应能转成 parse_decision 行并落库。"""
    analysis = Analysis(title="D2 判定落库")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    blocks = [_candidate(0, "系统应支持登录。"), _candidate(1, "目录")]
    decisions = [
        Decision(
            index=0,
            verdict="requirement",
            kind="functional",
            reason="规定登录行为",
            confidence=0.95,
        ),
        Decision(
            index=1,
            verdict="not_requirement",
            kind=None,
            reason="目录不是需求",
            confidence=0.99,
        ),
    ]

    rows = build_parse_decisions(analysis.id, blocks, decisions)
    save_decisions(session, rows)

    assert len(rows) == 2
    assert rows[0].role == DocRole.REQUIREMENTS.value
    assert rows[0].block_index == 0
    assert rows[0].section_no == "3"
    assert rows[0].text == "系统应支持登录。"
    assert rows[1].order_index == 1

    saved = session.exec(select(ParseDecision)).all()
    assert len(saved) == 2
    assert {row.order_index for row in saved} == {0, 1}
    assert {row.verdict for row in saved} == {"requirement", "not_requirement"}


def _judged_payload(
    candidate: CandidateBlock,
    decision: Decision | None,
    index: int,
    *,
    selected_index: int,
) -> dict:
    """把候选块与判定结果合成可写入 JSON 的结构。"""
    return {
        "index": index,
        "selected_index": selected_index,
        "block_index": candidate.block.index,
        "split_reason": candidate.reason,
        "section": {
            "number": candidate.section.number,
            "title": candidate.section.title,
            "path": candidate.section.path,
        },
        "text": candidate.block.text,
        "table": candidate.block.table,
        "verdict": decision.verdict if decision else None,
        "kind": decision.kind if decision else None,
        "judge_reason": decision.reason if decision else None,
        "confidence": decision.confidence if decision else None,
    }


def test_real_document_judgement(real_llm) -> None:
    """真实样例：80 条需求全 requirement，目录/修订/图注 not_requirement。"""
    if not SAMPLE_REQUIREMENTS.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_REQUIREMENTS}")

    blocks = list(iter_blocks(SAMPLE_REQUIREMENTS))
    candidates = split_blocks(
        blocks,
        DocRole.REQUIREMENTS,
        Profile(name="generic"),
    )

    requirement_blocks = [
        candidate
        for candidate in candidates
        if candidate.block.text.startswith("需求ID")
    ][:80]
    assert len(requirement_blocks) == 80

    revision_blocks = [
        candidate
        for candidate in candidates
        if candidate.block.text
        in {"修改页", "本文件版本情况如下：", "详情修改内容如下："}
    ]
    toc_block = next(block for block in blocks if "\t" in block.text)
    toc_candidate = CandidateBlock(
        block=toc_block,
        section=Section(),
        role=DocRole.REQUIREMENTS,
        reason="toc",
    )
    caption_blocks = [
        _candidate(90001, "图3-1 系统总体结构图"),
        _candidate(90002, "表3-1 登录字段"),
    ]
    non_requirement_blocks = [*revision_blocks, toc_candidate, *caption_blocks]

    selected = [*requirement_blocks, *non_requirement_blocks]
    decisions = judge_blocks(real_llm, selected, batch_size=12)

    by_index = {item.index: item for item in decisions}
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "source": str(SAMPLE_REQUIREMENTS.relative_to(BACKEND_DIR)),
        "counts": {
            "selected": len(selected),
            "requirements": len(requirement_blocks),
            "non_requirements": len(non_requirement_blocks),
            "decisions": len(decisions),
        },
        "requirements": [
            _judged_payload(
                candidate,
                by_index.get(index),
                index,
                selected_index=index,
            )
            for index, candidate in enumerate(requirement_blocks)
        ],
        "non_requirements": [
            _judged_payload(
                candidate,
                by_index.get(len(requirement_blocks) + offset),
                len(requirement_blocks) + offset,
                selected_index=len(requirement_blocks) + offset,
            )
            for offset, candidate in enumerate(non_requirement_blocks)
        ],
        "decisions": [item.model_dump() for item in decisions],
    }

    JUDGEMENT_ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    JUDGEMENT_ARTIFACT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    assert JUDGEMENT_ARTIFACT.stat().st_size > 0

    assert len(decisions) == len(selected)
    assert {item.index for item in decisions} == set(range(len(selected)))
    assert all(item.verdict in REQUIREMENT_VERDICTS for item in decisions)

    verdicts = {item.index: item.verdict for item in decisions}
    for index in range(len(requirement_blocks)):
        assert verdicts[index] == "requirement"
    for index in range(
        len(requirement_blocks),
        len(selected),
    ):
        assert verdicts[index] == "not_requirement"


def test_build_atomize_messages() -> None:
    """原子化提示词应要求逐字片段。"""
    messages = build_atomize_messages(
        {"unit_text": "系统应支持登录。", "context": "章节：3.1"}
    )

    assert len(messages) == 2
    assert "逐字" in messages[0]["content"]
    assert "系统应支持登录" in messages[1]["content"]


def test_split_atoms_real_client(real_llm) -> None:
    """真实客户端应把多断言单元拆成至少 2 条原子。"""
    unit_text = "系统应支持用户登录。登录失败时应提示错误信息。系统应记录登录日志。"
    atoms = split_atoms(real_llm, unit_text, "章节：3.1 登录")

    assert 2 <= len(atoms) <= 12
    assert all(atom.text in unit_text for atom in atoms)
    assert all(
        atom.spans and all(span in unit_text for span in atom.spans)
        for atom in atoms
    )
    assert len({atom.text for atom in atoms}) == len(atoms)


def test_parse_atoms_filters_paraphrase() -> None:
    """改写文本必须丢弃，非法 kind 降级为 other。"""
    unit_text = "系统应支持用户登录。"
    response = {
        "atoms": [
            {
                "text": "系统应支持用户登录。",
                "spans": ["系统应支持用户登录。", "不存在的片段"],
                "kind": "not-a-kind",
            },
            {
                "text": "改写后的句子",
                "spans": ["改写后的句子"],
                "kind": "functional",
            },
        ]
    }

    atoms = _parse_atoms(response, unit_text)

    assert len(atoms) == 1
    assert atoms[0].text == unit_text
    assert atoms[0].spans == [unit_text]
    assert atoms[0].kind == "other"


def test_validate_spans_and_dedupe() -> None:
    """span 只保留原文片段；重复原子只留一条。"""
    unit_text = "系统应支持用户登录。"
    draft = AtomDraft(
        text=unit_text,
        spans=[unit_text, "不存在的片段"],
        kind="functional",
    )
    fallback = AtomDraft(text=unit_text, spans=[], kind="functional")
    duplicate = AtomDraft(text=unit_text, spans=[unit_text], kind="functional")

    assert validate_spans(draft, unit_text) == [unit_text]
    assert validate_spans(fallback, unit_text) == [unit_text]
    assert len(dedupe_atoms([draft, duplicate])) == 1


def test_fallback_atom_and_empty_unit(real_llm) -> None:
    """0 原子兜底应保留整个单元；空单元不调用模型。"""
    unit_text = "系统应支持用户登录。"
    atom = _fallback_atom(unit_text)

    assert atom.text == unit_text
    assert atom.spans == [unit_text]
    assert atom.note == "0 原子兜底"
    assert split_atoms(real_llm, "   ", "章节：3.1") == []


def test_build_atoms_and_save_sources(session) -> None:
    """原子与 atom_source 应一起落库，span 必须来自原文。"""
    analysis = Analysis(title="D5 原子落库")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    unit_text = (
        "系统应支持用户登录。"
        "登录失败时应提示错误信息。"
        "系统应记录登录日志。"
    )
    unit = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="u1",
        title="登录需求",
        raw_text=unit_text,
    )
    save_units(session, [unit])

    drafts = [
        AtomDraft(
            text="系统应支持用户登录。",
            spans=["系统应支持用户登录。"],
            kind="functional",
        ),
        AtomDraft(
            text="登录失败时应提示错误信息。",
            spans=["登录失败时应提示错误信息。"],
            kind="functional",
        ),
        AtomDraft(
            text="系统应记录登录日志。",
            spans=["系统应记录登录日志。"],
            kind="functional",
        ),
    ]
    atoms, sources = build_atoms(unit, drafts)

    assert len(atoms) == 3
    assert len(sources) == 3
    assert all(atom.text in unit_text for atom in atoms)
    assert all(source.span_text in unit_text for source in sources)
    assert all(source.unit_id == unit.id for source in sources)
    assert [source.seq for source in sources] == [0, 1, 2]

    save_atoms(session, atoms, sources)

    saved_atoms = session.exec(select(AtomicRequirement)).all()
    saved_sources = session.exec(select(AtomSource)).all()
    assert len(saved_atoms) == 3
    assert len(saved_sources) == 3
    assert {source.atom_id for source in saved_sources} == {
        atom.id for atom in saved_atoms
    }


def test_build_atoms_skips_non_source_text() -> None:
    """不在原文中的原子不应生成落库行。"""
    unit = RequirementUnit(
        analysis_id=uuid.uuid4(),
        unit_key="u1",
        raw_text="系统应支持用户登录。",
    )
    drafts = [
        AtomDraft(
            text="改写后的句子",
            spans=["改写后的句子"],
            kind="functional",
        ),
        AtomDraft(
            text="系统应支持用户登录。",
            spans=["系统应支持用户登录。"],
            kind="functional",
        ),
    ]

    atoms, sources = build_atoms(unit, drafts)

    assert len(atoms) == 1
    assert atoms[0].text == "系统应支持用户登录。"
    assert sources[0].span_text in unit.raw_text


def test_prepare_atoms_for_merge(real_embedder) -> None:
    """检索文本、标题、文本哈希与向量应写入原子。"""
    first = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持用户登录。",
        kind="functional",
    )
    second = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持导出报表。",
        kind="functional",
    )

    prepare_atoms_for_merge(
        [first, second],
        real_embedder,
        {first.id: "登录需求"},
    )

    assert first.search_text == "系统应支持用户登录。 登录需求"
    assert second.search_text == "系统应支持导出报表。"
    assert len(first.text_hash or "") == 64
    assert len(first.embedding or []) == settings.EMBEDDING_DIM
    assert first.embedding_model == real_embedder.model


def test_find_merge_candidates_includes_paraphrase(real_embedder) -> None:
    """语义改写即使字面不同，也应进入合并候选。"""
    first = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持用户登录。",
        kind="functional",
    )
    paraphrase = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="用户凭账号和密码进入平台。",
        kind="functional",
    )
    unrelated = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="报表导出功能应支持 Excel 文件。",
        kind="functional",
    )

    prepare_atoms_for_merge([first, paraphrase, unrelated], real_embedder)

    candidates = find_merge_candidates([first, paraphrase, unrelated], k=2)
    pairs = {(candidate.left, candidate.right) for candidate in candidates}

    assert (0, 1) in pairs


def test_confirm_equivalence_real_client(real_llm) -> None:
    """真实客户端应只把语义等价的对判为 True。"""
    atoms = [
        AtomicRequirement(
            analysis_id=uuid.uuid4(),
            text="系统应支持用户登录。",
            kind="functional",
        ),
        AtomicRequirement(
            analysis_id=uuid.uuid4(),
            text="系统应允许用户登录。",
            kind="functional",
        ),
        AtomicRequirement(
            analysis_id=uuid.uuid4(),
            text="系统应支持导出报表。",
            kind="functional",
        ),
    ]
    pairs = [
        MergeCandidate(left=0, right=1, score=1.0),
        MergeCandidate(left=0, right=2, score=0.5),
    ]

    confirmed = confirm_equivalence(real_llm, atoms, pairs)

    assert confirmed == [True, False]


def test_merge_atoms_unions_sources(session) -> None:
    """合并后保留一个原子，两个来源都并到它名下。"""
    analysis = Analysis(title="D7 合并")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    unit1 = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="u1",
        raw_text="系统应支持用户登录。",
    )
    unit2 = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="u2",
        raw_text="系统应允许用户登录。",
    )
    save_units(session, [unit1, unit2])

    first = AtomicRequirement(
        analysis_id=analysis.id,
        text="系统应支持用户登录。",
        kind="functional",
        order_index=0,
    )
    second = AtomicRequirement(
        analysis_id=analysis.id,
        text="系统应允许用户登录。",
        kind="functional",
        order_index=1,
    )
    sources = [
        AtomSource(
            atom_id=first.id,
            unit_id=unit1.id,
            seq=0,
            span_text="系统应支持用户登录。",
        ),
        AtomSource(
            atom_id=second.id,
            unit_id=unit2.id,
            seq=0,
            span_text="系统应允许用户登录。",
        ),
    ]
    save_atoms(session, [first, second], sources)

    survivors = apply_atom_merges(
        session,
        [first, second],
        [MergeCandidate(left=0, right=1, score=1.0)],
        [True],
    )

    assert len(survivors) == 1
    assert survivors[0].variant_count == 2
    saved_sources = session.exec(select(AtomSource)).all()
    assert len(saved_sources) == 2
    assert {source.atom_id for source in saved_sources} == {first.id}
    assert len(session.exec(select(AtomicRequirement)).all()) == 1


def test_merge_atoms_skips_cross_kind() -> None:
    """不同 kind 的原子不能合并。"""
    atoms = [
        AtomicRequirement(
            analysis_id=uuid.uuid4(),
            text="系统应支持用户登录。",
            kind="functional",
        ),
        AtomicRequirement(
            analysis_id=uuid.uuid4(),
            text="界面应提供登录按钮。",
            kind="ui",
        ),
    ]

    survivors = merge_atoms(
        atoms,
        [MergeCandidate(left=0, right=1, score=1.0)],
        [True],
    )

    assert len(survivors) == 2
    assert all(atom.variant_count == 1 for atom in survivors)


def _merge_units(
    first: AtomicRequirement,
    second: AtomicRequirement,
    *,
    left_domain: str | None,
    right_domain: str | None,
    left_external_id: str | None = None,
    right_parent_id: str | None = None,
) -> dict:
    """构造原子到来源单元的映射。"""
    analysis_id = uuid.uuid4()
    unit1 = RequirementUnit(
        analysis_id=analysis_id,
        unit_key="u1",
        domain=left_domain,
        external_id=left_external_id,
        raw_text=first.text,
    )
    unit2 = RequirementUnit(
        analysis_id=analysis_id,
        unit_key="u2",
        domain=right_domain,
        parent_external_id=right_parent_id,
        raw_text=second.text,
    )
    return {first.id: [unit1], second.id: [unit2]}


def test_merge_same_domain() -> None:
    """同域、同 kind 的等价原子可以合并。"""
    first = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持用户登录。",
        kind="functional",
    )
    second = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应允许用户登录。",
        kind="functional",
    )
    units = _merge_units(
        first,
        second,
        left_domain="平台",
        right_domain="平台",
    )

    survivors = merge_atoms(
        [first, second],
        [MergeCandidate(left=0, right=1, score=1.0)],
        [True],
        atom_units=units,
    )

    assert len(survivors) == 1
    assert survivors[0].variant_count == 2


def test_merge_skips_cross_domain() -> None:
    """跨域原子不能合并。"""
    first = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持用户登录。",
        kind="functional",
    )
    second = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应允许用户登录。",
        kind="functional",
    )
    units = _merge_units(
        first,
        second,
        left_domain="平台",
        right_domain="降水仪",
    )

    survivors = merge_atoms(
        [first, second],
        [MergeCandidate(left=0, right=1, score=1.0)],
        [True],
        atom_units=units,
    )

    assert len(survivors) == 2


def test_merge_skips_parent_child() -> None:
    """父子单元下的原子不能合并。"""
    first = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="系统应支持用户登录。",
        kind="functional",
    )
    second = AtomicRequirement(
        analysis_id=uuid.uuid4(),
        text="登录模块应支持用户登录。",
        kind="functional",
    )
    units = _merge_units(
        first,
        second,
        left_domain="平台",
        right_domain="平台",
        left_external_id="REQ-1",
        right_parent_id="REQ-1",
    )

    survivors = merge_atoms(
        [first, second],
        [MergeCandidate(left=0, right=1, score=1.0)],
        [True],
        atom_units=units,
    )

    assert len(survivors) == 2
