"""真实跑一次需求解析 → 原子化 → 合并，并写入测试数据库。

用法：
    cd backend
    uv run python scripts/run_requirement_pipeline.py

说明：
- 只使用 TEST_DATABASE_URL，绝不写 DATABASE_URL；
- 会真实调用 LLM 与 embedding，耗时和 token 消耗较大；
- 结果写入测试库，最新一条 analysis 就是本次运行。
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlmodel import Session, select

from app.core.config import BACKEND_DIR, settings
from app.crud import save_atoms
from app.domain import DocRole
from app.models import (
    Analysis,
    AnalysisDocument,
    AtomicRequirement,
    AtomSource,
    ParseDecision,
    RequirementUnit,
)
from app.services.docx_reader import iter_blocks
from app.services.llm import build_client, build_embedding_client
from app.services.parsing import Profile, split_blocks
from app.services.prompts import PROMPT_VERSION
from app.services.requirements import (
    Decision,
    apply_atom_merges,
    build_atoms,
    build_parse_decisions,
    confirm_equivalence,
    find_merge_candidates,
    judge_and_atomize,
    prepare_atoms_for_merge,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger("requirement_pipeline")

SAMPLE_CANDIDATES = (
    BACKEND_DIR / "samples" / "requirements.docx",
    BACKEND_DIR / "samples" / "requirement.docx",
)
ARTIFACT = BACKEND_DIR / "artifacts" / "requirement_pipeline_result.json"


def _test_url() -> str:
    """只允许测试库。"""
    url = str(settings.TEST_DATABASE_URL or "")
    if not url:
        raise SystemExit("TEST_DATABASE_URL 未配置")
    if url == str(settings.DATABASE_URL):
        raise SystemExit("TEST_DATABASE_URL 不能与 DATABASE_URL 相同")
    return url


def _ensure_schema(url: str) -> None:
    """确保测试库有 pgvector 与最新迁移。"""
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    finally:
        engine.dispose()

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(BACKEND_DIR / "app" / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")


def _sample_path() -> Path:
    """找到需求文档样例。"""
    for path in SAMPLE_CANDIDATES:
        if path.exists():
            return path
    raise SystemExit(f"样例文档不存在：{SAMPLE_CANDIDATES}")


def main() -> int:
    """执行完整需求解析流水线。"""
    url = _test_url()
    _ensure_schema(url)
    sample = _sample_path()

    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    session = Session(engine)
    started = time.monotonic()

    try:
        # 清理上一次演示数据，避免测试库里堆积重复 analysis
        old_analyses = session.exec(
            select(Analysis).where(Analysis.title.like("需求解析演示%"))
        ).all()
        for old in old_analyses:
            session.delete(old)
        if old_analyses:
            session.commit()

        page_start = settings.REQUIREMENT_PAGE_START
        page_end = settings.REQUIREMENT_PAGE_END or None

        blocks = list(
            iter_blocks(
                sample,
                page_start=page_start,
                page_end=page_end,
            )
        )
        candidates = split_blocks(
            blocks,
            DocRole.REQUIREMENTS,
            Profile(name="generic"),
        )
        logger.info(
            "页范围：%s-%s",
            page_start,
            page_end if page_end is not None else "全部",
        )
        logger.info("样例：%s", sample.name)
        logger.info("块数：%d，候选：%d", len(blocks), len(candidates))

        analysis = Analysis(
            title=f"需求解析演示 {datetime.now(UTC):%Y-%m-%d %H:%M}",
            status="running",
            progress=10,
            stage="extracting",
            config={
                "page_start": page_start,
                "page_end": page_end,
                "extract_batch_size": settings.EXTRACT_BATCH_SIZE,
            },
            llm_enabled=settings.llm_enabled,
            model=settings.LLM_MODEL,
            prompt_version=PROMPT_VERSION,
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_dim=settings.EMBEDDING_DIM,
        )
        session.add(analysis)
        session.commit()
        session.refresh(analysis)

        content = sample.read_bytes()
        session.add(
            AnalysisDocument(
                analysis_id=analysis.id,
                role=DocRole.REQUIREMENTS.value,
                filename=sample.name,
                stored_path=str(sample),
                sha256=hashlib.sha256(content).hexdigest(),
                size=len(content),
            )
        )
        session.commit()
        logger.info("analysis_id=%s", analysis.id)

        client = build_client(settings)
        embedder = build_embedding_client(settings)

        logger.info("阶段 1/3：判定 + 原子化（一次调用）")
        extractions = judge_and_atomize(
            client,
            candidates,
            batch_size=settings.EXTRACT_BATCH_SIZE,
        )
        decisions = [
            Decision(
                index=extraction.index,
                verdict=extraction.verdict,
                kind=extraction.kind,
                reason=extraction.reason,
                confidence=extraction.confidence,
            )
            for extraction in extractions
        ]
        session.add_all(
            build_parse_decisions(
                analysis.id,
                candidates,
                decisions,
                DocRole.REQUIREMENTS,
            )
        )
        session.commit()
        logger.info("判定：%d 条，提取：%d 块", len(decisions), len(extractions))

        extraction_by_index = {
            extraction.index: extraction for extraction in extractions
        }
        units: list[RequirementUnit] = []
        unit_extractions = []
        for index, candidate in enumerate(candidates):
            extraction = extraction_by_index.get(index)
            if (
                extraction is None
                or extraction.verdict != "requirement"
                or not candidate.block.text.strip()
            ):
                continue

            unit = RequirementUnit(
                analysis_id=analysis.id,
                unit_key=f"u{len(units):03d}",
                section_no=candidate.section.number or None,
                section_title=candidate.section.title or None,
                title=candidate.section.title or None,
                description=candidate.block.text,
                category=extraction.kind,
                judge_confidence=extraction.confidence,
                judge_reason=extraction.reason,
                order_index=len(units),
                raw_text=candidate.block.text,
            )
            units.append(unit)
            unit_extractions.append((unit, extraction))

        session.add_all(units)
        session.commit()
        logger.info("需求单元：%d", len(units))

        logger.info("阶段 2/3：保存原子与来源")
        atoms: list[AtomicRequirement] = []
        atom_titles: dict = {}
        for position, (unit, extraction) in enumerate(unit_extractions, start=1):
            unit_atoms, sources = build_atoms(unit, extraction.atoms)
            save_atoms(session, unit_atoms, sources)
            atoms.extend(unit_atoms)
            for atom in unit_atoms:
                atom_titles[atom.id] = unit.title or unit.section_title or ""
            if position % 20 == 0:
                logger.info("  已保存 %d/%d 个单元", position, len(unit_extractions))

        logger.info("原子：%d", len(atoms))

        pairs = []
        confirmed: list[bool] = []
        if atoms:
            logger.info("阶段 3/3：检索文本与向量")
            prepare_atoms_for_merge(atoms, embedder, atom_titles)
            session.add_all(atoms)
            session.commit()

            if settings.ENABLE_ATOM_MERGE:
                logger.info("  合并候选")
                pairs = find_merge_candidates(
                    atoms,
                    k=settings.MERGE_CANDIDATE_K,
                )
                logger.info("候选对：%d", len(pairs))

                logger.info("  等价确认")
                confirmed = confirm_equivalence(client, atoms, pairs)
                logger.info("确认等价：%d", sum(confirmed))

                survivors = apply_atom_merges(
                    session,
                    atoms,
                    pairs,
                    confirmed,
                )
                logger.info("合并后原子：%d", len(survivors))
            else:
                logger.info("  已跳过原子合并（ENABLE_ATOM_MERGE=false）")
                survivors = list(atoms)
        else:
            survivors = []

        unit_count = len(
            session.exec(
                select(RequirementUnit).where(
                    RequirementUnit.analysis_id == analysis.id
                )
            ).all()
        )
        atom_count = len(
            session.exec(
                select(AtomicRequirement).where(
                    AtomicRequirement.analysis_id == analysis.id
                )
            ).all()
        )
        source_count = len(
            session.exec(
                select(AtomSource)
                .join(
                    AtomicRequirement,
                    AtomSource.atom_id == AtomicRequirement.id,
                )
                .where(AtomicRequirement.analysis_id == analysis.id)
            ).all()
        )
        decision_count = len(
            session.exec(
                select(ParseDecision).where(
                    ParseDecision.analysis_id == analysis.id
                )
            ).all()
        )

        elapsed = round(time.monotonic() - started, 1)
        analysis.status = "done"
        analysis.progress = 100
        analysis.stage = "merged"
        analysis.finished_at = datetime.now(UTC)
        analysis.stats = {
            "page_start": page_start,
            "page_end": page_end,
            "blocks": len(blocks),
            "candidates": len(candidates),
            "decisions": decision_count,
            "units": unit_count,
            "atoms": atom_count,
            "atom_sources": source_count,
            "merge_enabled": settings.ENABLE_ATOM_MERGE,
            "merge_pairs": len(pairs),
            "merged_equivalent": sum(confirmed),
            "elapsed_seconds": elapsed,
        }
        session.add(analysis)
        session.commit()

        payload = {
            "analysis_id": str(analysis.id),
            "title": analysis.title,
            "source": str(sample),
            "stats": analysis.stats,
            "usage": client.usage,
        }
        ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
        ARTIFACT.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        logger.info("完成：analysis_id=%s", analysis.id)
        logger.info("统计：%s", json.dumps(payload["stats"], ensure_ascii=False))
        logger.info("结果文件：%s", ARTIFACT)
        return 0
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
