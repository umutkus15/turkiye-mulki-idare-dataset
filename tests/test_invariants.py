"""Invariant doğrulayıcı testleri."""

from __future__ import annotations

import pytest

from src.validators.invariants import check_counts, check_entities

INVARIANTS = {
    "il": 81,
    "ilce": 973,
    "buyuksehir_belediyesi": 30,
    "il_ozel_idaresi": 51,
    "kaymakamlik": 922,
    "kaymakamligi_olmayan_il_merkezi": 51,
}

GOOD_COUNTS = {
    "il": 81,
    "ilce": 973,
    "belediye": 1003,
    "buyuksehir_belediyesi": 30,
    "il_ozel_idaresi": 51,
    "kaymakamlik": 922,
    "kaymakamligi_olmayan_il_merkezi": 51,
}


class TestCheckCounts:
    def test_all_good(self) -> None:
        report = check_counts(GOOD_COUNTS, INVARIANTS)
        assert report.ok, report.failures

    def test_missing_key_counts_zero(self) -> None:
        report = check_counts({"il": 81}, INVARIANTS)
        assert not report.ok
        failed = {c.name for c in report.failures}
        assert "ilce" in failed

    def test_arithmetic_relation(self) -> None:
        bad = dict(GOOD_COUNTS, kaymakamlik=900)
        report = check_counts(bad, INVARIANTS)
        names = {c.name for c in report.failures}
        assert "kaymakamlik" in names
        assert "kaymakamlik == ilce - kaymakamligi_olmayan_il_merkezi" in names

    def test_belediye_sum(self) -> None:
        bad = dict(GOOD_COUNTS, belediye=900)
        report = check_counts(bad, INVARIANTS)
        assert any("belediye ==" in c.name for c in report.failures)

    def test_raise_if_failed(self) -> None:
        report = check_counts({"il": 1}, INVARIANTS)
        with pytest.raises(AssertionError):
            report.raise_if_failed()

    def test_to_dict(self) -> None:
        payload = check_counts(GOOD_COUNTS, INVARIANTS).to_dict()
        assert payload["ok"] is True
        assert payload["failure_count"] == 0
        assert payload["checks"]


class TestCheckEntities:
    def _entities(self):
        iller = [
            {"id": "tr:il:06", "buyuksehir": True},
            {"id": "tr:il:39", "buyuksehir": False},
        ]
        ilceler = [
            {"id": "tr:ilce:06:cankaya", "merkez": True, "kaymakamlik": True},
            {"id": "tr:ilce:39:luleburgaz", "merkez": False, "kaymakamlik": True},
            {"id": "tr:ilce:39:kirklareli", "merkez": True, "kaymakamlik": False},
        ]
        belediyeler = [
            {"id": "tr:belediye:bsb:06", "tur": "bsb"},
            {"id": "tr:belediye:buyuksehir_ilce:06:cankaya", "tur": "buyuksehir_ilce"},
            {"id": "tr:belediye:ilce:39:luleburgaz", "tur": "ilce"},
            {"id": "tr:belediye:ilce:39:kirklareli", "tur": "ilce"},
        ]
        kaymakamliklar = [
            {"id": "tr:kaymakamlik:06:cankaya"},
            {"id": "tr:kaymakamlik:39:luleburgaz"},
        ]
        ozel = [{"id": "tr:ilozelidare:39"}]
        return iller, ilceler, belediyeler, kaymakamliklar, ozel

    def test_small_set_relations(self) -> None:
        iller, ilceler, belediyeler, kaymakamliklar, ozel = self._entities()
        report = check_entities(
            iller=iller,
            ilceler=ilceler,
            belediyeler=belediyeler,
            kaymakamliklar=kaymakamliklar,
            il_ozel_idaresi=ozel,
            invariants={},  # sabit eşik yok; yalnızca iç tutarlılık
        )
        assert report.ok, report.failures

    def test_duplicate_id_detected(self) -> None:
        iller, ilceler, belediyeler, kaymakamliklar, ozel = self._entities()
        ilceler = ilceler + [dict(ilceler[0])]
        report = check_entities(
            iller=iller,
            ilceler=ilceler,
            belediyeler=belediyeler,
            kaymakamliklar=kaymakamliklar,
            il_ozel_idaresi=ozel,
            invariants={},
        )
        assert not report.ok
        assert any("ID tekilliği" in c.name for c in report.failures)

    def test_all_provinces_kaymakamlik_missing(self) -> None:
        # Büyükşehirde kaymakamlık eksikse iç tutarlılık kuralı yakalar.
        iller = [{"id": "tr:il:06", "buyuksehir": True}]
        ilceler = [{"id": "tr:ilce:06:cankaya", "merkez": True, "kaymakamlik": False}]
        report = check_entities(
            iller=iller,
            ilceler=ilceler,
            belediyeler=[{"id": "tr:belediye:bsb:06", "tur": "bsb"}],
            kaymakamliklar=[],
            il_ozel_idaresi=[],
            invariants={},
        )
        # ilçe sayısı 1, kaymakamlık 0 → ilişki bozulur
        assert not report.ok
