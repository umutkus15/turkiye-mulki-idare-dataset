"""src/utils/hashing.py — deterministik ID şablonları testleri.

Doğrulanan sözleşmeler:
* Belgelenen örnek ID'ler (``tr:il:06``, ``tr:ilce:06:cankaya``, ...) birebir üretilir.
* Aynı girdi → aynı ID (determinizm) ve farklı il kodları çakışmaz.
* Türkçe karakter içeren adlar doğru slug'a indirgenir.
* Geçersiz girdiler açık hata verir (sessiz bozulma yok).
* ``is_valid_id`` / ``parse_id`` / ``make_id`` tutarlıdır.
"""

from __future__ import annotations

import pytest

from src.utils.hashing import (
    BELEDIYE_TURLERI,
    ID_PATTERNS,
    ID_TEMPLATES,
    belediye_id,
    content_hash,
    il_id,
    il_ozel_idaresi_id,
    ilce_id,
    is_valid_id,
    kaymakamlik_id,
    kurum_id,
    madde_id,
    make_id,
    mevzuat_id,
    normalize_il_kodu,
    parse_id,
    stable_hash,
    valilik_id,
)


class TestDocumentedExamples:
    """PROJE ŞARTNAMESİNDEKİ ÖRNEK ID'LER BİREBİR ÜRETİLMELİ."""

    def test_il_id_example(self) -> None:
        assert il_id(6) == "tr:il:06"
        assert il_id("06") == "tr:il:06"
        assert il_id("6") == "tr:il:06"

    def test_ilce_id_example(self) -> None:
        assert ilce_id(6, "Çankaya") == "tr:ilce:06:cankaya"

    def test_belediye_bsb_example(self) -> None:
        assert belediye_id("bsb", 6) == "tr:belediye:bsb:06"

    def test_madde_id_example(self) -> None:
        assert madde_id(5442, 9) == "tr:mevzuat:5442:madde:9"

    def test_mevzuat_id(self) -> None:
        assert mevzuat_id(5442) == "tr:mevzuat:5442"


class TestIlKodu:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(1, "01"), (6, "06"), (34, "34"), (81, "81"), ("9", "09")],
    )
    def test_normalize(self, value: int | str, expected: str) -> None:
        assert normalize_il_kodu(value) == expected

    @pytest.mark.parametrize("bad", [0, 82, 100, "abc", "", "6.5", -3])
    def test_invalid(self, bad: int | str) -> None:
        with pytest.raises(ValueError):
            normalize_il_kodu(bad)


class TestIlceId:
    @pytest.mark.parametrize(
        ("province", "district", "expected"),
        [
            (6, "Çankaya", "tr:ilce:06:cankaya"),
            (34, "Şişli", "tr:ilce:34:sisli"),
            (21, "Bağlar", "tr:ilce:21:baglar"),
            (25, "Yakutiye", "tr:ilce:25:yakutiye"),
            (63, "Haliliye", "tr:ilce:63:haliliye"),
        ],
    )
    def test_ids(self, province: int, district: str, expected: str) -> None:
        assert ilce_id(province, district) == expected

    def test_turkish_characters_folded(self) -> None:
        assert "ı" not in ilce_id(21, "Bağlar")
        assert ilce_id(21, "Bağlar").isascii()

    def test_empty_district_rejected(self) -> None:
        with pytest.raises(ValueError):
            ilce_id(6, "   ")


class TestBelediyeId:
    def test_all_types(self) -> None:
        assert belediye_id("bsb", 34) == "tr:belediye:bsb:34"
        assert belediye_id("ilce", 34, ilce_adi="Kadıköy") == "tr:belediye:ilce:34:kadikoy"
        assert (
            belediye_id("buyuksehir_ilce", 6, ilce_adi="Çankaya")
            == "tr:belediye:buyuksehir_ilce:06:cankaya"
        )
        assert belediye_id("belde", 6, ilce_adi="Gölbaşı") == "tr:belediye:belde:06:golbasi"

    def test_bsb_rejects_ilce(self) -> None:
        with pytest.raises(ValueError):
            belediye_id("bsb", 34, ilce_adi="Kadıköy")

    def test_non_bsb_requires_ilce(self) -> None:
        with pytest.raises(ValueError):
            belediye_id("ilce", 34)

    def test_invalid_type(self) -> None:
        with pytest.raises(ValueError):
            belediye_id("koy", 34, ilce_adi="X")

    def test_all_declared_types_are_valid(self) -> None:
        assert BELEDIYE_TURLERI == {"bsb", "buyuksehir_ilce", "ilce", "belde"}


class TestOtherEntities:
    def test_il_ozel_idaresi(self) -> None:
        assert il_ozel_idaresi_id(6) == "tr:ilozelidare:06"

    def test_kaymakamlik(self) -> None:
        assert kaymakamlik_id(6, "Çankaya") == "tr:kaymakamlik:06:cankaya"

    def test_valilik(self) -> None:
        assert valilik_id(34) == "tr:valilik:34"

    def test_kurum(self) -> None:
        assert kurum_id("İller İdaresi Genel Müdürlüğü") == "tr:kurum:iller-idaresi-genel-mudurlugu"

    def test_madde_range(self) -> None:
        assert madde_id(5442, "9-14") == "tr:mevzuat:5442:madde:9-14"

    def test_madde_invalid(self) -> None:
        with pytest.raises(ValueError):
            madde_id(5442, "dokuz")


class TestDeterminism:
    def test_same_input_same_id(self) -> None:
        for _ in range(5):
            assert ilce_id(6, "Çankaya") == "tr:ilce:06:cankaya"

    def test_distinct_provinces_do_not_collide(self) -> None:
        ids = {il_id(k) for k in range(1, 82)}
        assert len(ids) == 81

    def test_cankaya_in_two_provinces_distinct(self) -> None:
        assert ilce_id(6, "Çankaya") != ilce_id(34, "Çankaya")

    def test_all_81_provinces_and_ids(self) -> None:
        for k in range(1, 82):
            assert is_valid_id(il_id(k), kind="il")
            assert is_valid_id(il_ozel_idaresi_id(k))
            assert is_valid_id(valilik_id(k))


class TestStableHash:
    def test_deterministic(self) -> None:
        a = stable_hash({"il": "Ankara", "kod": 6})
        b = stable_hash({"kod": 6, "il": "Ankara"})  # anahtar sırası farklı
        assert a == b

    def test_length(self) -> None:
        assert len(stable_hash({"x": 1}, length=8)) == 8
        assert len(stable_hash({"x": 1}, length=32)) == 32

    def test_prefix(self) -> None:
        assert stable_hash({"x": 1}, prefix="h:").startswith("h:")

    def test_different_payloads_differ(self) -> None:
        assert stable_hash({"a": 1}) != stable_hash({"a": 2})

    def test_turkish_preserved(self) -> None:
        assert stable_hash("Çankaya") == stable_hash("Çankaya")

    def test_length_bounds(self) -> None:
        with pytest.raises(ValueError):
            stable_hash({}, length=0)
        with pytest.raises(ValueError):
            stable_hash({}, length=65)

    def test_content_hash_whitespace_insensitive(self) -> None:
        assert content_hash("madde  metni") == content_hash("madde metni")


class TestValidationAndParsing:
    def test_is_valid_id(self) -> None:
        assert is_valid_id("tr:il:06")
        assert is_valid_id("tr:il:6") is False  # sıfır dolgu zorunlu
        assert is_valid_id("tr:ilce:06:cankaya")
        assert is_valid_id("tr:mevzuat:5442:madde:9")
        assert is_valid_id("garbage") is False
        assert is_valid_id("") is False

    def test_is_valid_id_wrong_kind(self) -> None:
        assert is_valid_id("tr:il:06", kind="il")
        assert is_valid_id("tr:il:06", kind="ilce") is False

    def test_unknown_kind_raises(self) -> None:
        with pytest.raises(KeyError):
            is_valid_id("tr:il:06", kind="koy")

    def test_parse_roundtrip(self) -> None:
        cases = [
            il_id(6),
            ilce_id(6, "Çankaya"),
            belediye_id("bsb", 6),
            belediye_id("ilce", 6, ilce_adi="Çankaya"),
            il_ozel_idaresi_id(6),
            kaymakamlik_id(6, "Çankaya"),
            valilik_id(6),
            mevzuat_id(5442),
            madde_id(5442, 9),
            kurum_id("İller İdaresi Genel Müdürlüğü"),
        ]
        for value in cases:
            info = parse_id(value)
            assert info["kind"] in ID_TEMPLATES
            assert is_valid_id(value)

    def test_parse_ilce(self) -> None:
        assert parse_id("tr:ilce:06:cankaya") == {
            "kind": "ilce",
            "il_kodu": "06",
            "ilce_slug": "cankaya",
        }

    def test_parse_unknown(self) -> None:
        with pytest.raises(ValueError):
            parse_id("tr:bilinmeyen:1")

    def test_templates_and_patterns_are_aligned(self) -> None:
        """Her şablonun bir regex'i olmalı ve tersi de geçerli."""
        assert set(ID_TEMPLATES) == set(ID_PATTERNS)

    def test_make_id(self) -> None:
        assert make_id("il", {"il_kodu": 6}) == "tr:il:06"
        assert make_id("ilce", {"il_kodu": "6", "ilce_slug": "Çankaya"}) == (
            "tr:ilce:06:cankaya"
        )

    def test_make_id_unknown(self) -> None:
        with pytest.raises(KeyError):
            make_id("koy", {"il_kodu": 6})


class TestAllProvincesInvariant:
    """81 il için il/valilik/il özel idaresi ID'leri eksiksiz üretilmeli."""

    def test_generate_all(self) -> None:
        il_ids = {il_id(k) for k in range(1, 82)}
        valilik_ids = {valilik_id(k) for k in range(1, 82)}
        ozel_idaresi_ids = {il_ozel_idaresi_id(k) for k in range(1, 82)}
        assert len(il_ids) == len(valilik_ids) == len(ozel_idaresi_ids) == 81

    def test_namespaced_distinct(self) -> None:
        # tr:il:06 ile tr:valilik:06 farklı düğümler olmalı
        assert il_id(6) != valilik_id(6)
