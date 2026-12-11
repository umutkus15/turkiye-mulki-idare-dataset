#!/usr/bin/env python3
"""05_build_master_qa — master veri setini paketler ve doğrular.

Adımlar:
  1. Tekilleştirme (id / soru / soru-cevap çifti)
  2. Referans bütünlüğü (source_nodes ⊆ graph nodes)
  3. Kategori-dengeli, sabit seed'li %80/10/10 split
  4. data/qa/master_qa.jsonl + split dosyaları + qa_stats.json

Determinizm: seed sabit, sıralama hash tabanlı; zaman damgası yazılmaz.

Kullanım:
    python src/pipeline/05_build_master_qa.py
    python src/pipeline/05_build_master_qa.py --check-only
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
    resolve_path,
    setup_stdio,
    sha256_file,
    write_json,
)
from src.pipeline.master_builder import (  # noqa: E402
    MASTER_FIELDS,
    SPLIT_SEED,
    build_master,
    load_qa_records,
)
from src.validators.qa_invariants import validate_master  # noqa: E402


def _load_node_ids(path: str) -> set[str]:
    ids: set[str] = set()
    with resolve_path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                ids.add(json.loads(line)["id"])
    return ids


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            row = {k: rec[k] for k in MASTER_FIELDS}
            fh.write(
                json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                + "\n"
            )


def run(
    *,
    qa_path: str = "data/qa/qa.jsonl",
    nodes_path: str = "data/graph/nodes.jsonl",
    out_dir: str = "data/qa",
    seed: int = SPLIT_SEED,
    check_only: bool = False,
    quiet: bool = False,
) -> dict:
    setup_stdio()
    node_ids = _load_node_ids(nodes_path)
    qa_records = load_qa_records(resolve_path(qa_path))
    built = build_master(qa_records, node_ids=node_ids, seed=seed)
    records = built["records"]
    stats = built["stats"]

    report = validate_master(records, node_ids=node_ids)

    if not quiet:
        print(f"[master] girdi QA: {len(qa_records)} · graph düğümü: {len(node_ids)}")
        print(
            f"    tekilleştirme: id={stats['dedupe']['duplicate_id']}, "
            f"soru={stats['dedupe']['duplicate_question']} → kalan={stats['dedupe']['kept']}"
        )
        s = stats["splits"]
        print(
            f"    split: train={s['by_split']['train']} ({s['ratio']['train']}), "
            f"validation={s['by_split']['validation']} ({s['ratio']['validation']}), "
            f"test={s['by_split']['test']} ({s['ratio']['test']})"
        )
        print(
            f"    referans: yetim={stats['integrity']['orphan_node_references']} · "
            f"kapsam={stats['integrity']['distinct_nodes_referenced']}/"
            f"{stats['integrity']['graph_nodes_expected']}"
        )

    result: dict = {
        "ok": report.ok,
        "stats": stats,
        "invariants": report.to_dict(),
        "paths": {},
        "sha256": {},
    }

    if not quiet:
        for check in report.checks:
            if not check.ok:
                print(f"    ✗ {check.name}: {check.actual} (beklenen {check.expected})")

    if not check_only:
        out = resolve_path(out_dir)
        master_path = out / "master_qa.jsonl"
        _write_jsonl(master_path, records)
        written = {"master": master_path}
        for split in ("train", "validation", "test"):
            subset = [r for r in records if r["split"] == split]
            split_path = out / f"{split}.jsonl"
            _write_jsonl(split_path, subset)
            written[split] = split_path
        stats_path = write_json(out / "qa_stats.json", stats)
        written["stats"] = stats_path
        result["paths"] = {k: p.relative_to(ROOT).as_posix() for k, p in written.items()}
        result["sha256"] = {k: sha256_file(p) for k, p in written.items()}
        if not quiet:
            print("")
            for key, p in written.items():
                print(f"    yazıldı: {p.relative_to(ROOT).as_posix()} ({sha256_file(p)[:16]}…)")

    if not report.ok:
        print("\nMASTER DEĞİŞMEZİ İHLALİ:", file=sys.stderr)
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
    parser = argparse.ArgumentParser(description="05_build_master_qa — master QA paketleme")
    parser.add_argument("--qa", default="data/qa/qa.jsonl")
    parser.add_argument("--nodes", default="data/graph/nodes.jsonl")
    parser.add_argument("--out", default="data/qa")
    parser.add_argument("--seed", type=int, default=SPLIT_SEED)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    result = run(
        qa_path=args.qa,
        nodes_path=args.nodes,
        out_dir=args.out,
        seed=args.seed,
        check_only=args.check_only,
        quiet=args.quiet,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
