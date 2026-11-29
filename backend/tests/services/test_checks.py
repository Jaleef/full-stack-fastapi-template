"""确定性规则框架测试。"""

from __future__ import annotations

import pytest

from app.domain import Dimension, Severity
from app.services.checks import (
    RULES,
    FindingDraft,
    make_fingerprint,
    register_rule,
    run_rules,
)


@pytest.fixture(autouse=True)
def _clear_rules():
    """每个用例使用空规则表。"""
    RULES.clear()
    yield
    RULES.clear()


def _finding(
    code: str = "RQ-PARENT-SELF",
    unit_refs: list[str] | None = None,
) -> FindingDraft:
    """构造一条问题草稿。"""
    return FindingDraft(
        code=code,
        dimension=Dimension.STRUCTURAL,
        severity=Severity.MAJOR,
        title="父需求指向自身",
        unit_refs=unit_refs or ["REQ-1"],
    )


def test_duplicate_rules_aggregate_to_one() -> None:
    """两条规则返回同一问题时只保留一条。"""
    @register_rule("RQ-PARENT-SELF", Dimension.STRUCTURAL, Severity.MAJOR)
    def first(_context):
        return [_finding()]

    @register_rule("RQ-PARENT-SELF", Dimension.STRUCTURAL, Severity.MAJOR)
    def second(_context):
        return [_finding()]

    findings = run_rules(None)

    assert len(findings) == 1
    assert findings[0].fingerprint


def test_fingerprint_is_order_independent() -> None:
    """指纹不受引用顺序影响。"""
    first = _finding(unit_refs=["REQ-1", "REQ-2"])
    second = _finding(unit_refs=["REQ-2", "REQ-1"])

    assert make_fingerprint(first) == make_fingerprint(second)


def test_different_refs_are_not_aggregated() -> None:
    """引用不同的问题不能合并。"""
    @register_rule("RQ-PARENT-SELF", Dimension.STRUCTURAL, Severity.MAJOR)
    def rule(_context):
        return [
            _finding(unit_refs=["REQ-1"]),
            _finding(unit_refs=["REQ-2"]),
        ]

    findings = run_rules(None)

    assert len(findings) == 2
    assert len({item.fingerprint for item in findings}) == 2


def test_duplicate_evidence_is_merged() -> None:
    """重复规则的证据和引用会并入第一条。"""
    first = _finding()
    first.evidence.append({"text": "证据1"})
    second = _finding()
    second.evidence.append({"text": "证据2"})

    @register_rule("RQ-PARENT-SELF", Dimension.STRUCTURAL, Severity.MAJOR)
    def rule_a(_context):
        return [first]

    @register_rule("RQ-PARENT-SELF", Dimension.STRUCTURAL, Severity.MAJOR)
    def rule_b(_context):
        return [second]

    findings = run_rules(None)

    assert len(findings) == 1
    assert len(findings[0].evidence) == 2
    assert findings[0].unit_refs == ["REQ-1"]
