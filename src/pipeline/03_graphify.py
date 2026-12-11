#!/usr/bin/env python3
"""03_graphify — mülki idare ve mevzuat bilgi grafiğini üretir.

Çıktılar (`data/graph/`):
  * nodes.jsonl       — düğümler (id'ye göre sıralı)
  * edges.jsonl       — kenarlar (tip, kaynak, hedef sırasına göre)
  * graph.graphml     — GraphML (tüm öznitelikler string)
  * graph_stats.json  — sayımlar, bağlılık, ATIF istatistikleri

Determinizm: zaman damgası yazılmaz; aynı girdi iki kez çalıştırıldığında
dört dosyanın SHA-256 özetleri birebir aynıdır.

Kullanım:
    python src/pipeline/03_graphify.py
    python src/pipeline/03_graphify.py --check-only
    python src/pipeline/03_graphify.py --out data/graph --quiet
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.pipeline.common import (  # noqa: E402
    ROOT,
    load_config,
    setup_stdio,
    sha256_file,
)
from src.pipeline.graph_builder import (  # noqa: E402
    build_graph,
    load_ontology,
    write_graph_outputs,
)
from src.validators.graph_invariants import validate_graph  # noqa: E402


def run(
    *,
    config_path: str = "config/sources.yaml",
    ontology_path: str = "config/ontology.yaml",
    parsed_dir: str = "data/parsed",
    out_dir: str = "data/graph",
    check_only: bool = False,
    quiet: bool = False,
) -> dict:
    setup_stdio()
    config = load_config(config_path)
    ontology = load_ontology(ontology_path)

    if not quiet:
        print(f"[graphify] parsed: {parsed_dir}")
    data = build_graph(config, ontology, parsed_dir)

    if not quiet:
        by_type = data.stats["nodes_by_type"]
        print(
            "    düğüm: {node_count} · kenar: {edge_count}".format(**data.stats)
        )
        print("    " + " · ".join(f"{k}={v}" for k, v in by_type.items()))
        print(
            "    belediye türleri: "
            + " · ".join(f"{k}={v}" for k, v in data.stats["belediye_by_turu"].items())
        )
        print(
            "    ATIF: {kenar} kenar (madde→madde={madde_madde}, madde→mevzuat={madde_mevzuat}, "
            "izlenmeyen atıf={izlenmeyen_atif})".format(**data.stats["atif"])
        )

    report = validate_graph(data.nodes, data.edges, ontology=ontology)
    if not quiet:
        for check in report.checks:
            print(f"    {'✓' if check.ok else '✗'} {check.name}: {check.actual} (beklenen {check.expected})")

    result: dict = {
        "ok": report.ok,
        "stats": data.stats,
        "invariants": report.to_dict(),
        "paths": {},
        "sha256": {},
    }

    if not check_only:
        paths = write_graph_outputs(data, out_dir)
        result["paths"] = {k: p.relative_to(ROOT).as_posix() for k, p in paths.items()}
        result["sha256"] = {k: sha256_file(p) for k, p in paths.items()}
        if not quiet:
            print("")
            for key, path in paths.items():
                print(f"    yazıldı: {path.relative_to(ROOT).as_posix()} ({sha256_file(path)[:16]}…)")
    elif not quiet:
        print("\n    --check-only: dosya yazılmadı")

    if not report.ok:
        print("\nGRAF DEĞİŞMEZİ İHLALİ:", file=sys.stderr)
        for check in report.failures:
            print(f"  ✗ {check.name}: beklenen={check.expected!r}, gerçek={check.actual!r}", file=sys.stderr)
        result["ok"] = False
    elif not quiet:
        print("\nSonuç: BAŞARILI")

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="03_graphify — bilgi grafiği üretimi")
    parser.add_argument("--config", default="config/sources.yaml")
    parser.add_argument("--ontology", default="config/ontology.yaml")
    parser.add_argument("--parsed", default="data/parsed")
    parser.add_argument("--out", default="data/graph")
    parser.add_argument("--check-only", action="store_true", help="Dosya yazmadan doğrula")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    result = run(
        config_path=args.config,
        ontology_path=args.ontology,
        parsed_dir=args.parsed,
        out_dir=args.out,
        check_only=args.check_only,
        quiet=args.quiet,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
