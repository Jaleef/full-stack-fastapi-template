"""设计文档解析测试脚本。

用法：
    cd backend
    uv run python scripts/run_design_pipeline.py
    uv run python scripts/run_design_pipeline.py --no-llm
    uv run python scripts/run_design_pipeline.py --max-llm-blocks 120

说明：
- 读取 .env 的 DESIGN_PAGE_START / DESIGN_PAGE_END；
- 规则识别 module/data_table/constraint/page；
- 对规则无法识别的块调用真实 LLM 兜底；
- 合并 narrative/level/domain/api_endpoints；
- 生成 search_text/embedding，并做同体去重；
- 结果写入 backend/artifacts/design_parse_result.json，不写数据库。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime

from app.core.config import BACKEND_DIR, settings
from app.domain import Block, BlockKind, DesignKind, Section
from app.models import DesignElement
from app.services.design import (
    attach_endpoints,
    attach_narrative,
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
from app.services.llm import build_client, build_embedding_client
from app.services.parsing import Profile, assign_sections

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger("design_pipeline")

SAMPLE = BACKEND_DIR / "samples" / "design.docx"
ARTIFACT = BACKEND_DIR / "artifacts" / "design_parse_result.json"


def _is_heading(block: Block, section: Section) -> bool:
    """判断块是否就是当前章节标题。"""
    return block.text.strip() == section.title.strip()


def _element_from_decision(
    analysis_id: uuid.UUID,
    block: Block,
    section: Section,
    kind: str,
) -> DesignElement:
    """为 LLM 判定的非表格要素生成基础 DesignElement。"""
    name = section.title or block.text[:100] or "未命名设计要素"
    return DesignElement(
        analysis_id=analysis_id,
        element_key=f"{kind}:{section.number or block.index}:{block.index}",
        kind=kind,
        name=name,
        section_no=section.number or None,
        section_title=section.title or None,
        description=block.text or None,
        raw_text=block.text,
        order_index=block.index,
    )


def _brief(element: DesignElement) -> dict:
    """输出要素摘要，避免 JSON 过大。"""
    return {
        "element_key": element.element_key,
        "kind": element.kind,
        "name": element.name,
        "code": element.code,
        "parent_code": element.parent_code,
        "section_no": element.section_no,
        "level": element.level,
        "domain": element.domain,
        "fields": len(element.fields or []),
        "api_endpoints": (element.attributes or {}).get("api_endpoints", []),
        "search_text_len": len(element.search_text or ""),
        "has_embedding": bool(element.embedding),
        "variant_count": len(element.variants or []),
    }


def main() -> int:
    """执行设计文档解析流程。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-llm-blocks", type=int, default=60)
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args()

    if not SAMPLE.exists():
        raise SystemExit(f"设计文档不存在：{SAMPLE}")

    page_start = settings.DESIGN_PAGE_START
    page_end = settings.DESIGN_PAGE_END or None
    started = time.monotonic()

    blocks = list(
        iter_blocks(
            SAMPLE,
            page_start=page_start,
            page_end=page_end,
        )
    )
    pairs = list(assign_sections(blocks))
    logger.info("页范围：%s-%s", page_start, page_end or "全部")
    logger.info("块数：%d", len(blocks))

    analysis_id = uuid.uuid4()
    profile = Profile(name="generic")
    elements: list[DesignElement] = []
    rule_count = 0
    last_paragraph: dict[str, str] = {}
    section_paragraphs: dict[str, list[str]] = defaultdict(list)

    for block, section in pairs:
        if block.kind == BlockKind.PARAGRAPH and block.text:
            if not _is_heading(block, section):
                last_paragraph[section.number] = block.text
                section_paragraphs[section.number].append(block.text)

        if block.kind == BlockKind.TABLE:
            kind = rule_kind(block, section.title)
            if kind == DesignKind.MODULE:
                element = extract_module(
                    analysis_id,
                    block,
                    profile=profile,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
                elements.append(element)
                rule_count += 1
            elif kind == DesignKind.DATA_TABLE:
                name = (
                    block.caption
                    or last_paragraph.get(section.number)
                    or section.title
                )
                elements.append(
                    extract_data_table(
                        analysis_id,
                        block,
                        name=name,
                        section_no=section.number or None,
                        section_title=section.title or None,
                    )
                )
                rule_count += 1
            elif kind == DesignKind.CONSTRAINT:
                elements.extend(
                    extract_constraint(
                        analysis_id,
                        block,
                        section_no=section.number or None,
                        section_title=section.title or None,
                    )
                )
                rule_count += 1
        elif block.kind == BlockKind.PARAGRAPH:
            kind = rule_kind(block, section.title)
            if kind == DesignKind.PAGE:
                elements.append(
                    extract_page(
                        analysis_id,
                        block,
                        section_no=section.number or None,
                        section_title=section.title or None,
                    )
                )
                rule_count += 1

    # 只把“可能是设计要素、但规则没有识别”的块送给 LLM
    candidates: list[tuple[Block, Section]] = []
    for block, section in pairs:
        if len(candidates) >= args.max_llm_blocks:
            break
        if rule_kind(block, section.title) is not None:
            continue
        if block.kind not in (BlockKind.PARAGRAPH, BlockKind.TABLE):
            continue
        if block.kind == BlockKind.PARAGRAPH:
            if _is_heading(block, section):
                continue
            if section.number.split(".")[0] == "3":
                continue
            if len(block.text.strip()) < 10:
                continue
        candidates.append((block, section))

    logger.info("规则要素：%d", rule_count)
    logger.info("LLM 候选：%d", len(candidates))

    client = build_client(settings) if settings.llm_enabled else None
    if not args.no_llm and candidates:
        if client is None:
            raise SystemExit("LLM 未配置；使用 --no-llm 或配置 LLM_API_KEY")
        decisions = judge_blocks(
            client,
            [block for block, _section in candidates],
            [section.title for _block, section in candidates],
            batch_size=12,
        )
        by_index = {decision.index: decision for decision in decisions}
        for index, (block, section) in enumerate(candidates):
            decision = by_index.get(index)
            if decision is None or decision.verdict != "element":
                continue
            kind = decision.kind or DesignKind.MODULE.value
            if kind == DesignKind.PAGE.value:
                element = extract_page(
                    analysis_id,
                    block,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            elif kind == DesignKind.INTERFACE.value:
                element = extract_interface(
                    analysis_id,
                    block,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            elif kind == DesignKind.NFR.value:
                element = extract_nfr(
                    analysis_id,
                    block,
                    client,
                    section_no=section.number or None,
                    section_title=section.title or None,
                )
            else:
                element = _element_from_decision(
                    analysis_id,
                    block,
                    section,
                    kind,
                )
            elements.append(element)
        logger.info("LLM 判定：%d，采纳：%d", len(decisions), len(elements) - rule_count)

    # E6：narrative / level / domain / endpoints
    for element in elements:
        section_no = element.section_no or ""
        attach_narrative(
            element,
            section_paragraphs.get(section_no, [])[:5],
        )
        element.level = infer_level(
            f"{element.section_title or ''} {element.name}"
        )
        element.domain = infer_domain(element.section_title or "")
        attach_endpoints(element)

    # E8：检索文本与向量
    embedder = build_embedding_client(settings)
    prepare_elements_for_retrieval(elements, embedder)
    before_merge = len(elements)

    # E7：同体去重
    pairs_to_check = same_element_candidates(elements, k=3)
    if not args.no_llm and pairs_to_check and client is not None:
        confirmed = confirm_same(client, elements, pairs_to_check)
        elements = merge_elements(elements, pairs_to_check, confirmed)
    logger.info(
        "要素：合并前 %d，候选对 %d，合并后 %d",
        before_merge,
        len(pairs_to_check),
        len(elements),
    )

    kinds = Counter(element.kind for element in elements)
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "analysis_id": str(analysis_id),
        "source": str(SAMPLE),
        "page_start": page_start,
        "page_end": page_end,
        "blocks": len(blocks),
        "rule_elements": rule_count,
        "llm_candidates": len(candidates),
        "before_merge": before_merge,
        "after_merge": len(elements),
        "kinds": dict(kinds),
        "usage": client.usage if client is not None else {},
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "elements": [_brief(element) for element in elements],
    }

    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    logger.info("统计：%s", dict(kinds))
    logger.info("结果文件：%s", ARTIFACT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
