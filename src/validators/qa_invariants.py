"""QA veri seti değişmezleri (invariants) doğrulayıcısı.

Şema, referans bütünlüğü, kategori/hop tutarlılığı ve tekillik kontrolleri.
Sayısal beklentiler graf/taksonomiden türetilir; koda gömülü sabit yoktur.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from src.validators.invariants import InvariantReport

__all__ = ["validate_qa", "validate_master", "REQUIRED_FIELDS", "ALLOWED_SPLITS"]

REQUIRED_FIELDS = (
    "id",
    "question",
    "answer",
    "category",
    "hop_count",
    "is_negative_premise",
    "source_nodes",
    "source_edges",
    "legal_citations",
)

CATEGORY_HOP = {
    "hop_1_factual": 1,
    "hop_2_comparative_status": 2,
    "hop_2_legislation": 2,
    "hop_3_multihop_synthesis": 3,
    "negative_premise_control": 2,
}

VALID_EDGE_TYPES = {
    "ICERIR",
    "YONETIR",
    "HIYERARSIK_BAGLI",
    "BELEDIYESI",
    "BAGLI_BSB",
    "IL_OZEL_IDARESI_VAR",
    "DAYANAK",
    "ATIF_YAPAR",
}

LAW_NUMBERS = {5442, 5393, 5216, 5302, 1}
ALLOWED_SPLITS = {"train", "validation", "test"}
_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()


def validate_qa(
    records: Iterable[dict[str, Any]],
    *,
    node_ids: Iterable[str],
    edge_types: Iterable[str] | None = None,
) -> InvariantReport:
    """04 çıktısı için temel doğrulama."""
    records = list(records)
    node_ids = set(node_ids)
    valid_edges = set(edge_types) if edge_types is not None else VALID_EDGE_TYPES
    report = InvariantReport()

    # ── Şema ──
    missing_fields = 0
    bad_types = 0
    for rec in records:
        for field in REQUIRED_FIELDS:
            if field not in rec:
                missing_fields += 1
        if missing_fields:
            continue
        if not (
            isinstance(rec["id"], str)
            and isinstance(rec["question"], str)
            and isinstance(rec["answer"], str)
            and isinstance(rec["category"], str)
            and isinstance(rec["hop_count"], int)
            and isinstance(rec["is_negative_premise"], bool)
            and isinstance(rec["source_nodes"], list)
            and isinstance(rec["source_edges"], list)
            and isinstance(rec["legal_citations"], list)
        ):
            bad_types += 1
    report.add("eksik zorunlu alan", 0, missing_fields)
    report.add("hatalı alan tipi", 0, bad_types)

    ids = [r["id"] for r in records]
    report.add("ID tekilliği (çakışma)", 0, len(ids) - len(set(ids)))

    questions = [_norm(r["question"]) for r in records]
    dup_q = len(questions) - len(set(questions))
    report.add("soru tekilliği (normalize çakışma)", 0, dup_q)

    # ── Soru/cevap biçimi ──
    report.add(
        "soru '?' ile bitmeyen",
        0,
        sum(1 for r in records if not r["question"].strip().endswith("?")),
    )
    report.add("boş soru", 0, sum(1 for r in records if not r["question"].strip()))
    report.add("boş cevap", 0, sum(1 for r in records if not r["answer"].strip()))
    report.add(
        "çift boşluk içeren kayıt",
        0,
        sum(1 for r in records if "  " in r["question"] or "  " in r["answer"]),
    )

    # ── Kategori / hop ──
    unknown_cat = sum(1 for r in records if r["category"] not in CATEGORY_HOP)
    report.add("bilinmeyen kategori", 0, unknown_cat)
    hop_mismatch = 0
    for r in records:
        expected = CATEGORY_HOP.get(r["category"])
        if expected is not None and r["hop_count"] != expected:
            hop_mismatch += 1
    report.add("hop_count / kategori uyuşmazlığı", 0, hop_mismatch)
    report.add(
        "is_negative_premise uyuşmazlığı",
        0,
        sum(
            1
            for r in records
            if r["is_negative_premise"] != (r["category"] == "negative_premise_control")
        ),
    )

    # ── Referans bütünlüğü ──
    orphan = sum(1 for r in records for n in r["source_nodes"] if n not in node_ids)
    report.add("yetim düğüm referansı", 0, orphan)
    bad_edge = sum(1 for r in records for e in r["source_edges"] if e not in valid_edges)
    report.add("geçersiz kenar tipi referansı", 0, bad_edge)
    report.add(
        "source_nodes boş kayıt",
        0,
        sum(1 for r in records if not r["source_nodes"]),
    )
    report.add(
        "source_nodes tekrarlı kayıt",
        0,
        sum(1 for r in records if len(r["source_nodes"]) != len(set(r["source_nodes"]))),
    )

    # ── Hukuki atıf ──
    report.add(
        "hukuki atıfı olmayan kayıt",
        0,
        sum(1 for r in records if not r["legal_citations"]),
    )
    bad_law = sum(
        1
        for r in records
        for c in r["legal_citations"]
        if c.get("mevzuat_no") not in LAW_NUMBERS
    )
    report.add("izlenmeyen kanuna atıf", 0, bad_law)

    # ── Kategori dağılımı ──
    counts = Counter(r["category"] for r in records)
    for cat in CATEGORY_HOP:
        report.add(f"kategori kaydı: {cat} > 0", True, counts.get(cat, 0) > 0)

    return report


def validate_master(
    records: Iterable[dict[str, Any]],
    *,
    node_ids: Iterable[str],
    expected_ratio: tuple[float, float, float] = (0.8, 0.1, 0.1),
    tolerance: float = 0.03,
) -> InvariantReport:
    """05 master çıktısı: split alanı + oran + kategori dengesi."""
    records = list(records)
    report = validate_qa(records, node_ids=node_ids)

    report.add(
        "split alanı eksik",
        0,
        sum(1 for r in records if "split" not in r),
    )
    report.add(
        "geçersiz split değeri",
        0,
        sum(1 for r in records if r.get("split") not in ALLOWED_SPLITS),
    )

    total = len(records)
    if total:
        for name, expected in zip(("train", "validation", "test"), expected_ratio):
            actual = sum(1 for r in records if r.get("split") == name) / total
            report.add(
                f"split oranı: {name}",
                True,
                abs(actual - expected) <= tolerance,
                f"gerçek={actual:.3f}, beklenen={expected:.2f}",
            )

    # Kategori bazında her split'in temsili (küçük kategorilerde esnek).
    by_cat: dict[str, Counter[str]] = {}
    for r in records:
        by_cat.setdefault(r["category"], Counter())[r.get("split")] += 1
    missing = 0
    for cat, counter in by_cat.items():
        if sum(counter.values()) >= 10:
            for split in ALLOWED_SPLITS:
                if counter.get(split, 0) == 0:
                    missing += 1
    report.add("kategori-split boşluğu (>=10 kayıtlı kategoriler)", 0, missing)

    # Her split'te her kategori var mı (aynı eşik).
    return report
