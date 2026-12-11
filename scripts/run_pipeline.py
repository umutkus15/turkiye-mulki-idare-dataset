#!/usr/bin/env python3
"""Uçtan uca boru hattı çalıştırıcısı: 01 → 05.

`make all` bu betiği çağırır; `make` kurulu olmayan ortamlarda da aynı
davranışı verir.

Yaptığı iş:
  1. 01_fetch_raw → 02_parse → 03_graphify → 04_graph_to_qa → 05_build_master_qa
     adımlarını sırayla çalıştırır; herhangi biri hata koduyla biterse durur.
  2. `--verify-determinism` verilirse 04 ve 05 adımlarını ikinci kez çalıştırır
     ve beş çıktı dosyasının SHA-256 özetlerini karşılaştırır.

Kullanım:
    python scripts/run_pipeline.py
    python scripts/run_pipeline.py --verify-determinism
    python scripts/run_pipeline.py --skip-fetch          # ağa çıkmadan
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STAGES: tuple[tuple[str, str], ...] = (
    ("01_fetch_raw", "src/pipeline/01_fetch_raw.py"),
    ("02_parse", "src/pipeline/02_parse.py"),
    ("03_graphify", "src/pipeline/03_graphify.py"),
    ("04_graph_to_qa", "src/pipeline/04_graph_to_qa.py"),
    ("05_build_master_qa", "src/pipeline/05_build_master_qa.py"),
)

# Tüm aşamalar --quiet bayrağını destekler.
_QUIET_STAGES = {name for name, _ in STAGES}

DETERMINISM_FILES = (
    "data/qa/master_qa.jsonl",
    "data/qa/train.jsonl",
    "data/qa/validation.jsonl",
    "data/qa/test.jsonl",
    "data/qa/qa_stats.json",
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_stage(name: str, script: str, extra: list[str]) -> None:
    cmd = [sys.executable, script, *extra]
    print(f"\n=== {name} ===", flush=True)
    started = time.monotonic()
    result = subprocess.run(cmd, cwd=ROOT)
    elapsed = time.monotonic() - started
    if result.returncode != 0:
        print(f"✗ {name} başarısız (çıkış kodu {result.returncode})", file=sys.stderr)
        raise SystemExit(result.returncode)
    print(f"✓ {name} tamamlandı ({elapsed:.1f} sn)", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Uçtan uca boru hattı çalıştırıcısı")
    parser.add_argument("--skip-fetch", action="store_true", help="01_fetch_raw adımını atla")
    parser.add_argument(
        "--verify-determinism",
        action="store_true",
        help="04 ve 05'i ikinci kez çalıştırıp SHA-256 karşılaştır",
    )
    parser.add_argument("--verbose", action="store_true", help="Adım çıktılarını göster")
    args = parser.parse_args(argv)

    for name, script in STAGES:
        if args.skip_fetch and name == "01_fetch_raw":
            print(f"— {name} atlandı (--skip-fetch)")
            continue
        stage_args = ["--quiet"] if (not args.verbose and name in _QUIET_STAGES) else []
        run_stage(name, script, stage_args)

    if not args.verify_determinism:
        print("\nBoru hattı tamamlandı (01 → 05).")
        return 0

    print("\n=== determinizm doğrulaması ===")
    first = {f: sha256(ROOT / f) for f in DETERMINISM_FILES}
    for name, script in STAGES[3:]:
        run_stage(f"{name} (2. çalıştırma)", script, ["--quiet"])
    second = {f: sha256(ROOT / f) for f in DETERMINISM_FILES}

    ok = True
    print(f"\n{'dosya':<34} {'durum':<6} sha256")
    for f in DETERMINISM_FILES:
        same = first[f] == second[f]
        ok &= same
        print(f"{f:<34} {'SAME' if same else 'DIFF':<6} {second[f]}")

    if not ok:
        print("\n✗ Determinizm ihlali: çıktılar birebir aynı değil.", file=sys.stderr)
        return 1
    print(f"\n✓ Deterministik: {len(DETERMINISM_FILES)}/{len(DETERMINISM_FILES)} dosya birebir aynı.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
