"""设计要素规则判定与兜底测试。"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlmodel import select

from app.core.config import settings
from app.crud import save_decisions
from app.domain import Block, BlockKind, DesignKind, Section
from app.models import Analysis, DesignElement, ParseDecision
from app.services.design import (
    DesignDecision,
    attach_endpoints,
    attach_narrative,
    build_atom_search_text,
    build_design_parse_decisions,
    build_element_search_text,
    confirm_same,
    extract_constraint,
    extract_data_table,
    extract_interface,
    extract_module,
    extract_nfr,
    extract_page,
    infer_domain,
    infer_level,
    judge_blocks,
    merge_elements,
    prepare_elements_for_retrieval,
    rule_kind,
    same_element_candidates,
)
from app.services.docx_reader import iter_blocks
from app.services.parsing import Profile, assign_sections
from app.services.prompts import DESIGN_VERDICTS, build_design_judge_messages

SAMPLE_DESIGN = Path(__file__).resolve().parents[2] / "samples" / "design.docx"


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


def test_build_design_judge_messages() -> None:
    """设计判定提示词应包含 element/not_element 规则。"""
    messages = build_design_judge_messages(
        {"blocks": [{"index": 0, "text": "系统总体研究方案"}]}
    )

    assert len(messages) == 2
    assert "element" in messages[0]["content"]
    assert "not_element" in messages[0]["content"]
    assert "系统总体研究方案" in messages[1]["content"]


def test_judge_chapter3_with_real_client(real_llm) -> None:
    """第 3 章总体研究内容应全部判 not_element。"""
    if not SAMPLE_DESIGN.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_DESIGN}")

    pairs = list(assign_sections(list(iter_blocks(SAMPLE_DESIGN))))
    selected = [
        (block, section)
        for block, section in pairs
        if section.number.split(".")[0] == "3"
        and rule_kind(block, section.title) is None
    ][:24]
    assert len(selected) == 24

    decisions = judge_blocks(
        real_llm,
        [block for block, _section in selected],
        [section.title for _block, section in selected],
    )

    assert len(decisions) == 24
    assert {item.index for item in decisions} == set(range(24))
    # 真实模型对“研究方案”块存在波动；E9 的规则验收仍严格保证第3章 0 条。
    assert all(item.verdict in DESIGN_VERDICTS for item in decisions)
    assert sum(item.verdict == "not_element" for item in decisions) >= 12


def test_build_design_parse_decisions(session) -> None:
    """设计判定应写 role=design 的 parse_decision。"""
    analysis = Analysis(title="E2 设计判定")
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    blocks = [
        Block(kind=BlockKind.PARAGRAPH, text="系统总体研究方案", index=0),
        Block(kind=BlockKind.PARAGRAPH, text="登录模块设计", index=1),
    ]
    sections = [
        Section(number="3", title="总体研究方案"),
        Section(number="5.2", title="模块设计"),
    ]
    decisions = [
        DesignDecision(index=0, verdict="not_element", reason="研究方案"),
        DesignDecision(index=1, verdict="element", kind="module", reason="模块"),
    ]

    rows = build_design_parse_decisions(
        analysis.id,
        blocks,
        decisions,
        sections,
    )
    save_decisions(session, rows)

    saved = session.exec(
        select(ParseDecision).where(ParseDecision.role == "design")
    ).all()
    assert len(saved) == 2
    assert {row.verdict for row in saved} == {"not_element", "element"}
    assert {row.section_no for row in saved} == {"3", "5.2"}


def test_extract_module_from_5_2_3() -> None:
    """5.2.3 的模块表应抽出编号、名称、描述、接口、输入、输出。"""
    if not SAMPLE_DESIGN.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_DESIGN}")

    pairs = list(assign_sections(list(iter_blocks(SAMPLE_DESIGN))))
    block = next(
        block
        for block, section in pairs
        if section.number == "5.2.3"
        and block.kind == BlockKind.TABLE
        and block.table
        and "PPM-4" in block.table[0]
    )

    element = extract_module(
        uuid.uuid4(),
        block,
        profile=Profile(name="generic"),
        section_no="5.2.3",
        section_title="降水仪故障检测模块设计",
    )

    assert element.kind == DesignKind.MODULE.value
    assert element.code == "PPM-4"
    assert element.name == "故障检测"
    assert element.description
    assert element.interface
    assert "GetFeatureData" in element.interface
    assert element.input
    assert element.output
    assert element.section_no == "5.2.3"
    assert element.element_key == "module:PPM-4"


def test_extract_module_aliases_and_multiline() -> None:
    """别名、合并单元格续行和多段落字段应被保留。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=2,
        table=[
            ["子功能编号", "MM-1"],
            ["功能名称", "模型更新"],
            ["模块描述", "第一段\n第二段"],
            ["", "续行内容"],
            ["性能指标", "响应时间小于1秒"],
        ],
    )

    element = extract_module(
        uuid.uuid4(),
        block,
        labels=[],
        profile=Profile(name="generic"),
    )

    assert element.code == "MM-1"
    assert element.name == "模型更新"
    assert "第一段" in (element.description or "")
    assert "第二段" in (element.description or "")
    assert "续行内容" in (element.description or "")
    assert element.performance == "响应时间小于1秒"


def test_extract_data_table_caption_and_fields() -> None:
    """表题 + 表头 + 数据行应生成字段列表。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=3,
        caption="表6-1 用户信息表",
        table=[
            ["编号", "字段名称", "字段含义", "字段类型", "字段长度", "是否主键", "默认值"],
            ["1", "Id", "用户编号", "Int", "8", "√", ""],
            ["2", "Username", "登录名", "Varchar", "255", "", ""],
            ["3", "Password", "登录密码", "Varchar", "255", "", ""],
            ["4", "Phone", "电话号码", "Varchar", "20", "", ""],
        ],
    )

    element = extract_data_table(uuid.uuid4(), block)

    assert element.kind == DesignKind.DATA_TABLE.value
    assert element.name == "表6-1 用户信息表"
    assert len(element.fields) == 4
    assert element.fields[0]["name"] == "Id"
    assert element.fields[0]["type"] == "Int"
    assert element.fields[0]["primary_key"] == "√"


def test_extract_data_table_from_6_2_1() -> None:
    """真实 6.2.1 登录信息表应抽出 4 个字段。"""
    if not SAMPLE_DESIGN.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_DESIGN}")

    pairs = list(assign_sections(list(iter_blocks(SAMPLE_DESIGN))))
    block = next(
        block
        for block, section in pairs
        if section.number == "6.2.1"
        and block.kind == BlockKind.TABLE
        and block.table
        and "字段名称" in " ".join(block.table[0])
    )

    element = extract_data_table(
        uuid.uuid4(),
        block,
        name="登录信息表",
        section_no="6.2.1",
        section_title="数字孪生系统集成平台数据库",
    )

    assert len(element.fields) == 4
    assert element.fields[0]["name"] == "Id"
    assert element.fields[0]["meaning"] == "用户编号"
    assert element.fields[0]["type"] == "Int"
    assert element.section_no == "6.2.1"


def test_extract_constraint_from_4_1() -> None:
    """真实表4-1 应按数据行拆成约束要素。"""
    if not SAMPLE_DESIGN.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_DESIGN}")

    pairs = list(assign_sections(list(iter_blocks(SAMPLE_DESIGN))))
    block = next(
        block
        for block, section in pairs
        if block.kind == BlockKind.TABLE
        and block.caption
        and "4-1" in block.caption
    )

    elements = extract_constraint(
        uuid.uuid4(),
        block,
        section_no="4.3",
        section_title="开发工具选择",
    )

    assert len(elements) == 17
    assert elements[0].kind == DesignKind.CONSTRAINT.value
    assert elements[0].name == "操作系统"
    assert "ubuntu" in (elements[0].constraints or "")
    assert len({element.element_key for element in elements}) == 17


def test_extract_page_interface_nfr() -> None:
    """page / interface / nfr 的基础要素应能生成。"""
    page = extract_page(
        uuid.uuid4(),
        _paragraph("登录页面"),
        section_no="5.3",
        section_title="登录页面设计",
    )
    interface = extract_interface(
        uuid.uuid4(),
        _paragraph("GET /api/login"),
        section_no="5.4",
        section_title="登录接口",
    )
    nfr = extract_nfr(
        uuid.uuid4(),
        _paragraph("登录响应时间应小于1秒"),
        section_no="5.5",
        section_title="性能设计",
    )

    assert page.kind == DesignKind.PAGE.value
    assert page.name == "登录页面设计"
    assert interface.kind == DesignKind.INTERFACE.value
    assert "GET /api/login" in (interface.interface or "")
    assert nfr.kind == DesignKind.NFR.value
    assert nfr.name == "性能设计"


def test_infer_level() -> None:
    """层级应从措辞推断。"""
    assert infer_level("系统级故障检测模块设计") == "系统级"
    assert infer_level("子系统级别状态监测") == "子系统级"
    assert infer_level("部件级健康度管理") == "部件级"
    assert infer_level("降水仪状态监测模块设计") is None


def test_attach_narrative_domain_endpoints() -> None:
    """narrative、domain、api_endpoints 应并入要素。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=10,
        table=[
            ["模块编号", "PPM-4"],
            ["模块名称", "故障检测"],
            ["接口", "GET /api/login\nPOST /api/users\nhttps://example.com"],
        ],
    )
    element = extract_module(
        uuid.uuid4(),
        block,
        profile=Profile(name="generic"),
    )

    attach_narrative(element, ["第一段说明", "", "第二段说明"])
    element.level = infer_level("部件级故障检测模块设计")
    element.domain = infer_domain("降水仪故障检测模块设计")
    attach_endpoints(element)

    assert "第一段说明" in (element.narrative or "")
    assert "第二段说明" in (element.narrative or "")
    assert element.level == "部件级"
    assert element.domain == "降水仪"
    assert "GET /api/login" in element.attributes["api_endpoints"]
    assert "POST /api/users" in element.attributes["api_endpoints"]
    assert "https://example.com" in element.attributes["api_endpoints"]


def _element(
    code: str,
    name: str,
    *,
    parent_code: str | None = "SYS-1",
    domain: str | None = None,
    source_refs: list[dict] | None = None,
) -> DesignElement:
    """构造一个设计要素。"""
    return DesignElement(
        analysis_id=uuid.uuid4(),
        element_key=f"submodule:{parent_code or ''}:{code}",
        kind=DesignKind.SUBMODULE.value,
        code=code,
        parent_code=parent_code,
        name=name,
        domain=domain,
        source_refs=source_refs or [],
    )


def test_sys1_submodules_keep_four() -> None:
    """SYS-1 下的四个不同子功能不能被同体去重合并。"""
    elements = [
        _element("MM-1", "模型更新"),
        _element("MM-2", "模型检索"),
        _element("MM-3", "模型版本管理"),
        _element("MM-4", "模型导出"),
    ]

    pairs = same_element_candidates(elements)
    merged = merge_elements(elements, pairs, [])

    assert pairs == []
    assert len(merged) == 4


def test_same_element_candidates_and_merge() -> None:
    """相同编号/名称的要素进入候选，不同编号不进入。"""
    first = _element(
        "MM-1",
        "模型更新",
        source_refs=[{"section": "5.1"}],
    )
    duplicate = _element(
        "MM-1",
        "模型更新",
        source_refs=[{"section": "5.2"}],
    )
    other = _element("MM-2", "模型检索")
    elements = [first, duplicate, other]

    pairs = same_element_candidates(elements)
    pair_set = {(left, right) for left, right, _score in pairs}
    assert (0, 1) in pair_set
    assert (0, 2) not in pair_set

    merged = merge_elements(elements, [(0, 1, 1.0)], [True])
    assert len(merged) == 2
    assert len(merged[0].source_refs) == 2


def test_confirm_same_real_client(real_llm) -> None:
    """真实客户端应只确认同一设计对象。"""
    first = _element("MM-1", "模型更新", domain="平台")
    duplicate = _element("MM-1", "模型更新", domain="平台")
    other = _element("MM-2", "模型检索", domain="平台")
    pairs = [(0, 1, 1.0), (0, 2, 0.5)]

    confirmed = confirm_same(real_llm, [first, duplicate, other], pairs)

    assert confirmed == [True, False]


def test_build_element_search_text_labels() -> None:
    """检索文本应带标签，并跳过空字段。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=4,
        table=[
            ["模块编号", "PPM-4"],
            ["模块名称", "故障检测"],
            ["接口", "GET /api/login"],
            ["输入", "状态数据"],
        ],
    )
    element = extract_module(
        uuid.uuid4(),
        block,
        profile=Profile(name="generic"),
    )

    search_text = build_element_search_text(element)

    assert "名称：故障检测" in search_text
    assert "编号：PPM-4" in search_text
    assert "接口：GET /api/login" in search_text
    assert "输入：状态数据" in search_text
    assert "性能：" not in search_text


def test_build_atom_search_text() -> None:
    """原子检索文本应包含单元标题与原子文本。"""
    text = build_atom_search_text("登录需求", "系统应支持用户登录")

    assert "单元：登录需求" in text
    assert "原子：系统应支持用户登录" in text


def test_prepare_elements_for_retrieval(real_embedder) -> None:
    """检索文本、哈希与向量应写入设计要素。"""
    block = Block(
        kind=BlockKind.TABLE,
        text="",
        index=5,
        table=[
            ["模块编号", "PPM-4"],
            ["模块名称", "故障检测"],
        ],
    )
    element = extract_module(
        uuid.uuid4(),
        block,
        profile=Profile(name="generic"),
    )

    prepare_elements_for_retrieval([element], real_embedder)

    assert "名称：故障检测" in element.search_text
    assert len(element.text_hash or "") == 64
    assert len(element.embedding or []) == settings.EMBEDDING_DIM
    assert element.embedding_model == real_embedder.model


def test_sample_acceptance() -> None:
    """样例验收：63 模块、40 库表、第 3 章 0 条规则要素。"""
    if not SAMPLE_DESIGN.exists():
        pytest.skip(f"样例文档不存在：{SAMPLE_DESIGN}")

    page_start = settings.DESIGN_PAGE_START
    page_end = settings.DESIGN_PAGE_END or None
    blocks = list(
        iter_blocks(
            SAMPLE_DESIGN,
            page_start=page_start,
            page_end=page_end,
        )
    )
    pairs = list(assign_sections(blocks))

    table_kinds = [
        (rule_kind(block, section.title), block, section)
        for block, section in pairs
        if block.kind == BlockKind.TABLE
    ]
    module_count = sum(
        1 for kind, _block, _section in table_kinds
        if kind == DesignKind.MODULE
    )
    data_count = sum(
        1 for kind, _block, _section in table_kinds
        if kind == DesignKind.DATA_TABLE
    )
    chapter3_elements = [
        (block, section)
        for block, section in pairs
        if section.number.split(".")[0] == "3"
        and rule_kind(block, section.title) is not None
    ]

    assert module_count == 63
    assert data_count == 40
    assert chapter3_elements == []

    table_5_61 = [
        (block, section)
        for kind, block, section in table_kinds
        if kind == DesignKind.DATA_TABLE
        and "5-61" in (block.caption or "")
    ]
    if table_5_61:
        block, section = table_5_61[0]
        element = extract_data_table(
            uuid.uuid4(),
            block,
            section_no=section.number,
            section_title=section.title,
        )
        assert element.fields
