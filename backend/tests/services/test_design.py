"""设计要素规则判定测试。"""

from __future__ import annotations

from app.domain import Block, BlockKind, DesignKind
from app.services.design import rule_kind


def _table(rows: list[list[str]]) -> Block:
    """构造一个表格块。"""
    return Block(
        kind=BlockKind.TABLE,
        text="",
        index=0,
        table=rows,
    )


def _paragraph(text: str) -> Block:
    """构造一个段落块。"""
    return Block(kind=BlockKind.PARAGRAPH, text=text, index=0)


def test_module_table() -> None:
    """模块设计表的第一列出现模块编号/名称时判 module。"""
    block = _table(
        [
            ["模块编号", "SYS-1"],
            ["模块名称", "登录模块"],
            ["功能描述", "用户登录"],
        ]
    )

    assert rule_kind(block) == DesignKind.MODULE


def test_data_table() -> None:
    """字段名称/字段类型表头判 data_table。"""
    block = _table(
        [
            ["编号", "字段名称", "字段含义", "字段类型"],
            ["1", "user_id", "用户编号", "varchar"],
        ]
    )

    assert rule_kind(block) == DesignKind.DATA_TABLE


def test_constraint_table() -> None:
    """环境/约束表头判 constraint。"""
    block = _table(
        [
            ["开发环境或相关约束项", "限制"],
            ["操作系统", "Linux"],
        ]
    )

    assert rule_kind(block) == DesignKind.CONSTRAINT


def test_page_by_section_title() -> None:
    """页面路径判 page。"""
    block = _paragraph("登录页面")

    assert rule_kind(block, "5.2 页面设计") == DesignKind.PAGE


def test_page_by_text() -> None:
    """没有章节上下文时，文本本身是页面设计也判 page。"""
    assert rule_kind(_paragraph("页面设计")) == DesignKind.PAGE


def test_unrelated_blocks() -> None:
    """普通段落和无关表格不判设计要素。"""
    assert rule_kind(_paragraph("系统应支持用户登录")) is None
    assert (
        rule_kind(
            _table(
                [
                    ["姓名", "日期", "修改原因", "版本"],
                    ["张三", "2025.1.1", "初稿", "V1.0"],
                ]
            )
        )
        is None
    )
