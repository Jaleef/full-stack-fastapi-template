"""查询测试库中一次需求解析的结果。"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import sys
import uuid

from sqlalchemy import create_engine, text

from app.core.config import settings

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    """打印分析摘要、原子与来源样例。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--analysis-id", default=None)
    parser.add_argument("--limit", type=int, default=15)
    args = parser.parse_args()

    engine = create_engine(
        str(settings.TEST_DATABASE_URL),
        connect_args={"connect_timeout": 5},
    )
    with engine.connect() as connection:
        if args.analysis_id:
            analysis_id = uuid.UUID(args.analysis_id)
        else:
            analysis_id = connection.execute(
                text(
                    "SELECT id FROM analysis "
                    "WHERE status = 'done' "
                    "ORDER BY created_at DESC LIMIT 1"
                )
            ).scalar_one()

        summary = connection.execute(
            text(
                "SELECT id, title, status, progress, stage, stats "
                "FROM analysis WHERE id = :aid"
            ),
            {"aid": analysis_id},
        ).mappings().one()
        print("analysis:")
        for key, value in summary.items():
            print(f"  {key}: {value}")

        counts = connection.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM parse_decision WHERE analysis_id = :aid) AS decisions, "
                "(SELECT count(*) FROM requirement_unit WHERE analysis_id = :aid) AS units, "
                "(SELECT count(*) FROM atomic_requirement WHERE analysis_id = :aid) AS atoms, "
                "(SELECT count(*) FROM atom_source s "
                " JOIN atomic_requirement a ON a.id = s.atom_id "
                " WHERE a.analysis_id = :aid) AS atom_sources"
            ),
            {"aid": analysis_id},
        ).mappings().one()
        print("counts:", dict(counts))

        verdicts = connection.execute(
            text(
                "SELECT verdict, count(*) AS n FROM parse_decision "
                "WHERE analysis_id = :aid GROUP BY verdict ORDER BY n DESC"
            ),
            {"aid": analysis_id},
        ).all()
        print("verdicts:", [(row[0], row[1]) for row in verdicts])

        print(f"atoms (top {args.limit}):")
        atoms = connection.execute(
            text(
                "SELECT text, kind, variant_count, merge_method, "
                "embedding IS NOT NULL AS has_vector "
                "FROM atomic_requirement WHERE analysis_id = :aid "
                "ORDER BY order_index LIMIT :limit"
            ),
            {"aid": analysis_id, "limit": args.limit},
        ).all()
        for row in atoms:
            print(
                f"  - {row[0][:80]} | kind={row[1]} | "
                f"variants={row[2]} | merge={row[3]} | vec={row[4]}"
            )

        print("merged atoms:")
        merged = connection.execute(
            text(
                "SELECT text, variant_count FROM atomic_requirement "
                "WHERE analysis_id = :aid AND variant_count > 1 "
                "ORDER BY variant_count DESC LIMIT :limit"
            ),
            {"aid": analysis_id, "limit": args.limit},
        ).all()
        for row in merged:
            print(f"  - variants={row[1]} | {row[0][:80]}")

        print("sources (top 10):")
        sources = connection.execute(
            text(
                "SELECT a.text, u.unit_key, u.section_no, s.span_text "
                "FROM atom_source s "
                "JOIN atomic_requirement a ON a.id = s.atom_id "
                "JOIN requirement_unit u ON u.id = s.unit_id "
                "WHERE a.analysis_id = :aid "
                "ORDER BY a.order_index, s.seq LIMIT 10"
            ),
            {"aid": analysis_id},
        ).all()
        for row in sources:
            print(
                f"  - {row[0][:50]} | unit={row[1]} | section={row[2]} | "
                f"span={row[3][:50]}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
