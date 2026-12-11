#!/usr/bin/env python3
"""02_parse — Ham kaynakları deterministik yapılandırılmış veriye çevirir.

Sorumluluk
----------
1. **Mülki idare:** TBB belediye listesini il/ilçe/belediye varlıklarına
   dönüştürür; kaymakamlık, valilik ve il özel idaresi düğümlerini
   `mulki_rules` kurallarıyla türetir.
2. **Mevzuat:** PDF'leri madde → fıkra → bent hiyerarşisinde ayrıştırır.
   1 No'lu CBK için yalnızca ilgili GM bölümlerini (İller İdaresi 256-257,
   Yerel Yönetimler 99-100) dilimler.
3. **Doğrulama:** Tüm sayıları sabit invariantlarla karşılaştırır; uyuşmazlık
   varsa süreç hata koduyla biter.

Çıktılar
--------
::

    data/parsed/
      il.json
      ilce.json
      belediye.json
      valilik.json
      kaymakamlik.json
      il_ozel_idaresi.json
      mulki_idare.json
      mevzuat/<key>.json
      summary.json

Kullanım
--------
    python src/pipeline/02_parse.py
    python src/pipeline/02_parse.py --check-only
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
    setup_stdio,
    write_json,
)
from src.pipeline.mulki_rules import (  # noqa: E402
    BuyuksehirKumesi,
    IlGirdi,
    IlceKaydi,
    derive_il_karari,
    derive_ilce_karari,
)
from src.pipeline.parsers.mevzuat_pdf import (  # noqa: E402
    madde_in_range,
    parse_mevzuat_pdf,
)
from src.pipeline.parsers.tbb import parse_tbb_page  # noqa: E402
from src.utils.hashing import (  # noqa: E402
    belediye_id,
    content_hash,
    il_id,
    il_ozel_idaresi_id,
    ilce_id,
    kaymakamlik_id,
    madde_id,
    valilik_id,
)
from src.utils.tr_text import slugify  # noqa: E402
from src.validators.invariants import check_entities, check_counts  # noqa: E402


# ── Manifest yardımcıları ───────────────────────────────────────────────────


def load_manifest(raw_dir: str) -> dict[str, Any]:
    path = resolve_path(Path(raw_dir) / "manifest.json")
    if not path.exists():
        raise FileNotFoundError(
            f"Manifest bulunamadı: {path}. Önce `python src/pipeline/01_fetch_raw.py` çalıştırın."
        )
    return read_json(path)


def manifest_index(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in manifest.get("sources", []) if r.get("ok")}


# ── Mülki idare ─────────────────────────────────────────────────────────────


def build_mulki_idare(
    tbb_html: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    """TBB HTML'inden tüm mülki idare varlıklarını üretir."""
    mulki = config["mulki_idare"]
    il_kodlari = {row["kod"]: row["ad"] for row in mulki["il_kodlari"]}
    if len(il_kodlari) != 81:
        raise ValueError(f"il_kodlari 81 olmalı, alınan: {len(il_kodlari)}")

    province_names = set(il_kodlari.values())
    parsed = parse_tbb_page(tbb_html, known_provinces=province_names)

    # TBB başlıkları ile config adları arasında slug tabanlı eşleme.
    by_slug = {slugify(name): name for name in parsed.provinces}
    missing = [name for name in province_names if slugify(name) not in by_slug]
    if missing:
        raise ValueError(f"TBB'de eksik iller: {sorted(missing)}")

    travel = {
        (il_kodlari[kod]): parsed.provinces[by_slug[slugify(il_kodlari[kod])]]
        for kod in sorted(il_kodlari)
    }

    bsb = BuyuksehirKumesi(mulki["buyuksehir_iller"])
    if len(bsb) != 30:
        raise ValueError(f"buyuksehir_iller 30 olmalı, alınan: {len(bsb)}")

    iller: list[dict[str, Any]] = []
    ilceler: list[dict[str, Any]] = []
    belediyeler: list[dict[str, Any]] = []
    valilikler: list[dict[str, Any]] = []
    kaymakamliklar: list[dict[str, Any]] = []
    ozel_idaresi: list[dict[str, Any]] = []

    for kod in sorted(il_kodlari):
        ad = il_kodlari[kod]
        entries = travel[ad]
        is_bsb = ad in bsb

        # BSB kaydını ayır; kalanlar ilçe belediyeleridir.
        bsb_entry = None
        ilce_entries: list[tuple[str, str]] = []
        for name, website in entries:
            if is_bsb and name.endswith("Büyükşehir Belediyesi"):
                bsb_entry = (name, website)
            else:
                ilce_entries.append((name, website))

        ilce_sayisi = len(ilce_entries)
        il = derive_il_karari(
            IlGirdi(kod=kod, ad=ad, buyuksehir=is_bsb, ilce_sayisi=ilce_sayisi)
        )
        iid = il_id(kod)

        iller.append(
            {
                "id": iid,
                "kod": il.kod,
                "ad": il.ad,
                "slug": il.slug,
                "buyuksehir": il.buyuksehir,
                "il_ozel_idaresi": il.il_ozel_idaresi,
                "ilce_sayisi": il.ilce_sayisi,
                "kaymakamlik_sayisi": il.kaymakamlik_sayisi,
                "valilik_id": valilik_id(kod),
            }
        )

        valilikler.append(
            {
                "id": valilik_id(kod),
                "ad": f"{ad} Valiliği",
                "il_id": iid,
                "il_kodu": il.kod,
            }
        )

        if il.il_ozel_idaresi:
            ozel_idaresi.append(
                {
                    "id": il_ozel_idaresi_id(kod),
                    "ad": f"{ad} İl Özel İdaresi",
                    "il_id": iid,
                    "il_kodu": il.kod,
                }
            )

        if is_bsb:
            if bsb_entry is None:
                raise ValueError(f"{ad}: büyükşehir belediyesi kaydı bulunamadı")
            belediyeler.append(
                {
                    "id": belediye_id("bsb", kod),
                    "ad": bsb_entry[0],
                    "tur": "bsb",
                    "il_id": iid,
                    "il_kodu": il.kod,
                    "ilce_id": None,
                    "website": bsb_entry[1],
                }
            )

        for name, website in ilce_entries:
            kayit = IlceKaydi(il_adi=ad, belediye_adi=name, website=website)
            ilce_adi = kayit.ilce_adi
            tur = "buyuksehir_ilce" if is_bsb else "ilce"
            karar = derive_ilce_karari(il, ilce_adi, belediye_turu=tur)
            iid_ilce = ilce_id(kod, ilce_adi)
            bid = (
                belediye_id("bsb", kod)
                if tur == "bsb"
                else belediye_id(tur, kod, ilce_adi=ilce_adi)
            )

            ilceler.append(
                {
                    "id": iid_ilce,
                    "ad": karar.ad,
                    "slug": karar.slug,
                    "il_id": iid,
                    "il_kodu": il.kod,
                    "il_adi": il.ad,
                    "merkez": karar.merkez,
                    "kaymakamlik": karar.kaymakamlik,
                    "il_ozel_idaresi": karar.il_ozel_idaresi,
                    "belediye_turu": karar.belediye_turu,
                    "belediye_id": bid,
                }
            )
            belediyeler.append(
                {
                    "id": bid,
                    "ad": name,
                    "tur": tur,
                    "il_id": iid,
                    "il_kodu": il.kod,
                    "ilce_id": iid_ilce,
                    "website": website,
                }
            )
            if karar.kaymakamlik:
                kaymakamliklar.append(
                    {
                        "id": kaymakamlik_id(kod, ilce_adi),
                        "ad": f"{ilce_adi} Kaymakamlığı",
                        "il_id": iid,
                        "ilce_id": iid_ilce,
                        "il_kodu": il.kod,
                    }
                )

    counts = {
        "il": len(iller),
        "ilce": len(ilceler),
        "belediye": len(belediyeler),
        "buyuksehir_belediyesi": sum(1 for i in iller if i["buyuksehir"]),
        "il_ozel_idaresi": len(ozel_idaresi),
        "kaymakamlik": len(kaymakamliklar),
        "kaymakamligi_olmayan_il_merkezi": sum(
            1 for i in ilceler if i["merkez"] and not i["kaymakamlik"]
        ),
    }

    report = check_entities(
        iller=iller,
        ilceler=ilceler,
        belediyeler=belediyeler,
        kaymakamliklar=kaymakamliklar,
        il_ozel_idaresi=ozel_idaresi,
        invariants=config["invariants"],
    )

    return {
        "iller": iller,
        "ilceler": ilceler,
        "belediyeler": belediyeler,
        "valilikler": valilikler,
        "kaymakamliklar": kaymakamliklar,
        "il_ozel_idaresi": ozel_idaresi,
        "counts": counts,
        "invariants": report,
        "warnings": parsed.warnings,
    }


# ── Mevzuat ─────────────────────────────────────────────────────────────────


def build_mevzuat(
    doc: dict[str, Any],
    pdf_bytes: bytes,
) -> dict[str, Any]:
    """Bir mevzuat PDF'ini madde/fıkra/bent yapısına çevirir."""
    parsed = parse_mevzuat_pdf(pdf_bytes)
    by_no = parsed.by_number()

    selected: list[Any] = parsed.articles
    sections_meta: list[dict[str, Any]] = []

    if doc.get("scope") == "sections":
        selectors = doc.get("section_selector") or []
        selected = []
        seen: set[str] = set()
        for sel in selectors:
            spec = sel.get("madde_range", "")
            matched = [a for a in parsed.articles if madde_in_range(a.madde_no, spec)]
            if not matched:
                raise ValueError(
                    f"{doc['key']}: '{sel['section_key']}' için madde bulunamadı (aralık={spec})"
                )
            for a in matched:
                if a.madde_no not in seen:
                    selected.append(a)
                    seen.add(a.madde_no)
            sections_meta.append(
                {
                    "section_key": sel["section_key"],
                    "kurum": sel.get("kurum"),
                    "madde_range": spec,
                    "primary_madde": sel.get("primary_madde"),
                    "related_maddeler": sel.get("related_maddeler", []),
                    "maddeler": [a.madde_no for a in matched],
                    "page": matched[0].page,
                }
            )
        selected.sort(key=lambda a: int(a.madde_no.split("/")[0]))

    articles = []
    for a in selected:
        payload = a.to_dict()
        payload.update(
            {
                "id": madde_id(doc["mevzuat_no"], a.madde_no),
                "mevzuat_no": doc["mevzuat_no"],
                "mevzuat_adi": doc.get("name"),
                "tertip": doc.get("tertip"),                "hash": content_hash(a.text),
            }
        )
        articles.append(payload)

    return {
        "key": doc["key"],
        "name": doc.get("name"),
        "mevzuat_no": doc["mevzuat_no"],
        "mevzuat_tur": doc.get("mevzuat_tur"),
        "tertip": doc.get("tertip"),
        "scope": doc.get("scope"),
        "primary_format": "pdf",
        "source_url": doc.get("pdf"),
        "pages": parsed.pages,
        "article_count": len(articles),
        "sections": sections_meta,
        "warnings": parsed.warnings,
        "articles": articles,
    }


# ── Ana akış ────────────────────────────────────────────────────────────────


def run(
    config_path: str = "config/sources.yaml",
    *,
    check_only: bool = False,
    quiet: bool = False,
) -> dict[str, Any]:
    setup_stdio()
    log = (lambda *a, **k: None) if quiet else print
    config = load_config(config_path)
    raw_dir = config.get("paths", {}).get("raw", "data/raw")
    parsed_dir = config.get("paths", {}).get("parsed", "data/parsed")
    ensure_dir(parsed_dir)

    manifest = load_manifest(raw_dir)
    index = manifest_index(manifest)

    # ── Mülki idare ──
    tbb_rec = index.get("tbb-belediyeler")
    if not tbb_rec:
        raise RuntimeError("Manifest'te tbb-belediyeler yok; 01_fetch_raw çalıştırılmalı.")
    tbb_html = resolve_path(tbb_rec["path"]).read_text(encoding="utf-8", errors="replace")

    log("[mulki_idare] TBB listesi ayrıştırılıyor…")
    mulki = build_mulki_idare(tbb_html, config)
    counts = mulki["counts"]
    log(
        "    il={il} ilce={ilce} belediye={belediye} bsb={buyuksehir_belediyesi} "
        "ilozelidare={il_ozel_idaresi} kaymakamlik={kaymakamlik}".format(**counts)
    )
    for c in mulki["invariants"].checks:
        log(f"    {'✓' if c.ok else '✗'} {c.name}: {c.actual} (beklenen {c.expected})")

    if not check_only:
        write_json(Path(parsed_dir) / "il.json", _collection("il", mulki["iller"]))
        write_json(Path(parsed_dir) / "ilce.json", _collection("ilce", mulki["ilceler"]))
        write_json(Path(parsed_dir) / "belediye.json", _collection("belediye", mulki["belediyeler"]))
        write_json(Path(parsed_dir) / "valilik.json", _collection("valilik", mulki["valilikler"]))
        write_json(
            Path(parsed_dir) / "kaymakamlik.json",
            _collection("kaymakamlik", mulki["kaymakamliklar"]),
        )
        write_json(
            Path(parsed_dir) / "il_ozel_idaresi.json",
            _collection("il_ozel_idaresi", mulki["il_ozel_idaresi"]),
        )
        write_json(
            Path(parsed_dir) / "mulki_idare.json",
            {
                "generated_at": now_iso(),
                "counts": counts,
                "invariants": mulki["invariants"].to_dict(),
                **{
                    k: mulki[k]
                    for k in (
                        "iller",
                        "ilceler",
                        "belediyeler",
                        "valilikler",
                        "kaymakamliklar",
                        "il_ozel_idaresi",
                    )
                },
            },
        )

    # ── Mevzuat ──
    mevzuat_summary: list[dict[str, Any]] = []
    mevzuat_ok = True
    for doc in config.get("mevzuat", []):
        rec = index.get(doc["key"])
        if not rec:
            print(f"[mevzuat] {doc['key']}: manifest kaydı yok, atlandı", file=sys.stderr)
            mevzuat_ok = False
            continue
        pdf_bytes = resolve_path(rec["path"]).read_bytes()
        log(f"[mevzuat] {doc['key']} ayrıştırılıyor ({len(pdf_bytes)} B)…")
        try:
            result = build_mevzuat(doc, pdf_bytes)
        except Exception as exc:  # noqa: BLE001 - raporlanır, süreç devam eder
            print(f"    HATA: {type(exc).__name__}: {exc}", file=sys.stderr)
            mevzuat_ok = False
            continue
        log(
            f"    {result['pages']} sayfa · {result['article_count']} madde · "
            f"bent={sum(a['bent_count'] for a in result['articles'])}"
        )
        if not check_only:
            write_json(Path(parsed_dir) / "mevzuat" / f"{doc['key']}.json", result)
        mevzuat_summary.append(
            {
                "key": doc["key"],
                "mevzuat_no": doc["mevzuat_no"],
                "pages": result["pages"],
                "article_count": result["article_count"],
                "fikra_count": sum(a["fikra_count"] for a in result["articles"]),
                "bent_count": sum(a["bent_count"] for a in result["articles"]),
                "sections": result["sections"],
                "source_sha256": rec.get("sha256"),
            }
        )

    summary = {
        "generated_at": now_iso(),
        "stage": "02_parse",
        "mulki_idare": {
            "counts": counts,
            "invariants": mulki["invariants"].to_dict(),
            "source_sha256": tbb_rec.get("sha256"),
        },
        "mevzuat": mevzuat_summary,
        "ok": mulki["invariants"].ok and mevzuat_ok,
    }
    if not check_only:
        write_json(Path(parsed_dir) / "summary.json", summary)

    if not mulki["invariants"].ok:
        mulki["invariants"].raise_if_failed()

    log("")
    log(f"Özet: {'BAŞARILI' if summary['ok'] else 'HATALI'}")
    return summary


def _collection(kind: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "generated_at": now_iso(),
        "kind": kind,
        "count": len(items),
        "items": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="02_parse — yapılandırılmış ayrıştırma")
    parser.add_argument("--config", default="config/sources.yaml")
    parser.add_argument("--check-only", action="store_true", help="Dosya yazmadan yalnızca doğrula")
    parser.add_argument("--quiet", action="store_true", help="Adım çıktısını gizle")
    args = parser.parse_args(argv)

    summary = run(args.config, check_only=args.check_only, quiet=args.quiet)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
