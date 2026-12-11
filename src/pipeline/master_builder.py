"""Master veri seti paketleme — tekilleştirme, doğrulama, deterministik split.

`05_build_master_qa.py` bu modülü çağırır. Split, sabit seed ile
kategori-dengeli ve deterministiktir: aynı girdi her zaman aynı bölünmeyi verir.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "SPLIT_SEED",
    "SPLIT_RATIOS",
    "MASTER_FIELDS",
    "load_qa_records",
    "dedupe_records",
    "assign_splits",
    "build_master",
    "master_hash",
]

SPLIT_SEED = 20261210
SPLIT_RATIOS = {"train": 0.8, "validation": 0.1, "test": 0.1}

MASTER_FIELDS = (
    "id",
    "question",
    "answer",
    "category",
    "hop_count",
    "is_negative_premise",
    "source_nodes",
    "source_edges",
    "legal_citations",
    "split",
)

_SPLIT_ORDER = ("train", "validation", "test")


def load_qa_records(path: str | Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                records.append(json.loads(line))
    return records


# ── Tekilleştirme ───────────────────────────────────────────────────────────


def dedupe_records(
    records: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """ID ve normalize edilmiş soru bazında tekilleştirir.

    Girdi sırası korunur; ilk görülen kayıt tutulur. Bu, üretimin sıralı
    olması sayesinde deterministiktir.

    Ek olarak aynı cevap metnini paylaşan kayıtlar **sayılır** ancak
    silinmez: farklı sorulara aynı cevabın verilmesi eğitim verisinde
    meşru olabilir (ör. liste soruları). Bu metrik yalnızca raporlanır.
    """
    by_id: dict[str, dict[str, Any]] = {}
    seen_question: dict[str, str] = {}
    answer_counts: Counter[str] = Counter()
    stats = {"input": 0, "duplicate_id": 0, "duplicate_question": 0, "kept": 0}

    for rec in records:
        stats["input"] += 1
        rid = rec["id"]
        if rid in by_id:
            stats["duplicate_id"] += 1
            continue

        qkey = " ".join(rec["question"].split()).strip().casefold()
        if qkey in seen_question:
            stats["duplicate_question"] += 1
            continue

        seen_question[qkey] = rid
        by_id[rid] = rec
        stats["kept"] += 1
        answer_counts[" ".join(rec["answer"].split()).strip().casefold()] += 1

    stats["shared_answer_records"] = sum(c for c in answer_counts.values() if c > 1)
    return list(by_id.values()), stats


# ── Deterministik, kategori-dengeli split ───────────────────────────────────


def _stable_rank(record_id: str, salt: int) -> str:
    """Kayıt kimliğinden kararlı, seed'e bağlı sıralama anahtarı."""
    return hashlib.sha256(f"{salt}:{record_id}".encode("utf-8")).hexdigest()


def assign_splits(
    records: Iterable[dict[str, Any]],
    *,
    seed: int = SPLIT_SEED,
    ratios: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Her kategoriyi kendi içinde %80/10/10 oranında böler.

    Kategori içinde kayıtlar seed'e bağlı kararlı hash ile sıralanır;
    böylece çıktı, girdi sırasından bağımsız olarak deterministiktir.
    """
    ratios = ratios or SPLIT_RATIOS
    total_ratio = sum(ratios.values())
    if abs(total_ratio - 1.0) > 1e-9:
        raise ValueError(f"Oranların toplamı 1.0 olmalı: {total_ratio}")

    # random modülünü yalnızca rastgelelik gerektirmeyen sıralama için kullanmıyoruz;
    # dağıtım tamamen hash tabanlıdır (platformdan bağımsız determinizm).
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_category[rec["category"]].append(rec)

    result: list[dict[str, Any]] = []
    for category in sorted(by_category):
        items = sorted(by_category[category], key=lambda r: _stable_rank(r["id"], seed))
        n = len(items)
        n_val = round(n * ratios["validation"])
        n_test = round(n * ratios["test"])
        # Kenar durumlar: küçük kategorilerde de üç bölüm dolu olsun.
        if n >= 3:
            n_val = max(1, n_val) if ratios["validation"] > 0 else n_val
            n_test = max(1, n_test) if ratios["test"] > 0 else n_test
            while n_val + n_test > n - 1:
                if n_val > n_test:
                    n_val -= 1
                else:
                    n_test -= 1
        n_train = n - n_val - n_test
        for idx, rec in enumerate(items):
            if idx < n_train:
                split = "train"
            elif idx < n_train + n_val:
                split = "validation"
            else:
                split = "test"
            result.append({**rec, "split": split})
    return result


def _split_counts(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    records = list(records)
    total = len(records)
    by_split = Counter(r["split"] for r in records)
    per_category: dict[str, dict[str, int]] = {}
    for rec in records:
        per_category.setdefault(rec["category"], {}).setdefault(rec["split"], 0)
        per_category[rec["category"]][rec["split"]] += 1
    return {
        "total": total,
        "by_split": {s: by_split.get(s, 0) for s in _SPLIT_ORDER},
        "ratio": {
            s: round(by_split.get(s, 0) / total, 4) if total else 0.0
            for s in _SPLIT_ORDER
        },
        "per_category": {k: dict(sorted(v.items())) for k, v in sorted(per_category.items())},
    }


def _normalize_text(text: str) -> str:
    """Hash öncesi metin normalizasyonu (boşluk sadeleştirme)."""
    return " ".join(text.split())


def master_hash(records: Iterable[dict[str, Any]]) -> str:
    """Kayıt listesinin sırasından bağımsız kararlı içerik özeti.

    Her kayıttan ``id | split | question | answer`` alanları alınır; böylece
    soru veya cevap metnindeki herhangi bir değişiklik özeti değiştirir.
    Metinler boşluk açısından normalize edilir; sıralama ``id`` üzerindendir.
    """
    rows = sorted(
        "|".join(
            (
                r["id"],
                r.get("split", ""),
                _normalize_text(r.get("question", "")),
                _normalize_text(r.get("answer", "")),
            )
        )
        for r in records
    )
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def build_master(
    records: Iterable[dict[str, Any]],
    *,
    node_ids: Iterable[str],
    seed: int = SPLIT_SEED,
) -> dict[str, Any]:
    """Tekilleştir → split → istatistik üret."""
    node_ids = set(node_ids)
    deduped, dedupe_stats = dedupe_records(records)
    assigned = assign_splits(deduped, seed=seed)
    assigned.sort(key=lambda r: (r["category"], r["id"]))

    counts = _split_counts(assigned)
    referenced = {n for r in assigned for n in r["source_nodes"]}
    orphan_refs = sum(1 for r in assigned for n in r["source_nodes"] if n not in node_ids)

    stats = {
        "stage": "05_build_master_qa",
        "seed": seed,
        "ratios_target": SPLIT_RATIOS,
        "dedupe": dedupe_stats,
        "splits": counts,
        "integrity": {
            "orphan_node_references": orphan_refs,
            "distinct_nodes_referenced": len(referenced),
            "graph_nodes_expected": len(node_ids),
            "coverage_ratio": round(len(referenced) / len(node_ids), 4) if node_ids else 0.0,
        },
        "quality": {
            "unique_questions": len({" ".join(r["question"].split()).casefold() for r in assigned}),
            "unique_answers": len({" ".join(r["answer"].split()).casefold() for r in assigned}),
            "with_legal_citation": sum(1 for r in assigned if r["legal_citations"]),
            "negative_premise": sum(1 for r in assigned if r["is_negative_premise"]),
        },
        "by_category": {k: v for k, v in sorted(Counter(r["category"] for r in assigned).items())},
        "by_hop_count": {
            str(k): v for k, v in sorted(Counter(r["hop_count"] for r in assigned).items())
        },
        "content_hash": master_hash(assigned),
        "content_hash_scope": "id|split|question|answer (whitespace-normalized)",
    }
    return {"records": assigned, "stats": stats}


# `random` importu modül sözleşmesinde tutuluyor: gelecekteki stratified
# örnekleme ihtiyaçları için tek yerden yönetilir. (Kullanılmıyorsa lint temiz.)
del random
