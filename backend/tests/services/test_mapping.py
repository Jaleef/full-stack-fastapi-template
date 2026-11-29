"""候选构造测试。"""

from __future__ import annotations

import uuid

from sqlmodel import Session

from app.core.config import settings
from app.domain import Candidate, Relation
from app.models import (
    Analysis,
    AtomicRequirement,
    DesignElement,
    RequirementUnit,
)
from app.services.mapping import (
    AtomVerdict,
    EvidenceModel,
    LinkVerdict,
    apply_cross_domain_guard,
    apply_numeric_override,
    apply_placeholder_override,
    apply_protocol_override,
    build_candidates,
    judge_atom,
    judge_orphan_element,
    validate_evidence,
    validate_refs,
)
from app.services.prompts import (
    build_mapping_judge_messages,
    build_reverse_judge_messages,
)
from app.services.retrieval import BM25FieldIndex, CandidateRetriever

DIM = settings.EMBEDDING_DIM


def _vector(**components: float) -> list[float]:
    """构造稀疏测试向量。"""
    vector = [0.0] * DIM
    for index, value in components.items():
        vector[int(index)] = value
    return vector


def _element(
    analysis_id,
    key: str,
    name: str,
    kind: str,
    embedding: list[float],
) -> DesignElement:
    """构造设计要素。"""
    return DesignElement(
        analysis_id=analysis_id,
        element_key=key,
        kind=kind,
        name=name,
        description=name,
        embedding=embedding,
        embedding_model="test",
    )


def test_performance_and_data_atoms_are_recalled(session: Session) -> None:
    """性能原子和库表原子都应召回到对应设计要素。"""
    analysis = Analysis(title="F5 候选构造")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    perf = _element(
        analysis.id,
        "perf-1",
        "登录性能设计",
        "nfr",
        _vector(**{"0": 1.0}),
    )
    table = _element(
        analysis.id,
        "table-1",
        "用户信息表",
        "data_table",
        _vector(**{"1": 1.0}),
    )
    session.add_all([perf, table])
    session.commit()

    index = BM25FieldIndex(
        [
            {
                "id": perf.id,
                "element_key": perf.element_key,
                "kind": perf.kind,
                "name": perf.name,
                "description": "登录响应时间性能",
            },
            {
                "id": table.id,
                "element_key": table.element_key,
                "kind": table.kind,
                "name": table.name,
                "description": "用户编号 登录名",
            },
        ]
    )
    retriever = CandidateRetriever(session, index)

    atoms = [
        AtomicRequirement(
            analysis_id=analysis.id,
            text="登录响应时间应小于1秒",
            search_text="登录 响应时间 性能",
            kind="performance",
            embedding=_vector(**{"0": 1.0}),
        ),
        AtomicRequirement(
            analysis_id=analysis.id,
            text="用户信息表应保存用户编号",
            search_text="用户信息表 用户编号",
            kind="data",
            embedding=_vector(**{"1": 1.0}),
        ),
    ]

    candidates = build_candidates(
        retriever,
        analysis.id,
        atoms,
        k=3,
    )

    perf_candidates = candidates[atoms[0].id]
    data_candidates = candidates[atoms[1].id]

    assert any(item.element_id == perf.id for item in perf_candidates)
    assert any(item.element_id == table.id for item in data_candidates)
    assert all(len(items) <= 3 for items in candidates.values())


def test_mapping_judge_messages() -> None:
    """裁决提示词应包含关系枚举和候选。"""
    messages = build_mapping_judge_messages(
        {
            "atom": "系统应支持登录",
            "context": "章节：5.1",
            "candidates": [
                {
                    "element": "login",
                    "name": "登录功能",
                    "kind": "module",
                    "text": "支持用户登录",
                }
            ],
        }
    )

    assert len(messages) == 2
    assert "satisfy" in messages[0]["content"]
    assert "contradict" in messages[0]["content"]
    assert "系统应支持登录" in messages[1]["content"]


def test_judge_atom_real_client(real_llm) -> None:
    """真实客户端应返回合法关系与候选内 element_key。"""
    candidates = [
        Candidate(
            element_id=uuid.uuid4(),
            element_key="login-module",
            score=0.9,
            sources=["vector"],
            kind="module",
            name="登录功能",
            text="系统支持用户通过账号和密码登录。",
        ),
        Candidate(
            element_id=uuid.uuid4(),
            element_key="report-module",
            score=0.5,
            sources=["bm25"],
            kind="module",
            name="报表导出",
            text="导出统计报表。",
        ),
    ]

    verdict = judge_atom(
        real_llm,
        "系统应支持用户登录。",
        "章节：5.1 登录模块",
        candidates,
    )

    allowed = {candidate.element_key for candidate in candidates}
    relations = {relation.value for relation in Relation}

    assert verdict.atom == "系统应支持用户登录。"
    assert verdict.links
    assert all(link.element in allowed for link in verdict.links)
    assert all(link.relation in relations for link in verdict.links)
    assert all(0.0 <= link.confidence <= 1.0 for link in verdict.links)
    assert verdict.unmatched is False


def _link(
    *,
    atom: str,
    element: str,
    relation: str = "satisfy",
    element_key: str = "login",
) -> LinkVerdict:
    """构造一条判定。"""
    return LinkVerdict(
        element=element_key,
        relation=relation,
        confidence=0.9,
        evidence=EvidenceModel(atom=atom, element=element),
    )


def test_valid_evidence_kept() -> None:
    """原文片段证据应保留 satisfy。"""
    atom_text = "系统应支持用户通过账号和密码登录。"
    element_text = "登录模块支持用户通过账号和密码登录。"
    verdict = AtomVerdict(
        atom=atom_text,
        links=[
            _link(
                atom="系统应支持用户通过账号和密码登录",
                element="支持用户通过账号和密码登录",
            )
        ],
    )

    validate_evidence(verdict, atom_text, {"login": element_text})

    assert verdict.links[0].relation == "satisfy"


def test_forged_evidence_downgraded() -> None:
    """伪造证据应降级为 uncertain。"""
    atom_text = "系统应支持用户通过账号和密码登录。"
    element_text = "登录模块支持用户通过账号和密码登录。"
    verdict = AtomVerdict(
        atom=atom_text,
        links=[
            _link(
                atom="系统应支持用户通过人脸识别登录",
                element="支持用户通过账号和密码登录",
            )
        ],
    )

    validate_evidence(verdict, atom_text, {"login": element_text})

    assert verdict.links[0].relation == "uncertain"
    assert verdict.links[0].confidence <= 0.3


def test_short_evidence_downgraded() -> None:
    """少于 8 个字的证据应降级。"""
    atom_text = "系统应支持用户登录。"
    element_text = "登录模块支持用户登录。"
    verdict = AtomVerdict(
        atom=atom_text,
        links=[_link(atom="登录", element="登录")],
    )

    validate_evidence(verdict, atom_text, {"login": element_text})

    assert verdict.links[0].relation == "uncertain"


def test_evidence_nfkc_normalization() -> None:
    """全角字符应通过 NFKC 后匹配。"""
    atom_text = "系统应支持ＡＢＣ登录功能。"
    element_text = "登录模块支持ABC登录功能。"
    verdict = AtomVerdict(
        atom=atom_text,
        links=[
            _link(
                atom="系统应支持ABC登录功能",
                element="支持ABC登录功能",
            )
        ],
    )

    validate_evidence(verdict, atom_text, {"login": element_text})

    assert verdict.links[0].relation == "satisfy"


def test_validate_refs_drops_unknown_elements() -> None:
    """候选集之外的 element 应被丢弃。"""
    candidates = [
        Candidate(
            element_id=uuid.uuid4(),
            element_key="login",
            score=0.9,
        )
    ]
    verdict = AtomVerdict(
        atom="系统应支持用户登录。",
        links=[
            _link(atom="系统应支持用户登录", element="登录模块支持用户登录"),
            _link(
                atom="系统应支持用户登录",
                element="未知模块",
                element_key="unknown",
            ),
        ],
    )

    validate_refs(verdict, candidates)

    assert [link.element for link in verdict.links] == ["login"]


def test_cross_domain_without_reason_downgraded() -> None:
    """跨域且无理由的 satisfy 应降级为 partial。"""
    verdict = AtomVerdict(
        atom="系统应支持用户登录。",
        links=[_link(atom="系统应支持用户登录", element="登录模块支持用户登录")],
    )

    apply_cross_domain_guard(
        verdict,
        atom_domain="平台",
        element_domains={"login": "降水仪"},
    )

    assert verdict.links[0].cross_domain is True
    assert verdict.links[0].relation == "partial"
    assert verdict.links[0].confidence <= 0.5


def test_cross_domain_with_reason_kept() -> None:
    """跨域但有充分理由且高置信度时保留 satisfy。"""
    link = _link(
        atom="系统应支持用户登录",
        element="登录模块支持用户登录",
    )
    link.rationale = "平台复用降水仪模块的登录接口，接口协议一致"
    verdict = AtomVerdict(atom="系统应支持用户登录。", links=[link])

    apply_cross_domain_guard(
        verdict,
        atom_domain="平台",
        element_domains={"login": "降水仪"},
    )

    assert verdict.links[0].cross_domain is True
    assert verdict.links[0].relation == "satisfy"


def test_same_domain_not_downgraded() -> None:
    """同域 satisfy 不受跨域守卫影响。"""
    verdict = AtomVerdict(
        atom="系统应支持用户登录。",
        links=[_link(atom="系统应支持用户登录", element="登录模块支持用户登录")],
    )

    apply_cross_domain_guard(
        verdict,
        atom_domain="平台",
        element_domains={"login": "平台"},
    )

    assert verdict.links[0].cross_domain is False
    assert verdict.links[0].relation == "satisfy"


def test_numeric_override() -> None:
    """0.7s 需求 vs 2s 设计应覆盖为 contradict。"""
    verdict = AtomVerdict(
        atom="登录响应时间应不超过0.7s。",
        links=[_link(atom="登录响应时间应不超过0.7s", element="响应时间2s")],
    )

    apply_numeric_override(
        verdict,
        "登录响应时间应不超过0.7s。",
        "登录响应时间为2s。",
    )

    assert verdict.links[0].relation == "contradict"
    assert verdict.links[0].confidence == 1.0
    assert "0.7s" in (verdict.links[0].rationale or "")


def test_protocol_override() -> None:
    """HTTPS 需求 vs HTTP 设计应覆盖为 contradict。"""
    verdict = AtomVerdict(
        atom="接口应采用HTTPS。",
        links=[_link(atom="接口应采用HTTPS", element="接口使用HTTP")],
    )

    apply_protocol_override(
        verdict,
        "接口应采用HTTPS。",
        "接口使用HTTP协议。",
    )

    assert verdict.links[0].relation == "contradict"
    assert "协议不兼容" in (verdict.links[0].rationale or "")


def test_placeholder_override() -> None:
    """设计字段仍是占位符应降级为 partial。"""
    verdict = AtomVerdict(
        atom="系统应提供登录接口。",
        links=[_link(atom="系统应提供登录接口", element="登录接口待补充")],
    )

    apply_placeholder_override(
        verdict,
        "系统应提供登录接口。",
        "登录接口待补充",
    )

    assert verdict.links[0].relation == "partial"
    assert verdict.links[0].confidence <= 0.3


def test_reverse_judge_messages() -> None:
    """反向判定提示词应包含三类结论。"""
    messages = build_reverse_judge_messages(
        {
            "element": {"element_key": "log", "name": "日志组件"},
            "units": [{"external_id": "REQ-1", "title": "登录"}],
        }
    )

    assert len(messages) == 2
    assert "has_basis" in messages[0]["content"]
    assert "platform" in messages[0]["content"]
    assert "no_basis" in messages[0]["content"]


def _requirement_unit(
    external_id: str,
    title: str,
    text: str,
) -> RequirementUnit:
    """构造需求单元。"""
    return RequirementUnit(
        analysis_id=uuid.uuid4(),
        unit_key=f"unit-{external_id}",
        external_id=external_id,
        title=title,
        description=text,
        raw_text=text,
        section_no="3.3",
    )


def _design_element(name: str, description: str) -> DesignElement:
    """构造设计要素。"""
    return DesignElement(
        analysis_id=uuid.uuid4(),
        element_key=f"module:{name}",
        kind="module",
        name=name,
        description=description,
        raw_text=description,
    )


def test_reverse_judgement_three_classes(real_llm) -> None:
    """has_basis / platform / no_basis 三类各一例。"""
    units = [
        _requirement_unit(
            "REQ-1",
            "用户登录",
            "系统应支持用户通过账号和密码登录。",
        )
    ]

    has_basis = judge_orphan_element(
        real_llm,
        _design_element("用户登录模块", "实现用户通过账号密码登录。"),
        units,
    )
    platform = judge_orphan_element(
        real_llm,
        _design_element(
            "日志采集组件",
            "提供统一的日志采集、存储和查询能力，供各业务模块复用。",
        ),
        units,
    )
    no_basis = judge_orphan_element(
        real_llm,
        _design_element("报表导出模块", "导出统计报表为 Excel 文件。"),
        units,
    )

    assert has_basis.verdict == "has_basis"
    assert has_basis.atom_ref == "REQ-1"
    assert platform.verdict == "platform"
    assert no_basis.verdict == "no_basis"
