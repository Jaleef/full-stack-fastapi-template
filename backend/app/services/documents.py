"""文档落盘与结构解析：分析文档与项目文档共用同一套逻辑。"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.docx_reader import iter_blocks

VERSION_RE = re.compile(r"V(\d+(?:\.\d+)+)", re.IGNORECASE)


class DocumentError(ValueError):
    """文档不可用：格式不对、解析失败等。"""


def version_hint(filename: str) -> str | None:
    """从文件名提取版本号。"""
    match = VERSION_RE.search(filename)
    return f"V{match.group(1)}" if match else None


def default_page_range(role: str) -> tuple[int, int | None]:
    """该角色的默认页范围。"""
    if role == "requirements":
        return (
            settings.REQUIREMENT_PAGE_START,
            settings.REQUIREMENT_PAGE_END or None,
        )
    return (settings.DESIGN_PAGE_START, settings.DESIGN_PAGE_END or None)


def save_upload(
    target_dir: Path,
    role: str,
    filename: str,
    content: bytes,
    target_name: str | None = None,
) -> Path:
    """把上传内容写到目标目录，返回落盘路径。"""
    if not filename.lower().endswith(".docx"):
        raise DocumentError(f"{role} 必须是 .docx")
    if not content:
        raise DocumentError(f"{role} 文件为空")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / (target_name or f"{role}.docx")
    target.write_bytes(content)
    return target


def document_stats(role: str, filename: str, path: Path) -> dict[str, Any]:
    """解析文档并返回统计信息。"""
    page_start, page_end = default_page_range(role)
    try:
        blocks = list(
            iter_blocks(path, page_start=page_start, page_end=page_end)
        )
    except Exception as exc:  # noqa: BLE001
        raise DocumentError(f"{role} 文档解析失败：{exc}") from exc

    kinds = Counter(block.kind.value for block in blocks)
    pages = max((block.page for block in blocks), default=0)
    warnings: list[str] = []
    if not blocks:
        warnings.append("页范围内没有解析到结构块")
    return {
        "role": role,
        "filename": filename,
        "blocks": len(blocks),
        "tables": kinds.get("table", 0),
        "paragraphs": kinds.get("paragraph", 0),
        "images": kinds.get("image", 0),
        "pages": pages,
        "page_start": page_start,
        "page_end": page_end,
        "source": "all",
        "warnings": warnings,
    }


def file_hash(content: bytes) -> str:
    """内容哈希，用于去重与校验。"""
    return hashlib.sha256(content).hexdigest()
