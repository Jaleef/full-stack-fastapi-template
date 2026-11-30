"""J1 API 请求模型测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.schemas import (
    ElementCreate,
    ElementUpdate,
    UnitCreate,
    UnitUpdate,
)
from app.domain import DesignKind


def test_unit_create_normalizes_and_defaults() -> None:
    """需求单元创建应去空白，并保留默认容器标记。"""
    payload = UnitCreate(
        external_id="REQ-001",
        title="登录需求",
        description="  系统应支持用户登录。  ",
    )

    assert payload.description == "系统应支持用户登录。"
    assert payload.external_id == "REQ-001"
    assert payload.is_container is False
    assert payload.raw_text is None


def test_unit_create_requires_description() -> None:
    """空描述或纯空白描述应拒绝。"""
    with pytest.raises(ValidationError):
        UnitCreate(description="")


def test_unit_update_is_optional() -> None:
    """更新模型允许只提交部分字段。"""
    update = UnitUpdate(description="新的描述")

    assert update.model_dump(exclude_unset=True) == {
        "description": "新的描述"
    }
    assert UnitUpdate().model_dump(exclude_unset=True) == {}


def test_element_create_validates_kind_and_name() -> None:
    """设计要素 kind 必须是已知枚举，名称不能为空。"""
    element = ElementCreate(
        kind="module",
        name="登录模块",
        description="处理用户登录。",
    )

    assert element.kind is DesignKind.MODULE
    assert element.fields == []
    assert element.attributes == {}

    with pytest.raises(ValidationError):
        ElementCreate(kind="unknown", name="非法类型")

    with pytest.raises(ValidationError):
        ElementCreate(kind="module", name="   ")


def test_element_update_allows_partial_fields() -> None:
    """设计要素更新支持局部提交。"""
    update = ElementUpdate(kind="submodule", parent_code="SYS-1")

    assert update.kind is DesignKind.SUBMODULE
    assert update.model_dump(exclude_unset=True) == {
        "kind": DesignKind.SUBMODULE,
        "parent_code": "SYS-1",
    }
    assert ElementUpdate().model_dump(exclude_unset=True) == {}


def test_element_create_normalizes_text_fields() -> None:
    """字符串字段应统一去除首尾空白。"""
    element = ElementCreate(
        kind="data_table",
        name="  用户信息表  ",
        code="  T-001  ",
        fields=[{"name": "id", "type": "int"}],
    )

    assert element.name == "用户信息表"
    assert element.code == "T-001"
    assert element.fields[0]["name"] == "id"
