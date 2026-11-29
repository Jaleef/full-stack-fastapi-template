"""确定性规则框架测试。"""

from __future__ import annotations

import uuid

import pytest

from app.domain import Dimension, Severity
from app.models import RequirementUnit
from app.services.checks import (
    RULES,
    FindingDraft,
    RuleContext,
    check_parent_cross,
    check_parent_missing,
    check_unit_id_duplicates,
    make_fingerprint,
    register_builtin_rules,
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


def _unit(
    external_id: str,
    *,
    parent_external_id: str | None = None,
    domain: str | None = None,
    order_index: int = 0,
    unit_key: str | None = None,
) -> RequirementUnit:
    """构造一个需求单元。"""
    return RequirementUnit(
        analysis_id=uuid.uuid4(),
        unit_key=unit_key or f"unit-{external_id}",
        external_id=external_id,
        parent_external_id=parent_external_id,
        domain=domain,
        section_no="3.3",
        raw_text="需求描述",
        order_index=order_index,
    )


def test_parent_self_13_hits_via_run_rules() -> None:
    """13 个自引用单元应命中 13 条问题。"""
    units = [
        _unit(f"REQ-{index}", parent_external_id=f"REQ-{index}")
        for index in range(13)
    ]
    register_builtin_rules()

    findings = run_rules(RuleContext(units=units))

    assert len(findings) == 13
    assert all(item.code == "RQ-PARENT-SELF" for item in findings)


def test_unit_id_duplicates() -> None:
    """重复需求编号应聚成一条问题。"""
    context = RuleContext(
        units=[
            _unit("REQ-1", unit_key="u1"),
            _unit("REQ-1", unit_key="u2"),
            _unit("REQ-2", unit_key="u3"),
        ]
    )

    findings = check_unit_id_duplicates(context)

    assert len(findings) == 1
    assert findings[0].unit_refs == ["u1", "u2"]


def test_parent_missing() -> None:
    """父需求编号不存在应命中。"""
    context = RuleContext(
        units=[_unit("REQ-1", parent_external_id="REQ-404")]
    )

    findings = check_parent_missing(context)

    assert len(findings) == 1
    assert findings[0].code == "RQ-PARENT-MISSING"


def test_parent_cross_domain() -> None:
    """跨域父子关系应命中。"""
    parent = _unit(
        "REQ-1",
        domain="平台",
        order_index=2,
        unit_key="u1",
    )
    child = _unit(
        "REQ-2",
        parent_external_id="REQ-1",
        domain="降水仪",
        order_index=1,
        unit_key="u2",
    )

    findings = check_parent_cross(RuleContext(units=[parent, child]))

    assert len(findings) == 1
    assert "跨域" in (findings[0].detail or "")
    assert "前向引用" in (findings[0].detail or "")
