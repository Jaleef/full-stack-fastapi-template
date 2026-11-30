"""API 请求模型与输入校验。

这些模型只定义“客户端可以提交什么”，不直接绑定数据库表；
路由层负责归属校验、默认值与持久化。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain import DesignKind


class UnitCreate(BaseModel):
    """新建需求单元。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    external_id: str | None = Field(default=None, max_length=128)
    parent_external_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=512)
    description: str = Field(min_length=1)
    raw_text: str | None = None
    category: str | None = Field(default=None, max_length=32)
    domain: str | None = Field(default=None, max_length=64)
    section_no: str | None = Field(default=None, max_length=64)
    section_title: str | None = Field(default=None, max_length=512)
    is_container: bool = False


class UnitUpdate(BaseModel):
    """更新需求单元；所有字段可选。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    external_id: str | None = Field(default=None, max_length=128)
    parent_external_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=512)
    description: str | None = Field(default=None, min_length=1)
    raw_text: str | None = None
    category: str | None = Field(default=None, max_length=32)
    domain: str | None = Field(default=None, max_length=64)
    section_no: str | None = Field(default=None, max_length=64)
    section_title: str | None = Field(default=None, max_length=512)
    is_container: bool | None = None


class ElementCreate(BaseModel):
    """新建设计要素。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    kind: DesignKind
    name: str = Field(min_length=1, max_length=512)
    code: str | None = Field(default=None, max_length=64)
    parent_code: str | None = Field(default=None, max_length=64)
    level: str | None = Field(default=None, max_length=32)
    domain: str | None = Field(default=None, max_length=64)
    section_no: str | None = Field(default=None, max_length=64)
    section_title: str | None = Field(default=None, max_length=512)
    caption: str | None = Field(default=None, max_length=512)
    description: str | None = None
    interface: str | None = None
    input: str | None = None
    output: str | None = None
    performance: str | None = None
    constraints: str | None = None
    test_points: str | None = None
    narrative: str | None = None
    fields: list[dict[str, Any]] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    raw_text: str | None = None


class ElementUpdate(BaseModel):
    """更新设计要素；所有字段可选。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    kind: DesignKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=512)
    code: str | None = Field(default=None, max_length=64)
    parent_code: str | None = Field(default=None, max_length=64)
    level: str | None = Field(default=None, max_length=32)
    domain: str | None = Field(default=None, max_length=64)
    section_no: str | None = Field(default=None, max_length=64)
    section_title: str | None = Field(default=None, max_length=512)
    caption: str | None = Field(default=None, max_length=512)
    description: str | None = None
    interface: str | None = None
    input: str | None = None
    output: str | None = None
    performance: str | None = None
    constraints: str | None = None
    test_points: str | None = None
    narrative: str | None = None
    fields: list[dict[str, Any]] | None = None
    attributes: dict[str, Any] | None = None
    raw_text: str | None = None
