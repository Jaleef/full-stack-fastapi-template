"""设计文档抽取：块判定、字段抽取、关联合并与去重。"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from difflib import SequenceMatcher

from pydantic import BaseModel

from app.domain import Block, BlockKind, DesignKind, Section
from app.models import DesignElement, ParseDecision
from app.services.llm import EmbeddingClient, LLMClient
from app.services.parsing import Profile
from app.services.prompts import (
    DESIGN_VERDICTS,
    SAME_ELEMENT_VERDICTS,
    build_design_judge_messages,
    build_same_element_messages,
)


def _norm(text: str) -> str:
    """去掉空白，便于表头匹配。"""
    return re.sub(r"\s+", "", text or "")


def _match_alias(
    label: str,
    aliases: dict[str, tuple[str, ...]],
) -> str | None:
    """先精确匹配别名，再退回包含匹配。"""
    normalized = _norm(label)
    for key, names in aliases.items():
        if normalized in names:
            return key
    for key, names in aliases.items():
        if any(name in normalized for name in names):
            return key
    return None


def rule_kind(
    block: Block,
    section_title: str = "",
) -> DesignKind | None:
    """结构特征明显时直接返回要素类型。"""
    if block.kind == BlockKind.TABLE and block.table:
        rows = block.table
        header = " ".join(_norm(cell) for cell in rows[0])
        header_lower = header.lower()

        if "字段名称" in header or "字段类型" in header:
            return DesignKind.DATA_TABLE
        if "fieldname" in header_lower or "fieldtype" in header_lower:
            return DesignKind.DATA_TABLE
        if "key" in header_lower and "index" in header_lower:
            return DesignKind.DATA_TABLE
        if any(key in header for key in ("约束", "开发环境", "限制")):
            return DesignKind.CONSTRAINT
        if any(
            key in header_lower
            for key in ("constraint", "environment", "limitation")
        ):
            return DesignKind.CONSTRAINT

        first_column = " ".join(
            _norm(row[0]) for row in rows[:8] if row
        )
        first_lower = first_column.lower()
        if any(
            key in first_column
            for key in (
                "模块编号",
                "子模块编号",
                "子功能编号",
                "模块名称",
                "功能名称",
            )
        ):
            return DesignKind.MODULE
        if any(
            key in first_lower
            for key in (
                "moduleid",
                "submoduleid",
                "functionid",
                "modulename",
                "functionname",
            )
        ):
            return DesignKind.MODULE

        return None

    if block.kind == BlockKind.PARAGRAPH:
        title = _norm(section_title)
        text = _norm(block.text)
        if re.search(r"(页面|界面)", title):
            return DesignKind.PAGE
        if re.search(r"^(页面|界面).{0,12}(设计|描述|说明)?$", text):
            return DesignKind.PAGE

    return None


class DesignDecision(BaseModel):
    """一个候选块的设计要素判定结果。"""

    index: int
    verdict: str
    kind: str | None = None
    reason: str | None = None
    confidence: float | None = None


MODULE_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("模块编号", "功能编号", "ModuleID", "FunctionID"),
    "subcode": (
        "子模块编号",
        "子功能编号",
        "子功能代码",
        "SubmoduleID",
        "SubModuleID",
        "SubID",
    ),
    "name": (
        "模块名称",
        "子模块名称",
        "功能名称",
        "模块名",
        "ModuleName",
        "FunctionName",
        "Name",
    ),
    "description": (
        "功能描述",
        "模块描述",
        "描述",
        "功能说明",
        "Description",
        "FunctionDescription",
        "ModuleDescription",
        "Purpose",
    ),
    "interface": ("接口", "接口名称", "接口定义", "Interface", "API"),
    "input": ("输入", "输入项", "输入参数", "Input", "Inputs"),
    "output": ("输出", "输出项", "输出参数", "Output", "Outputs"),
    "performance": (
        "性能",
        "性能指标",
        "性能要求",
        "Performance",
        "PerformanceRequirement",
    ),
    "constraints": (
        "限制条件",
        "约束",
        "约束条件",
        "限制",
        "Constraints",
        "Constraint",
        "Limitations",
    ),
    "test_points": (
        "测试要点",
        "测试规程",
        "测试要求",
        "TestPoints",
        "TestProcedure",
    ),
}

DATA_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "index": (
        "编号",
        "序号",
        "Index",
        "索引",
        "No",
        "No.",
        "Number",
    ),
    "name": ("字段名称", "字段名", "FieldName", "Field"),
    "key": ("Key", "文件键"),
    "full_name": ("全称", "完整名称", "FullName"),
    "meaning": (
        "字段含义",
        "字段说明",
        "含义",
        "FieldMeaning",
        "Description",
        "Meaning",
    ),
    "type": ("字段类型", "类型", "FieldType", "Type"),
    "length": ("字段长度", "长度", "Length"),
    "primary_key": (
        "是否主键",
        "主键",
        "PrimaryKey",
        "PK",
    ),
    "default": ("默认值", "Default"),
    "nullable": (
        "是否为空",
        "允许空",
        "是否可空",
        "Nullable",
        "AllowNull",
    ),
}


def judge_blocks(
    client: LLMClient,
    blocks: list[Block],
    section_titles: list[str] | None = None,
    batch_size: int = 12,
    force: bool = False,
) -> list[DesignDecision]:
    """用模型判定结构特征不明显的块。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    if not blocks:
        return []

    titles = section_titles or [""] * len(blocks)
    unknown = [
        (index, block)
        for index, block in enumerate(blocks)
        if force
        or rule_kind(block, titles[index] if index < len(titles) else "")
        is None
    ]
    if not unknown:
        return []

    decisions: list[DesignDecision] = []
    for offset in range(0, len(unknown), batch_size):
        batch = unknown[offset : offset + batch_size]
        payload = {
            "blocks": [
                {
                    "index": local_index,
                    "text": block.text or block.caption or "",
                    "context": (
                        f"章节：{titles[global_index]}"
                        if global_index < len(titles) and titles[global_index]
                        else ""
                    ),
                }
                for local_index, (global_index, block) in enumerate(batch)
            ]
        }
        messages = build_design_judge_messages(payload)
        response = client.chat_json(
            messages[0]["content"],
            messages[1]["content"],
        )

        items = response.get("decisions")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                local_index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= local_index < len(batch):
                continue

            verdict = str(item.get("verdict") or "").strip().lower()
            if verdict not in DESIGN_VERDICTS:
                continue

            kind = item.get("kind")
            if kind is not None:
                kind = str(kind).strip().lower()
                if kind not in {item.value for item in DesignKind}:
                    kind = None

            confidence = item.get("confidence")
            if confidence is not None:
                try:
                    confidence = max(0.0, min(1.0, float(confidence)))
                except (TypeError, ValueError):
                    confidence = None

            global_index = batch[local_index][0]
            decisions.append(
                DesignDecision(
                    index=global_index,
                    verdict=verdict,
                    kind=kind if verdict == "element" else None,
                    reason=str(item.get("reason") or "").strip() or None,
                    confidence=confidence,
                )
            )

    decisions.sort(key=lambda item: item.index)
    return decisions


def build_design_parse_decisions(
    analysis_id,
    blocks: list[Block],
    decisions: list[DesignDecision],
    sections: list[Section] | None = None,
) -> list[ParseDecision]:
    """把设计判定结果转成 parse_decision 行。"""
    by_index = {decision.index: decision for decision in decisions}
    rows: list[ParseDecision] = []

    for order, block in enumerate(blocks):
        decision = by_index.get(order)
        if decision is None:
            continue
        section = (
            sections[order]
            if sections is not None and order < len(sections)
            else Section()
        )
        rows.append(
            ParseDecision(
                analysis_id=analysis_id,
                role="design",
                block_index=block.index,
                section_no=section.number or None,
                section_title=section.title or None,
                text=block.text or block.caption or "",
                verdict=decision.verdict,
                kind=decision.kind,
                reason=decision.reason[:512] if decision.reason else None,
                confidence=decision.confidence,
                order_index=order,
            )
        )

    return rows


def extract_module(
    analysis_id: uuid.UUID,
    block: Block,
    labels: list[str] | None = None,
    profile: Profile | None = None,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """从模块设计表抽取一个模块要素。"""
    _ = labels  # 保留参数，兼容后续按画像传入表头标签

    aliases = dict(MODULE_FIELD_ALIASES)
    if profile is not None:
        aliases.update(profile.element_fields or {})

    fields: dict[str, str] = {}
    last_key: str | None = None
    raw_lines: list[str] = []

    for row in block.table or []:
        if not row:
            continue
        label = _norm(row[0])
        value = "\n".join(part for part in row[1:] if part).strip()
        if label:
            matched = _match_alias(label, aliases)
            if matched is not None:
                if value:
                    fields[matched] = (
                        f"{fields[matched]}\n{value}"
                        if matched in fields
                        else value
                    )
                last_key = matched
            else:
                last_key = None
        elif value and last_key is not None:
            fields[last_key] = (
                f"{fields[last_key]}\n{value}"
                if last_key in fields
                else value
            )

        if label or value:
            raw_lines.append(f"{label}: {value}".strip(": "))

    code = fields.get("code")
    subcode = fields.get("subcode")
    parent_code = code if subcode else None
    final_code = subcode or code
    name = fields.get("name") or final_code or "未命名模块"
    kind = (
        DesignKind.SUBMODULE if subcode else DesignKind.MODULE
    )
    element_key = (
        f"submodule:{parent_code or ''}:{final_code}"
        if subcode
        else f"module:{final_code or block.index}"
    )

    return DesignElement(
        analysis_id=analysis_id,
        element_key=element_key,
        kind=kind.value,
        code=final_code or None,
        parent_code=parent_code,
        name=name,
        section_no=section_no,
        section_title=section_title,
        caption=block.caption,
        description=fields.get("description"),
        interface=fields.get("interface"),
        input=fields.get("input"),
        output=fields.get("output"),
        performance=fields.get("performance"),
        constraints=fields.get("constraints"),
        test_points=fields.get("test_points"),
        raw_text="\n".join(raw_lines),
        order_index=block.index,
    )


def extract_data_table(
    analysis_id: uuid.UUID,
    block: Block,
    name: str | None = None,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """抽取数据库表要素及其字段定义。"""
    rows = block.table or []
    if not rows:
        return DesignElement(
            analysis_id=analysis_id,
            element_key=f"data_table:{block.index}",
            kind=DesignKind.DATA_TABLE.value,
            name=name or block.caption or section_title or "未命名数据表",
            section_no=section_no,
            section_title=section_title,
            caption=block.caption,
            order_index=block.index,
        )

    header = rows[0]
    columns: dict[str, int] = {}
    for position, label in enumerate(header):
        normalized = _norm(label)
        matched = _match_alias(normalized, DATA_FIELD_ALIASES)
        if matched is not None and matched not in columns:
            columns[matched] = position

    fields: list[dict[str, str]] = []
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        item = {
            key: row[position].strip()
            for key, position in columns.items()
            if position < len(row) and row[position].strip()
        }
        if item:
            fields.append(item)

    table_name = (
        name
        or block.caption
        or section_title
        or "未命名数据表"
    )
    raw_text = "\n".join(
        " | ".join(cell for cell in row) for row in rows
    )

    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"data_table:{table_name}",
        kind=DesignKind.DATA_TABLE.value,
        name=table_name,
        section_no=section_no,
        section_title=section_title,
        caption=block.caption,
        description=section_title,
        fields=fields,
        raw_text=raw_text,
        order_index=block.index,
    )


def extract_page(
    analysis_id: uuid.UUID,
    block: Block,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """从页面设计小节抽取页面要素。"""
    name = section_title or block.text[:100] or "未命名页面"
    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"page:{section_no or block.index}:{block.index}",
        kind=DesignKind.PAGE.value,
        name=name,
        section_no=section_no,
        section_title=section_title,
        description=block.text or None,
        raw_text=block.text,
        order_index=block.index,
    )


def extract_constraint(
    analysis_id: uuid.UUID,
    block: Block,
    section_no: str | None = None,
    section_title: str | None = None,
) -> list[DesignElement]:
    """把技术选型或环境约束表按行拆成要素。"""
    rows = block.table or []
    elements: list[DesignElement] = []

    for row_index, row in enumerate(rows[1:], start=1):
        if not row:
            continue
        label = row[0].strip()
        value = " ".join(
            cell.strip() for cell in row[1:] if cell.strip()
        ).strip()
        if not label and not value:
            continue

        name = label or f"约束{row_index}"
        text = f"{name}: {value}".strip(": ")
        elements.append(
            DesignElement(
                analysis_id=analysis_id,
                element_key=(
                    f"constraint:{section_no or block.index}:{row_index}"
                ),
                kind=DesignKind.CONSTRAINT.value,
                name=name,
                section_no=section_no,
                section_title=section_title,
                caption=block.caption,
                description=text,
                constraints=value or None,
                raw_text=text,
                order_index=block.index * 100 + row_index,
            )
        )

    return elements


def extract_table_element(
    analysis_id: uuid.UUID,
    block: Block,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """把所有设计表按一个设计要素抽取，忽略模块/子功能编号。"""
    rows = block.table or []
    header = " ".join(_norm(cell) for cell in (rows[0] if rows else []))
    header_lower = header.lower()
    is_data_table = (
        "字段名称" in header
        or "字段类型" in header
        or "fieldname" in header_lower
        or "fieldtype" in header_lower
        or ("key" in header_lower and "index" in header_lower)
    )
    if is_data_table:
        return extract_data_table(
            analysis_id,
            block,
            name=block.caption or section_title,
            section_no=section_no,
            section_title=section_title,
        )

    is_constraint = any(
        key in header for key in ("约束", "开发环境", "限制", "技术选型")
    ) or any(
        key in header_lower
        for key in ("constraint", "environment", "limitation")
    )
    kind = DesignKind.CONSTRAINT if is_constraint else DesignKind.MODULE

    ignored_labels = {
        "模块编号",
        "子模块编号",
        "子功能编号",
        "模块id",
        "子模块id",
        "功能id",
        "moduleid",
        "submoduleid",
        "functionid",
    }
    fields: dict[str, str] = {}
    table_rows: list[dict[str, str]] = []
    raw_lines: list[str] = []

    for row in rows:
        if not row:
            continue
        label = _norm(row[0])
        value = "\n".join(part for part in row[1:] if part).strip()
        if not label and not value:
            continue
        if label.lower() in ignored_labels:
            continue
        matched = _match_alias(label, MODULE_FIELD_ALIASES)
        if matched is not None and matched not in {"code", "subcode"}:
            if value:
                fields[matched] = (
                    f"{fields[matched]}\n{value}"
                    if matched in fields
                    else value
                )
        elif label or value:
            table_rows.append({"name": label or "内容", "value": value})
        raw_lines.append(f"{label}: {value}".strip(": "))

    name = (
        fields.get("name")
        or block.caption
        or section_title
        or "未命名设计表"
    )
    description = fields.get("description") or "\n".join(
        f"{item['name']}: {item['value']}" for item in table_rows
    )
    attributes = {"table_rows": table_rows} if table_rows else {}

    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"table:{block.index}",
        kind=kind.value,
        name=name,
        section_no=section_no,
        section_title=section_title,
        caption=block.caption,
        description=description or None,
        interface=fields.get("interface"),
        input=fields.get("input"),
        output=fields.get("output"),
        performance=fields.get("performance"),
        constraints=fields.get("constraints"),
        test_points=fields.get("test_points"),
        attributes=attributes,
        raw_text="\n".join(raw_lines),
        order_index=block.index,
    )


def extract_text_element(
    analysis_id: uuid.UUID,
    block: Block,
    kind: DesignKind,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """把 LLM 判断为设计要素的正文段落落成一个要素。"""
    name = section_title or block.text[:100] or "未命名设计描述"
    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"text:{section_no or block.index}:{block.index}",
        kind=kind.value,
        name=name,
        section_no=section_no,
        section_title=section_title,
        caption=block.caption,
        description=block.text or None,
        raw_text=block.text,
        order_index=block.index,
    )


def extract_interface(
    analysis_id: uuid.UUID,
    block: Block,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """抽取模块表之外定义的接口要素。"""
    name = section_title or block.text[:100] or "未命名接口"
    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"interface:{section_no or block.index}:{block.index}",
        kind=DesignKind.INTERFACE.value,
        name=name,
        section_no=section_no,
        section_title=section_title,
        description=block.text or None,
        interface=block.text or None,
        raw_text=block.text,
        order_index=block.index,
    )


def extract_nfr(
    analysis_id: uuid.UUID,
    block: Block,
    client: LLMClient | None = None,
    section_no: str | None = None,
    section_title: str | None = None,
) -> DesignElement:
    """抽取性能、安全或可靠性设计要素。"""
    _ = client  # 保留参数，后续需要 LLM 补字段时使用
    name = section_title or block.text[:100] or "未命名非功能设计"
    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"nfr:{section_no or block.index}:{block.index}",
        kind=DesignKind.NFR.value,
        name=name,
        section_no=section_no,
        section_title=section_title,
        description=block.text or None,
        raw_text=block.text,
        order_index=block.index,
    )


def extract_section_element(block: Block, section_title: str) -> DesignElement:
    """在没有表格的章节按正文生成要素。"""
    ...


def attach_narrative(element: DesignElement, neighbors: list[str]) -> DesignElement:
    """把相邻叙述段落合并进要素的检索文本。"""
    parts = [text.strip() for text in neighbors if text and text.strip()]
    if parts:
        existing = (element.narrative or "").strip()
        element.narrative = "\n".join(
            ([existing] if existing else []) + parts
        )
    return element


def infer_level(text: str) -> str | None:
    """从措辞判断系统级、子系统级或部件级。"""
    normalized = _norm(text)
    if re.search(r"部件级|部件级别|核心部件", normalized):
        return "部件级"
    if re.search(r"子系统级|子系统级别", normalized):
        return "子系统级"
    if re.search(r"系统级|系统级别", normalized):
        return "系统级"
    if "模块级" in normalized:
        return "模块级"
    return None


DOMAIN_KEYWORDS = ("平台", "降水仪", "重力波", "测云仪")


def infer_domain(section_title: str) -> str | None:
    """从章节标题判断平台或具体仪器域。"""
    normalized = _norm(section_title)
    for keyword in DOMAIN_KEYWORDS:
        if keyword in normalized:
            return keyword
    return None


ENDPOINT_PATTERNS = (
    re.compile(r"\b(GET|POST|PUT|DELETE|PATCH)\s+(/[^\s,;，；]+)"),
    re.compile(r"(?:wss?|https?)://[^\s,;，；]+"),
)


def attach_endpoints(element: DesignElement) -> DesignElement:
    """从接口字段解析出 API 端点。"""
    text = element.interface or element.description or ""
    endpoints: list[str] = []

    for pattern in ENDPOINT_PATTERNS:
        for match in pattern.finditer(text):
            if match.lastindex and match.lastindex >= 2:
                endpoint = f"{match.group(1).upper()} {match.group(2)}"
            else:
                endpoint = match.group(0)
            if endpoint not in endpoints:
                endpoints.append(endpoint)

    attributes = dict(element.attributes or {})
    if endpoints:
        attributes["api_endpoints"] = endpoints
    element.attributes = attributes
    return element


def _embedding_cosine(
    left: list[float] | None,
    right: list[float] | None,
) -> float:
    """计算两个可选向量的余弦相似度。"""
    if not left or not right:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _can_compare_elements(left: DesignElement, right: DesignElement) -> bool:
    """域、kind、编号有冲突时不比较。"""
    if left.kind != right.kind:
        return False
    if left.domain and right.domain and left.domain != right.domain:
        return False
    if left.code and right.code:
        if left.code != right.code:
            return False
        if (left.parent_code or "") != (right.parent_code or ""):
            return False
    return True


def same_element_candidates(
    elements: list[DesignElement],
    k: int = 5,
) -> list[tuple[int, int, float]]:
    """召回可能描述同一设计对象的要素对。"""
    if len(elements) < 2 or k <= 0:
        return []

    neighbors: dict[int, list[tuple[int, float]]] = {
        index: [] for index in range(len(elements))
    }

    for left_index in range(len(elements)):
        for right_index in range(left_index + 1, len(elements)):
            left = elements[left_index]
            right = elements[right_index]
            if not _can_compare_elements(left, right):
                continue

            name_score = SequenceMatcher(
                None,
                _norm(left.name),
                _norm(right.name),
            ).ratio()
            cosine = _embedding_cosine(left.embedding, right.embedding)

            if left.code and right.code:
                score = 1.0
            elif name_score >= 0.8 or cosine >= 0.85:
                score = max(name_score, cosine)
            else:
                continue

            neighbors[left_index].append((right_index, score))
            neighbors[right_index].append((left_index, score))

    pairs: dict[tuple[int, int], float] = {}
    for index, items in neighbors.items():
        items.sort(key=lambda item: (-item[1], item[0]))
        for other, score in items[:k]:
            pairs[(min(index, other), max(index, other))] = score

    return sorted(
        (
            (left, right, score)
            for (left, right), score in pairs.items()
        ),
        key=lambda item: (-item[2], item[0], item[1]),
    )


def confirm_same(
    client: LLMClient,
    elements: list[DesignElement],
    pairs: list[tuple[int, int, float]],
    batch_size: int = 10,
) -> list[bool]:
    """让模型确认每一对要素是否同一设计对象。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    if not pairs:
        return []

    confirmed = [False] * len(pairs)
    for offset in range(0, len(pairs), batch_size):
        batch = pairs[offset : offset + batch_size]
        payload = {
            "pairs": [
                {
                    "index": local_index,
                    "left": {
                        "code": elements[left].code,
                        "parent_code": elements[left].parent_code,
                        "name": elements[left].name,
                        "kind": elements[left].kind,
                        "domain": elements[left].domain,
                        "description": elements[left].description,
                    },
                    "right": {
                        "code": elements[right].code,
                        "parent_code": elements[right].parent_code,
                        "name": elements[right].name,
                        "kind": elements[right].kind,
                        "domain": elements[right].domain,
                        "description": elements[right].description,
                    },
                }
                for local_index, (left, right, _score) in enumerate(batch)
            ]
        }
        messages = build_same_element_messages(payload)
        response = client.chat_json(
            messages[0]["content"],
            messages[1]["content"],
        )

        items = response.get("decisions")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                local_index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= local_index < len(batch):
                continue
            verdict = str(item.get("verdict") or "").strip().lower()
            if verdict in SAME_ELEMENT_VERDICTS:
                confirmed[offset + local_index] = verdict == "same"

    return confirmed


def merge_elements(
    elements: list[DesignElement],
    pairs: list[tuple[int, int, float]],
    confirmed: list[bool] | None = None,
) -> list[DesignElement]:
    """合并确认相同的要素，并保留来源并集。"""
    if confirmed is None:
        confirmed = [True] * len(pairs)

    parent = list(range(len(elements)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for index, (left, right, _score) in enumerate(pairs):
        if index >= len(confirmed) or not confirmed[index]:
            continue
        if not (0 <= left < len(elements) and 0 <= right < len(elements)):
            continue
        if not _can_compare_elements(elements[left], elements[right]):
            continue
        union(left, right)

    groups: dict[int, list[int]] = {}
    for index in range(len(elements)):
        groups.setdefault(find(index), []).append(index)

    removed: set[int] = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        survivor = elements[group[0]]
        for index in group[1:]:
            merged = elements[index]
            survivor.source_refs = [
                *(survivor.source_refs or []),
                *(merged.source_refs or []),
            ]
            survivor.variants = [
                *(survivor.variants or []),
                {
                    "element_key": merged.element_key,
                    "name": merged.name,
                    "code": merged.code,
                },
            ]
            removed.add(index)

    return [
        element
        for index, element in enumerate(elements)
        if index not in removed
    ]


def build_element_search_text(element: DesignElement) -> str:
    """把要素字段渲染成带标签的检索文本。"""
    labels = (
        ("name", "名称"),
        ("code", "编号"),
        ("parent_code", "父编号"),
        ("kind", "类型"),
        ("level", "层级"),
        ("domain", "域"),
        ("section_no", "章节"),
        ("caption", "表题"),
        ("description", "描述"),
        ("interface", "接口"),
        ("input", "输入"),
        ("output", "输出"),
        ("performance", "性能"),
        ("constraints", "约束"),
        ("test_points", "测试要点"),
        ("narrative", "叙述"),
    )
    parts: list[str] = []

    for attribute, label in labels:
        value = getattr(element, attribute, None)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            parts.append(f"{label}：{text}")

    fields = element.fields or []
    rendered_fields: list[str] = []
    for field in fields:
        name = str(field.get("name") or "").strip()
        meaning = str(field.get("meaning") or "").strip()
        field_type = str(field.get("type") or "").strip()
        if not name and not meaning:
            continue
        suffix = f"({field_type})" if field_type else ""
        rendered_fields.append(
            f"{name}{suffix}: {meaning}".strip(": ")
        )
    if rendered_fields:
        parts.append("字段：" + "；".join(rendered_fields))

    endpoints = (element.attributes or {}).get("api_endpoints") or []
    if endpoints:
        parts.append("端点：" + "；".join(str(item) for item in endpoints))

    return "\n".join(parts)


def build_atom_search_text(unit_title: str, atom_text: str) -> str:
    """拼装原子需求的检索文本，附带来源单元标题。"""
    title = (unit_title or "").strip()
    atom = (atom_text or "").strip()
    if title and atom:
        return f"单元：{title}\n原子：{atom}"
    if atom:
        return f"原子：{atom}"
    return f"单元：{title}" if title else ""


def prepare_elements_for_retrieval(
    elements: list[DesignElement],
    embedder: EmbeddingClient,
) -> None:
    """生成设计要素检索文本、文本哈希与向量。"""
    if not elements:
        return

    texts: list[str] = []
    for element in elements:
        element.search_text = build_element_search_text(element)[:1200]
        element.text_hash = hashlib.sha256(
            element.search_text.encode("utf-8")
        ).hexdigest()
        texts.append(element.search_text)

    vectors = embedder.embed(texts)
    for element, vector in zip(elements, vectors, strict=True):
        element.embedding = vector
        element.embedding_model = embedder.model
