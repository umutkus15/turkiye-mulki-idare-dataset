"""Türkçe hâl eki motoru testleri (ünlü uyumu + ünsüz benzeşmesi).

Kapsam: 4 hâl × 81 il × ünsüzle/ünlüyle biten isimler, kaynaştırma
harfleri ve "fıstıkçı şahap" kuralı. Ayrıca ``with_case`` çıktıları.
"""

from __future__ import annotations

import pytest

from src.utils.tr_text import (
    accusative_suffix,
    case_suffix,
    dative_suffix,
    genitive_suffix,
    locative_suffix,
    with_case,
)

PROVINCES = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Amasya", "Ankara",
    "Antalya", "Artvin", "Aydın", "Balıkesir", "Bilecik", "Bingöl",
    "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı",
    "Çorum", "Denizli", "Diyarbakır", "Edirne", "Elazığ", "Erzincan",
    "Erzurum", "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane",
    "Hakkâri", "Hatay", "Isparta", "Mersin", "İstanbul", "İzmir",
    "Kars", "Kastamonu", "Kayseri", "Kırklareli", "Kırşehir", "Kocaeli",
    "Konya", "Kütahya", "Malatya", "Manisa", "Kahramanmaraş", "Mardin",
    "Muğla", "Muş", "Nevşehir", "Niğde", "Ordu", "Rize", "Sakarya",
    "Samsun", "Siirt", "Sinop", "Sivas", "Tekirdağ", "Tokat", "Trabzon",
    "Tunceli", "Şanlıurfa", "Uşak", "Van", "Yozgat", "Zonguldak",
    "Aksaray", "Bayburt", "Karaman", "Kırıkkale", "Batman", "Şırnak",
    "Bartın", "Ardahan", "Iğdır", "Yalova", "Karabük", "Kilis",
    "Osmaniye", "Düzce",
]


class TestLocative:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Ankara", "da"),     # ünlü + art ünlü
            ("Kars", "ta"),       # s ünsüzü → t, art ünlü
            ("Ürgüp", "te"),      # p ünsüzü → t, ön ünlü
            ("İzmir", "de"),      # ön ünlü
            ("Muş", "ta"),        # ş → t
            ("Uşak", "ta"),       # k → t
            ("Sinop", "ta"),      # p → t
            ("Bolu", "da"),       # art-yuvarlak
            ("Tunceli", "de"),    # ön
            ("Hakkâri", "de"),    # â≠a değil; son ünlü i → ön
            ("Iğdır", "da"),      # ı → art
            ("Şanlıurfa", "da"),
            ("Çankırı", "da"),
            ("Kütahya", "da"),
            ("Kadıköy", "de"),
            ("Çankaya", "da"),
        ],
    )
    def test_suffix(self, name: str, expected: str) -> None:
        assert locative_suffix(name) == expected

    def test_all_provinces_produce_valid_suffix(self) -> None:
        for p in PROVINCES:
            assert locative_suffix(p) in {"da", "de", "ta", "te"}


class TestGenitive:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Ankara", "nın"),    # ünlü + kaynaştırma n
            ("Kars", "ın"),
            ("Ürgüp", "ün"),
            ("İzmir", "in"),
            ("Muş", "un"),
            ("Bolu", "nun"),
            ("Tunceli", "nin"),
            ("Hakkâri", "nin"),
            ("Iğdır", "ın"),
            ("Şanlıurfa", "nın"),
            ("Kadıköy", "ün"),
            ("Çankaya", "nın"),
        ],
    )
    def test_suffix(self, name: str, expected: str) -> None:
        assert genitive_suffix(name) == expected

    def test_vowel_ending_uses_consonant_n(self) -> None:
        for name in ("Ankara", "Bolu", "Tunceli", "Şanlıurfa"):
            assert genitive_suffix(name).startswith("n")

    def test_consonant_ending_has_no_n_prefix(self) -> None:
        for name in ("Kars", "Ürgüp", "İzmir", "Muş"):
            assert not genitive_suffix(name).startswith("n")


class TestDative:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Ankara", "ya"),     # kaynaştırma y
            ("Kars", "a"),
            ("Ürgüp", "e"),
            ("İzmir", "e"),
            ("Muş", "a"),
            ("Bolu", "ya"),
            ("Tunceli", "ye"),
            ("Hakkâri", "ye"),
            ("Iğdır", "a"),
            ("Kadıköy", "e"),
        ],
    )
    def test_suffix(self, name: str, expected: str) -> None:
        assert dative_suffix(name) == expected


class TestAccusative:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Ankara", "yı"),
            ("Kars", "ı"),
            ("Ürgüp", "ü"),
            ("İzmir", "i"),
            ("Muş", "u"),
            ("Bolu", "yu"),
            ("Tunceli", "yi"),
            ("Hakkâri", "yi"),
            ("Kadıköy", "ü"),
        ],
    )
    def test_suffix(self, name: str, expected: str) -> None:
        assert accusative_suffix(name) == expected


class TestWithCase:
    @pytest.mark.parametrize(
        ("name", "case", "expected"),
        [
            ("Kars", "locative", "Kars'ta"),
            ("Ürgüp", "locative", "Ürgüp'te"),
            ("Ankara", "locative", "Ankara'da"),
            ("İzmir", "genitive", "İzmir'in"),
            ("Ankara", "genitive", "Ankara'nın"),
            ("Bolu", "genitive", "Bolu'nun"),
            ("Ankara", "dative", "Ankara'ya"),
            ("Muş", "dative", "Muş'a"),
            ("Ankara", "accusative", "Ankara'yı"),
            ("Ürgüp", "accusative", "Ürgüp'ü"),
        ],
    )
    def test_apostrophe_form(self, name: str, case: str, expected: str) -> None:
        assert with_case(name, case) == expected

    def test_whitespace_trimmed(self) -> None:
        assert with_case("  Kars ", "locative") == "Kars'ta"

    def test_invalid_case(self) -> None:
        with pytest.raises(ValueError):
            case_suffix("Kars", "ablative")

    def test_empty_name(self) -> None:
        with pytest.raises(ValueError):
            case_suffix("", "locative")

    def test_all_provinces_all_cases(self) -> None:
        for p in PROVINCES:
            for case in ("locative", "genitive", "dative", "accusative"):
                out = with_case(p, case)
                assert out.startswith(p + "'")
                assert out.endswith(case_suffix(p, case))
                assert "'" in out

    def test_no_known_errors(self) -> None:
        """Yaygın hatalı biçimlerin üretilmediğini doğrula."""
        bad = {"Kars'da", "Ürgüp'da", "Muş'da", "Uşak'da", "Sinop'da"}
        produced = {with_case(n, "locative") for n in ("Kars", "Ürgüp", "Muş", "Uşak", "Sinop")}
        assert produced.isdisjoint(bad)
