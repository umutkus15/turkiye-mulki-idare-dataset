"""Değişmez (invariant) doğrulamaları.

Boru hattının her aşaması, ürettiği veriyi bu modüldeki sabit eşiklerle
karşılaştırır. Tek bir sayı bile kayarsa süreç **başarısız** olur; sessiz
bozulma kabul edilmez.

Bağımsız referans sayılar (config → invariants):
81 il · 973 ilçe · 30 büyükşehir · 51 il özel idaresi · 922 kaymakamlık ·
51 kaymakamlığı olmayan il merkezi.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

__all__ = ["Check", "InvariantReport", "check_counts", "check_entities"]


@dataclass(slots=True)
class Check:
    name: str
    expected: Any
    actual: Any
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "expected": self.expected,
            "actual": self.actual,
            "ok": self.ok,
            "detail": self.detail,
        }


@dataclass(slots=True)
class InvariantReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def add(self, name: str, expected: Any, actual: Any, detail: str = "") -> Check:
        chk = Check(name=name, expected=expected, actual=actual, ok=expected == actual, detail=detail)
        self.checks.append(chk)
        return chk

    def raise_if_failed(self) -> None:
        if self.ok:
            return
        lines = [f"  ✗ {c.name}: beklenen={c.expected!r}, gerçek={c.actual!r} {c.detail}" for c in self.failures]
        raise AssertionError("Invariant ihlali:\n" + "\n".join(lines))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checks": [c.to_dict() for c in self.checks],
            "failure_count": len(self.failures),
        }


def check_counts(counts: dict[str, int], invariants: dict[str, Any]) -> InvariantReport:
    """Sayısal sayaçları sabit eşiklerle karşılaştırır.

    ``counts`` anahtarları: il, ilce, belediye, buyuksehir_belediyesi,
    il_ozel_idaresi, kaymakamlik, kaymakamligi_olmayan_il_merkezi.
    """
    report = InvariantReport()
    mapping = {
        "il": "il",
        "ilce": "ilce",
        "buyuksehir_belediyesi": "buyuksehir_belediyesi",
        "il_ozel_idaresi": "il_ozel_idaresi",
        "kaymakamlik": "kaymakamlik",
        "kaymakamligi_olmayan_il_merkezi": "kaymakamligi_olmayan_il_merkezi",
    }
    for key, inv_key in mapping.items():
        if inv_key not in invariants:
            continue
        report.add(key, invariants[inv_key], counts.get(key, 0))

    # Belediye toplamı = ilçe + büyükşehir (belde hariç, TBB kapsamı).
    if "belediye" in counts:
        expected_belediye = counts.get("ilce", 0) + counts.get("buyuksehir_belediyesi", 0)
        report.add(
            "belediye == ilce + buyuksehir_belediyesi",
            expected_belediye,
            counts["belediye"],
            "(TBB yalnızca büyükşehir/il/ilçe belediyelerini listeler)",
        )

    # Aritmetik tutarlılık.
    if "ilce" in counts and "kaymakamligi_olmayan_il_merkezi" in counts:
        report.add(
            "kaymakamlik == ilce - kaymakamligi_olmayan_il_merkezi",
            counts["ilce"] - counts["kaymakamligi_olmayan_il_merkezi"],
            counts.get("kaymakamlik", 0),
        )
    if "il" in counts and "buyuksehir_belediyesi" in counts:
        report.add(
            "il_ozel_idaresi == il - buyuksehir_belediyesi",
            counts["il"] - counts["buyuksehir_belediyesi"],
            counts.get("il_ozel_idaresi", 0),
        )
    return report


def check_entities(
    *,
    iller: Iterable[dict[str, Any]],
    ilceler: Iterable[dict[str, Any]],
    belediyeler: Iterable[dict[str, Any]],
    kaymakamliklar: Iterable[dict[str, Any]],
    il_ozel_idaresi: Iterable[dict[str, Any]],
    invariants: dict[str, Any],
) -> InvariantReport:
    """Varlık listelerinden sayaçları üretip invariantları doğrular."""
    iller = list(iller)
    ilceler = list(ilceler)
    belediyeler = list(belediyeler)
    kaymakamliklar = list(kaymakamliklar)
    ozel = list(il_ozel_idaresi)

    bsb = [i for i in iller if i.get("buyuksehir")]
    merkez_kaymakamsiz = [i for i in ilceler if i.get("merkez") and not i.get("kaymakamlik")]
    bsb_belediye = [b for b in belediyeler if b.get("tur") == "bsb"]

    counts = {
        "il": len(iller),
        "ilce": len(ilceler),
        "belediye": len(belediyeler),
        "buyuksehir_belediyesi": len(bsb),
        "buyuksehir_belediyesi_belediye": len(bsb_belediye),
        "il_ozel_idaresi": len(ozel),
        "kaymakamlik": len(kaymakamliklar),
        "kaymakamligi_olmayan_il_merkezi": len(merkez_kaymakamsiz),
    }
    report = check_counts(counts, invariants)

    # Büyükşehir il sayısı ile bsb belediye sayısı eşleşmeli.
    report.add("buyuksehir_il == bsb_belediye", len(bsb), len(bsb_belediye))

    # Her ilçenin tam bir belediyesi olmalı (belde hariç).
    report.add(
        "her ilce icin bir belediye",
        len(ilceler),
        len([b for b in belediyeler if b.get("tur") in {"ilce", "buyuksehir_ilce"}]),
    )

    # ID tekilliği.
    for name, items in (
        ("il", iller),
        ("ilce", ilceler),
        ("belediye", belediyeler),
        ("kaymakamlik", kaymakamliklar),
        ("il_ozel_idaresi", ozel),
    ):
        ids = [x.get("id") for x in items]
        report.add(
            f"{name} ID tekilliği",
            0,
            len(ids) - len(set(ids)),
            "0 = çakışma yok",
        )
    return report
