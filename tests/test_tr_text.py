"""src/utils/tr_text.py — Türkçe metin normalizasyonu testleri.

Kritik kapsam: Türkçe büyük/küçük harf (İ/i, I/ı) ve tüm aksanlı
harflerin ASCII indirgemesi. Tüm 81 il adı üzerinden slug determinizmi
de sınanır.
"""

from __future__ import annotations

import pytest

from src.utils.tr_text import (
    ASCII_FOLD_MAP,
    ascii_slug,
    collapse_whitespace,
    fold_ascii,
    is_ascii,
    normalize,
    slugify,
    tr_lower,
    tr_upper,
)


class TestTurkishCase:
    """Türkçe'nin noktalı/noktasız i davranışı."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("İSTANBUL", "istanbul"),
            ("IĞDIR", "ığdır"),
            ("İZMİR", "izmir"),
            ("ISPARTA", "ısparta"),
            ("ÇANKIRI", "çankırı"),
            ("DİYARBAKIR", "diyarbakır"),
        ],
    )
    def test_tr_lower(self, text: str, expected: str) -> None:
        assert tr_lower(text) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("istanbul", "İSTANBUL"),
            ("ığdır", "IĞDIR"),
            ("izmir", "İZMİR"),
            ("çankırı", "ÇANKIRI"),
            ("diyarbakır", "DİYARBAKIR"),
        ],
    )
    def test_tr_upper(self, text: str, expected: str) -> None:
        assert tr_upper(text) == expected

    def test_lower_upper_roundtrip_is_stable(self) -> None:
        """tr_upper(tr_lower(x)) tüm büyük harfli Türkçe metinde sabitlenmeli."""
        for text in ("İSTANBUL", "IĞDIR", "ÇANKIRI", "ŞANLIURFA", "HATAY"):
            assert tr_upper(tr_lower(tr_upper(text))) == tr_upper(text)

    def test_ascii_i_is_not_turkish(self) -> None:
        """ASCII 'I'.lower() 'i' verir; tr_lower ise 'ı' vermelidir."""
        assert "I".lower() == "i"
        assert tr_lower("I") == "ı"


class TestFoldAscii:
    """Aksan indirgeme tablosu."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Çankaya", "Cankaya"),
            ("Şişli", "Sisli"),
            ("Ğ", "G"),
            ("Üsküdar", "Uskudar"),
            ("Ödemiş", "Odemis"),
            ("Iğdır", "Igdir"),
            ("Hakkâri", "Hakkari"),
            ("Kâhta", "Kahta"),
        ],
    )
    def test_fold_ascii(self, text: str, expected: str) -> None:
        assert fold_ascii(text) == expected

    def test_every_turkish_letter_has_mapping(self) -> None:
        turkish = "çÇğĞıİiöÖşŞüÜâÂîÎûÛ"
        for ch in turkish:
            assert ch in ASCII_FOLD_MAP, f"Eksik eşleme: {ch!r}"
            assert ASCII_FOLD_MAP[ch].isascii()

    def test_fold_result_is_ascii(self) -> None:
        text = "ÇĞİÖŞÜçğıöşü"
        assert is_ascii(fold_ascii(text))


class TestNormalize:
    def test_collapses_whitespace(self) -> None:
        assert normalize("  Ankara\t\n Büyükşehir  ") == "Ankara Büyükşehir"

    def test_preserves_case_and_accents(self) -> None:
        assert normalize("ÇANKAYA / Çankaya") == "ÇANKAYA / Çankaya"

    def test_nfc_composition(self) -> None:
        # "c" + combining cedilla → tek kod noktalı "ç"
        decomposed = "c\u0327"
        assert normalize(decomposed) == "ç"

    def test_type_error_on_non_str(self) -> None:
        with pytest.raises(TypeError):
            normalize(123)  # type: ignore[arg-type]

    def test_collapse_whitespace_direct(self) -> None:
        assert collapse_whitespace("a   b\n\tc") == "a b c"


class TestSlugify:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Çankaya", "cankaya"),
            ("Kahramanmaraş", "kahramanmaras"),
            ("Hakkâri / Yüksekova", "hakkari-yuksekova"),
            ("İstanbul", "istanbul"),
            ("Iğdır", "igdir"),
            ("Şanlıurfa", "sanliurfa"),
            ("Diyarbakır", "diyarbakir"),
            ("Afyonkarahisar", "afyonkarahisar"),
            ("Kuzey  Kıbrıs", "kuzey-kibris"),
            ("  ...  ", ""),
        ],
    )
    def test_slugify(self, text: str, expected: str) -> None:
        assert slugify(text) == expected

    def test_slug_is_always_ascii_lowercase(self) -> None:
        for text in ("ÇĞİÖŞÜ", "İlçe MERKEZİ", "Ağrı Dağı"):
            slug = slugify(text)
            assert is_ascii(slug)
            assert slug == slug.lower()

    def test_deterministic(self) -> None:
        text = "Çok  Ağır   Bir Metin"
        assert slugify(text) == slugify(text)

    def test_idempotent(self) -> None:
        """Slug'ın slug'ı kendisidir — ID üretiminde kritik."""
        for text in ("Çankaya", "Kahramanmaraş", "Hakkâri / Yüksekova"):
            once = slugify(text)
            assert slugify(once) == once

    def test_max_length_word_boundary(self) -> None:
        slug = slugify("bu cok uzun bir ilce adi ornegi", max_length=10)
        assert len(slug) <= 10
        assert not slug.endswith("-")
        assert slug == "bu-cok"

    def test_max_length_single_word_truncates(self) -> None:
        slug = slugify("abcdefghijklmnop", max_length=5)
        assert slug == "abcde"

    def test_max_length_validation(self) -> None:
        with pytest.raises(ValueError):
            slugify("x", max_length=0)

    def test_type_error_on_non_str(self) -> None:
        with pytest.raises(TypeError):
            slugify(None)  # type: ignore[arg-type]

    def test_alias_ascii_slug(self) -> None:
        assert ascii_slug("Şişli") == slugify("Şişli")


class TestAllProvinces:
    """81 il adının tamamı deterministik ve ASCII slug üretmeli."""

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

    def test_province_count(self) -> None:
        assert len(self.PROVINCES) == 81

    def test_all_provinces_slugify_uniquely(self) -> None:
        slugs = [slugify(p) for p in self.PROVINCES]
        assert len(set(slugs)) == 81, "Çakışan il slug'ı var"
        assert all(s and is_ascii(s) for s in slugs)

    def test_no_province_loses_letters(self) -> None:
        """Hiçbir il slug'ı, adının ASCII uzunluğundan kısa olmamalı."""
        for province in self.PROVINCES:
            assert len(slugify(province)) == len(fold_ascii(province))
