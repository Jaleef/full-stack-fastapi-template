"""候选构造测试。"""

from __future__ import annotations

from sqlmodel import Session

from app.core.config import settings
from app.models import Analysis, AtomicRequirement, DesignElement
from app.services.mapping import build_candidates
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
