"""设计要素：表格全收、正文 LLM 判定、图片/图题/公式忽略。"""

from __future__ import annotations

import uuid

from app.domain import Block, BlockKind, Section
from app.services.design import DesignDecision
from app.services.pipeline import _iter_elements, _read_elements


def _section() -> Section:
    return Section(number="5.1", title="模型管理", level=2, path=["5 详细设计"])


def test_tables_are_elements_and_codes_are_ignored() -> None:
    """每个表格生成一个要素，模块编号/子功能编号不进入字段。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=1,
        table=[
            ["模块编号", "SYS-1"],
            ["子功能编号", "MM-1"],
            ["功能名称", "模型更新"],
            ["功能描述", "提供模型更新能力"],
            ["接口", "Bool updateModel(File file);"],
        ],
    )
    elements = _read_elements([(block, _section())], uuid.uuid4())

    assert len(elements) == 1
    element = elements[0]
    assert element.kind == "module"
    assert element.code is None
    assert element.parent_code is None
    assert element.name == "模型更新"
    assert element.description == "提供模型更新能力"
    assert element.interface == "Bool updateModel(File file);"
    assert element.raw_text


def test_images_captions_formulas_are_ignored() -> None:
    """图片、图题、公式不生成设计要素。"""
    blocks = [
        Block(kind=BlockKind.IMAGE, text="", index=1),
        Block(kind=BlockKind.CAPTION, text="图 5-1 系统架构", index=2),
        Block(kind=BlockKind.FORMULA, text="E=mc^2", index=3),
    ]
    elements = _read_elements(
        [(block, _section()) for block in blocks],
        uuid.uuid4(),
    )

    assert elements == []


def test_text_is_sent_to_llm_and_kept_when_element(monkeypatch) -> None:
    """正文只有 LLM 判定为 element 时才生成设计要素。"""
    paragraph = Block(
        kind=BlockKind.PARAGRAPH,
        index=4,
        text="模型管理模块负责模型上传、更新和检索。",
    )

    def fake_judge(_client, blocks, _titles, batch_size=12, force=False):
        assert batch_size == 12
        assert force is True
        assert len(blocks) == 1
        return [
            DesignDecision(
                index=0,
                verdict="element",
                kind="module",
                reason="描述具体模块",
                confidence=0.9,
            )
        ]

    monkeypatch.setattr("app.services.pipeline.judge_blocks", fake_judge)

    elements = _read_elements(
        [(paragraph, _section())],
        uuid.uuid4(),
        client=object(),
    )

    assert len(elements) == 1
    assert elements[0].kind == "module"
    assert elements[0].description == paragraph.text


def test_design_elements_are_yielded_in_batches() -> None:
    """设计要素应按批次产出，便于逐批写库和前端刷新。"""
    pairs = []
    for index in range(3):
        pairs.append(
            (
                Block(
                    kind=BlockKind.TABLE,
                    text="",
                    index=index,
                    table=[
                        ["功能名称", f"模块 {index}"],
                        ["功能描述", f"描述 {index}"],
                    ],
                ),
                _section(),
            )
        )

    batches = list(
        _iter_elements(
            pairs,
            uuid.uuid4(),
            client=None,
            batch_size=2,
        )
    )

    assert [len(batch) for batch in batches] == [2, 1]
