#!/usr/bin/env python3
"""04_graph_to_qa — bilgi grafiğinden deterministik QA çiftleri üretir.

Çıktılar:
  * data/qa/qa.jsonl                  — tüm QA kayıtları (kategori, id sırasına göre)
  * data/qa/qa_generation_stats.json  — kategori/hop/uzunluk istatistikleri

Determinizm: zaman damgası yazılmaz; düğüm ve kenarlar sıralı işlenir,
kimlikler içerik özetinden türetilir. İki çalıştırma birebir aynı dosyayı üretir.

Kullanım:
    python src/pipeline/04_graph_to_qa.py
    python src/pipeline/04_graph_to_qa.py --check-only
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.pipeline.common import (  # noqa: E402
    ROOT,
    ensure_dir,
    resolve_path,
    setup_stdio,
    sha256_file,
    write_json,
)
from src.pipeline.qa_builder import (  # noqa: E402
    CATEGORY_ORDER,
    build_qa,
    load_graph,
)
from src.validators.qa_invariants import validate_qa  # noqa: E402


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(
                json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                + "\n"
            )


def run(
    *,
    nodes_path: str = "data/graph/nodes.jsonl",
    edges_path: str = "data/graph/edges.jsonl",
    out_dir: str = "data/qa",
    check_only: bool = False,
    quiet: bool = False,
) -> dict:
    setup_stdio()
    nodes, edges = load_graph(nodes_path, edges_path)
    data = build_qa(nodes, edges)

    report = validate_qa(data.records, node_ids={n["id"] for n in nodes})

    if not quiet:
        print(f"[qa] düğüm: {len(nodes)} · kenar: {len(edges)}")
        print(f"    üretilen QA: {data.stats['total']}")
        for cat in CATEGORY_ORDER:
            print(f"      {cat:<32} {data.stats['by_category'][cat]:>5}")
        print(
            "    hop dağılımı: "
            + " · ".join(f"hop{k}={v}" for k, v in data.stats["by_hop_count"].items())
        )
        print(
            f"    negatif öncül: {data.stats['negative_premise']} · "
            f"düğüm kapsamı: {data.stats['source_graph']['nodes_referenced']}/"
            f"{data.stats['source_graph']['nodes']} "
            f"({data.stats['source_graph']['node_coverage_ratio']})"
        )
        print(
            f"    tekilleştirme: id={data.stats['duplicates_removed']['duplicate_id']}, "
            f"soru={data.stats['duplicates_removed']['duplicate_question']}"
        )

    result: dict = {
        "ok": report.ok,
        "stats": data.stats,
        "invariants": report.to_dict(),
        "paths": {},
        "sha256": {},
    }

    if not quiet:
        for check in report.checks:
            if not check.ok:
                print(f"    ✗ {check.name}: {check.actual} (beklenen {check.expected})")

    if not check_only:
        qa_path = resolve_path(Path(out_dir) / "qa.jsonl")
        _write_jsonl(qa_path, data.records)
        stats_path = write_json(
            Path(out_dir) / "qa_generation_stats.json", data.stats
        )
        result["paths"] = {
            "qa": qa_path.relative_to(ROOT).as_posix(),
            "stats": stats_path.relative_to(ROOT).as_posix(),
        }
        result["sha256"] = {
            "qa": sha256_file(qa_path),
            "stats": sha256_file(stats_path),
        }
        if not quiet:
            print("")
            for key, p in (("qa", qa_path), ("stats", stats_path)):
                print(f"    yazıldı: {p.relative_to(ROOT).as_posix()} ({sha256_file(p)[:16]}…)")

    if not report.ok:
        print("\nQA DEĞİŞMEZİ İHLALİ:", file=sys.stderr)
        for check in report.failures:
            print(
                f"  ✗ {check.name}: beklenen={check.expected!r}, gerçek={check.actual!r}",
                file=sys.stderr,
            )
        result["ok"] = False
    elif not quiet:
        print("\nSonuç: BAŞARILI")

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="04_graph_to_qa — graf tabanlı QA üretimi")
    parser.add_argument("--nodes", default="data/graph/nodes.jsonl")
    parser.add_argument("--edges", default="data/graph/edges.jsonl")
    parser.add_argument("--out", default="data/qa")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    result = run(
        nodes_path=args.nodes,
        edges_path=args.edges,
        out_dir=args.out,
        check_only=args.check_only,
        quiet=args.quiet,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
