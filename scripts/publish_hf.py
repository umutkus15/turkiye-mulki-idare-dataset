#!/usr/bin/env python3
"""Hugging Face dataset reposuna yükleme betiği.

Yüklenen dosyalar (depo içi yolları korunur):

    README.md                                     → README.md
    LICENSE-DATA                                  → LICENSE-DATA
    data/qa/train.jsonl                           → data/qa/train.jsonl
    data/qa/validation.jsonl                      → data/qa/validation.jsonl
    data/qa/test.jsonl                            → data/qa/test.jsonl
    data/qa/master_qa.jsonl                       → data/qa/master_qa.jsonl
    data/qa/qa_stats.json                         → data/qa/qa_stats.json
    data/graph/nodes.jsonl                        → data/graph/nodes.jsonl
    data/graph/edges.jsonl                        → data/graph/edges.jsonl
    data/graph/graph.graphml                      → data/graph/graph.graphml
    data/graph/graph_stats.json                   → data/graph/graph_stats.json

Kullanım
--------
    # kimlik doğrulama (bir kez):
    hf auth login          # veya: export HF_TOKEN=hf_...

    # önce neyin yükleneceğini gör:
    python scripts/publish_hf.py --repo-id kullanici/turkiye-mulki-idare --dry-run

    # yükle:
    python scripts/publish_hf.py --repo-id kullanici/turkiye-mulki-idare

    # özel (private) depo:
    python scripts/publish_hf.py --repo-id kullanici/turkiye-mulki-idare --private

    # mevcut bir commit'i hedefle:
    python scripts/publish_hf.py --repo-id ... --revision main

Gereksinim: `pip install -e ".[publish]"` (huggingface_hub).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (yerel yol, depo içi yol) — sıra yükleme sırasıdır.
FILES: tuple[tuple[str, str], ...] = (
    ("README.md", "README.md"),
    ("LICENSE-DATA", "LICENSE-DATA"),
    ("data/qa/train.jsonl", "data/qa/train.jsonl"),
    ("data/qa/validation.jsonl", "data/qa/validation.jsonl"),
    ("data/qa/test.jsonl", "data/qa/test.jsonl"),
    ("data/qa/master_qa.jsonl", "data/qa/master_qa.jsonl"),
    ("data/qa/qa_stats.json", "data/qa/qa_stats.json"),
    ("data/graph/nodes.jsonl", "data/graph/nodes.jsonl"),
    ("data/graph/edges.jsonl", "data/graph/edges.jsonl"),
    ("data/graph/graph.graphml", "data/graph/graph.graphml"),
    ("data/graph/graph_stats.json", "data/graph/graph_stats.json"),
)


def _human_size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def verify_local_files() -> list[tuple[Path, str, int]]:
    """Dosyaların varlığını ve boş olmadığını denetler."""
    checked: list[tuple[Path, str, int]] = []
    missing: list[str] = []
    for local, remote in FILES:
        path = ROOT / local
        if not path.exists():
            missing.append(local)
            continue
        size = path.stat().st_size
        if size == 0:
            missing.append(f"{local} (boş)")
            continue
        checked.append((path, remote, size))
    if missing:
        raise SystemExit(
            "Eksik/boş dosyalar (önce boru hattını çalıştırın: "
            "`python scripts/run_pipeline.py`):\n  - " + "\n  - ".join(missing)
        )
    return checked


def print_plan(checked: list[tuple[Path, str, int]], repo_id: str) -> None:
    total = sum(size for _, _, size in checked)
    print(f"Depo     : {repo_id}")
    print(f"Dosya    : {len(checked)} adet · toplam {_human_size(total)}")
    print("")
    print(f"{'boyut':>10}  depo içi yol")
    for _path, remote, size in checked:
        print(f"{_human_size(size):>10}  {remote}")
    print("")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Veri setini Hugging Face Hub'a yükle",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--repo-id",
        required=True,
        help="Hedef depo, örn. kullanici/turkiye-mulki-idare",
    )
    parser.add_argument("--revision", default="main", help="Hedef revizyon (varsayılan: main)")
    parser.add_argument("--private", action="store_true", help="Depoyu özel olarak oluştur")
    parser.add_argument(
        "--commit-message",
        default="Veri setini yükle (v0.1.0)",
        help="Commit mesajı",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Yükleme yapmadan yalnızca planı göster",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="HF token (varsayılan: HF_TOKEN ortam değişkeni veya kayıtlı oturum)",
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    log = (lambda *a, **k: None) if args.quiet else print

    checked = verify_local_files()
    print_plan(checked, args.repo_id)

    if args.dry_run:
        log("dry-run: hiçbir şey yüklenmedi.")
        return 0

    try:
        from huggingface_hub import HfApi, create_repo
    except ImportError:
        print(
            "HATA: huggingface_hub kurulu değil.\n"
            '  pip install -e ".[publish]"',
            file=sys.stderr,
        )
        return 2

    token = args.token or os.environ.get("HF_TOKEN")

    log(f"Depo hazırlanıyor: {args.repo_id}")
    create_repo(
        repo_id=args.repo_id,
        repo_type="dataset",
        private=args.private,
        exist_ok=True,
        token=token,
    )

    api = HfApi(token=token)
    uploaded = 0
    for path, remote, _size in checked:
        log(f"  ↑ {remote}")
        api.upload_file(
            path_or_fileobj=str(path),
            path_in_repo=remote,
            repo_id=args.repo_id,
            repo_type="dataset",
            revision=args.revision,
            commit_message=f"{args.commit_message} [{remote}]",
        )
        uploaded += 1

    print("")
    log(f"✓ {uploaded} dosya yüklendi.")
    log(f"  https://huggingface.co/datasets/{args.repo_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
