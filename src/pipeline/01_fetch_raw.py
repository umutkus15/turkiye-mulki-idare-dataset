#!/usr/bin/env python3
"""01_fetch_raw — Ham kaynakları nazik rate-limit ile indirir.

Sorumluluk
----------
* `config/sources.yaml` içindeki **zorunlu** kaynakları indirir (TBB + mevzuat PDF'leri).
* `required: false` olan çapraz doğrulama kaynaklarını dener; başarısızlık
  süreci durdurmaz, manifest'e gerekçesiyle yazılır.
* Her dosyanın SHA-256 özetini, boyutunu, kaynak URL'sini ve zaman damgasını
  `data/raw/manifest.json` içine kaydeder.
* İdempotenttir: aynı içerik daha önce indirildiyse yeniden yazmaz
  (`--force` ile zorlanabilir).

Çıktı
-----
::

    data/raw/
      manifest.json
      mulki_idare/tbb-belediyeler.html
      mevzuat/kanun-5442.pdf
      mevzuat/kanun-5393.pdf
      ...

Kullanım
--------
    python src/pipeline/01_fetch_raw.py
    python src/pipeline/01_fetch_raw.py --only mevzuat --force
    python src/pipeline/01_fetch_raw.py --dry-run
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.pipeline.common import (  # noqa: E402
    ROOT,
    ensure_dir,
    load_config,
    now_iso,
    read_json,
    resolve_path,
    sha256_bytes,
    setup_stdio,
    write_json,
)
from src.utils.http import HttpConfig, PoliteClient  # noqa: E402


def _target_path(raw_dir: str, key: str, url: str, content_type: str) -> Path:
    """Kaynak anahtarına ve içerik türüne göre dosya adı üretir."""
    ct = (content_type or "").lower()
    if "pdf" in ct:
        ext = ".pdf"
    elif "json" in ct:
        ext = ".json"
    elif "csv" in ct:
        ext = ".csv"
    else:
        ext = ".html"
    group = "mevzuat" if key.startswith(("kanun-", "cbk-")) else "mulki_idare"
    return resolve_path(Path(raw_dir) / group / f"{key}{ext}")


def fetch_one(
    client: PoliteClient,
    *,
    key: str,
    url: str,
    raw_dir: str,
    force: bool,
    dry_run: bool,
) -> dict[str, Any]:
    """Tek kaynağı indirir ve manifest kaydı döndürür."""
    info = client.get(url)
    record: dict[str, Any] = {
        "key": key,
        "url": url,
        "final_url": info.final_url,
        "status_code": info.status_code,
        "content_type": info.content_type,
        "encoding": info.encoding,
        "elapsed_seconds": round(info.elapsed_seconds, 2),
        "error": info.error,
        "fetched_at": now_iso(),
    }

    if not info.ok or not info.body:
        record.update(ok=False, skipped=True, reason=info.error or f"HTTP {info.status_code}")
        return record

    path = _target_path(raw_dir, key, url, info.content_type)
    new_hash = sha256_bytes(info.body)

    if not force and path.exists():
        from src.pipeline.common import sha256_file

        if sha256_file(path) == new_hash:
            record.update(
                ok=True,
                skipped=True,
                reason="içerik değişmedi (sha256 aynı)",
                path=path.relative_to(ROOT).as_posix(),
                bytes=len(info.body),
                sha256=new_hash,
            )
            return record

    if dry_run:
        record.update(
            ok=True,
            skipped=True,
            reason="dry-run: yazılmadı",
            path=path.relative_to(ROOT).as_posix(),
            bytes=len(info.body),
            sha256=new_hash,
        )
        return record

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(info.body)
    record.update(
        ok=True,
        skipped=False,
        path=path.relative_to(ROOT).as_posix(),
        bytes=len(info.body),
        sha256=new_hash,
    )
    return record


def run(
    *,
    config_path: str = "config/sources.yaml",
    only: str | None = None,
    force: bool = False,
    dry_run: bool = False,
    include_optional: bool = True,
    quiet: bool = False,
) -> dict[str, Any]:
    setup_stdio()
    log = (lambda *a, **k: None) if quiet else print
    config = load_config(config_path)
    raw_dir = config.get("paths", {}).get("raw", "data/raw")
    ensure_dir(raw_dir)

    http_cfg = HttpConfig.from_mapping(config.get("http"))
    manifest_path = resolve_path(Path(raw_dir) / "manifest.json")
    previous = read_json(manifest_path) if manifest_path.exists() else {}
    prev_by_key = {r.get("key"): r for r in previous.get("sources", []) if r.get("key")}

    records: list[dict[str, Any]] = []
    failures: list[str] = []

    client = PoliteClient(http_cfg)
    try:
        # ── Mülki idare ──
        mulki = config.get("mulki_idare", {})
        if only in (None, "mulki_idare"):
            for src in mulki.get("sources", []):
                if not src.get("required", False) and not include_optional:
                    continue
                key = src["key"]
                url = src["url"]
                log(f"[mulki_idare] {key} → {url}")
                rec = fetch_one(
                    client, key=key, url=url, raw_dir=raw_dir, force=force, dry_run=dry_run
                )
                rec.update(
                    name=src.get("name"),
                    role=src.get("role"),
                    required=src.get("required", False),
                    format=src.get("format"),
                )
                log(
                    f"    {rec.get('status_code')} · {rec.get('bytes', 0)} B · "
                    f"{'atlandı: ' + rec['reason'] if rec.get('skipped') else 'kaydedildi'}"
                )
                if not rec.get("ok") and rec.get("required"):
                    failures.append(key)
                records.append(rec)

        # ── Mevzuat ──
        if only in (None, "mevzuat"):
            for doc in config.get("mevzuat", []):
                key = doc["key"]
                # Birincil format PDF (onaylanan karar). HTML yedek olarak tutulur.
                url = doc["pdf"]
                log(f"[mevzuat] {key} → {url}")
                rec = fetch_one(
                    client, key=key, url=url, raw_dir=raw_dir, force=force, dry_run=dry_run
                )
                rec.update(
                    name=doc.get("name"),
                    mevzuat_no=doc.get("mevzuat_no"),
                    role="primary",
                    required=True,
                    format="pdf",
                )
                log(
                    f"    {rec.get('status_code')} · {rec.get('bytes', 0)} B · "
                    f"{'atlandı: ' + rec['reason'] if rec.get('skipped') else 'kaydedildi'}"
                )
                if not rec.get("ok"):
                    failures.append(key)
                records.append(rec)
    finally:
        client.close()

    # Başarısız zorunlu kaynaklar için önceki başarılı kaydı koru (yeniden kullanım).
    for rec in records:
        if not rec.get("ok") and rec.get("key") in prev_by_key:
            prev = dict(prev_by_key[rec["key"]])
            prev["stale_reuse"] = True
            rec["previous"] = prev

    manifest = {
        "generated_at": now_iso(),
        "config": config_path,
        "policy": {
            "polite_delay_seconds": http_cfg.polite_delay_seconds,
            "timeout_seconds": http_cfg.timeout_seconds,
            "max_retries": http_cfg.max_retries,
        },
        "counts": {
            "total": len(records),
            "ok": sum(1 for r in records if r.get("ok")),
            "failed": sum(1 for r in records if not r.get("ok")),
            "stale_reused": sum(1 for r in records if r.get("stale_reuse")),
        },
        "sources": records,
    }
    if not dry_run:
        write_json(manifest_path, manifest)

    log("")
    log(f"Manifest: {manifest_path.relative_to(ROOT).as_posix()}")
    log(f"Kaynak: {manifest['counts']['ok']}/{manifest['counts']['total']} başarılı")
    if failures:
        print(f"ZORUNLU KAYNAK HATASI: {', '.join(failures)}", file=sys.stderr)
        return {"ok": False, "manifest": manifest, "failures": failures}
    return {"ok": True, "manifest": manifest, "failures": []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="01_fetch_raw — ham kaynak indirme")
    parser.add_argument("--config", default="config/sources.yaml")
    parser.add_argument("--only", choices=["mulki_idare", "mevzuat"], default=None)
    parser.add_argument("--force", action="store_true", help="sha256 aynı olsa da yeniden yaz")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-optional", action="store_true", help="required:false kaynakları atla")
    parser.add_argument("--quiet", action="store_true", help="Adım çıktısını gizle")
    args = parser.parse_args(argv)

    result = run(
        config_path=args.config,
        only=args.only,
        force=args.force,
        dry_run=args.dry_run,
        include_optional=not args.no_optional,
        quiet=args.quiet,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
