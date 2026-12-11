"""Ayrıştırıcı testleri: TBB HTML ve mevzuat PDF metni.

Ağa çıkmaz; sentetik fixture'lar ve (varsa) indirilmiş gerçek dosyalar
kullanılır.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.pipeline.parsers.mevzuat_pdf import (
    madde_in_range,
    parse_article_body,
    parse_pdf_text,
    split_articles,
    strip_page_noise,
    truncate_page_footnotes,
)
from src.pipeline.parsers.tbb import clean_municipality_name, parse_tbb_page

# ── TBB fixture ─────────────────────────────────────────────────────────────

TBB_HTML = """
<html><body>
<h1>Büyükşehir ve İl Belediyeleri</h1>
<h4>Ankara</h4>
<a href="https://www.ankara.bel.tr">Ankara Büyükşehir Belediyesi</a>
<a href="https://www.cankaya.bel.tr">Çankaya Belediyesi</a>
<a href="https://www.kecoren.bel.tr">Keçiören Belediyesi</a>
<h4>Kırklareli</h4>
<a href="https://www.kirklareli.bel.tr">Kırklareli Belediyesi</a>
<a href="https://www.luleburgaz.bel.tr">Lüleburgaz Belediyesi</a>
<h4>Footer</h4>
<a href="#x">İletişim</a>
</body></html>
"""

PROVINCES = {"Ankara", "Kırklareli"}


class TestTbbParser:
    def test_parse_structure(self) -> None:
        result = parse_tbb_page(TBB_HTML, known_provinces=PROVINCES)
        assert list(result.provinces) == ["Ankara", "Kırklareli"]
        assert len(result.provinces["Ankara"]) == 3
        assert len(result.provinces["Kırklareli"]) == 2
        assert result.total_links == 5

    def test_buyuksehir_entry_kept(self) -> None:
        result = parse_tbb_page(TBB_HTML, known_provinces=PROVINCES)
        names = [n for n, _ in result.provinces["Ankara"]]
        assert "Ankara Büyükşehir Belediyesi" in names

    def test_unknown_heading_excluded(self) -> None:
        result = parse_tbb_page(TBB_HTML, known_provinces=PROVINCES)
        assert "Footer" not in result.provinces

    def test_links_have_website(self) -> None:
        result = parse_tbb_page(TBB_HTML, known_provinces=PROVINCES)
        assert all(url.startswith("https://") for items in result.provinces.values() for _, url in items)

    def test_no_province_filter(self) -> None:
        result = parse_tbb_page(TBB_HTML)
        # Filtresiz de belediye bağlantısı içeren başlıklar gelir;
        # bağlantısız (Footer gibi) başlıklar boş kaldığı için atılır.
        assert "Ankara" in result.provinces
        assert "Footer" not in result.provinces
        assert result.total_links == 5

    def test_duplicate_detection(self) -> None:
        html = """
        <h1>Büyükşehir ve İl Belediyeleri</h1><h4>Ankara</h4>
        <a href="a">A Belediyesi</a><a href="b">A Belediyesi</a>
        """
        result = parse_tbb_page(html, known_provinces={"Ankara"})
        assert result.duplicate_names["Ankara"] == ["A Belediyesi"]

    def test_clean_name(self) -> None:
        assert clean_municipality_name("  Çankaya   Belediyesi ") == "Çankaya Belediyesi"


# ── Mevzuat fixture ─────────────────────────────────────────────────────────

PAGE_1 = """MADDE 1 – (1) Amaç ve kapsam bu maddede düzenlenmiştir.
(2) Bu Kanunun amacı; mahalli idarelerin kuruluş ve görevleri ile
çalışma esaslarını düzenlemektir.
a) Birinci bent,
b) İkinci bent,
c) Üçüncü bent.
MADDE 2 – (1) İkinci madde metni.
MADDE 3 – Vali, ilde Cumhurbaşkanının temsilcisidir. Bu sıfatla:
A) Valiler ilin genel idaresinden sorumludur.
B) Bakanlıklar valiliklere doğrudan yazar.
Nüfus ve Vatandaşlık İşleri Genel Müdürlüğü
"""


class TestArticleSplitting:
    def test_split_count(self) -> None:
        arts = split_articles([PAGE_1])
        assert [a[0] for a in arts] == ["1", "2", "3"]

    def test_split_page_numbers(self) -> None:
        arts = split_articles([PAGE_1[:100], PAGE_1[100:]])
        assert all(page >= 1 for _, page, _ in arts)

    def test_madde_with_slash(self) -> None:
        arts = split_articles(["MADDE 258/A- (Ek: Test)\n(1) Metin."])
        assert arts[0][0] == "258/A"


class TestArticleBody:
    def test_fikra_and_bent(self) -> None:
        lead, fikralar, bentler = parse_article_body(
            "(1) Giriş.\n(2) Görevler:\na) Bir,\nb) İki,\nc) Üç."
        )
        assert len(fikralar) == 2
        assert fikralar[1].text.startswith("Görevler")
        assert [b.harf for b in fikralar[1].bentler] == ["a", "b", "c"]
        assert bentler == []

    def test_uppercase_bents_without_fikra(self) -> None:
        lead, fikralar, bentler = parse_article_body(
            "Vali, ilde temsilcidir. Bu sıfatla:\nA) Birinci görev.\nB) İkinci görev."
        )
        assert fikralar == []
        assert [b.harf for b in bentler] == ["A", "B"]
        assert "temsilcidir" in lead

    def test_lowercase_bents_without_fikra(self) -> None:
        lead, fikralar, bentler = parse_article_body(
            "Belediye başkanının görevleri şunlardır:\na) Birinci,\nb) İkinci."
        )
        assert [b.harf for b in bentler] == ["a", "b"]

    def test_turkish_bent_letters(self) -> None:
        _, _, bentler = parse_article_body("Görevler:\na) A,\nç) Ç,\nğ) Ğ,\nı) I,\ni) İ.")
        assert [b.harf for b in bentler] == ["a", "ç", "ğ", "ı", "i"]

    def test_multiline_bent_joined(self) -> None:
        _, _, bentler = parse_article_body("Görevler:\na) Birinci satır\nikinci satır,\nb) İki.")
        assert "ikinci satır" in bentler[0].text


class TestFootnotes:
    def test_truncate_page_footnotes(self) -> None:
        page = (
            "MADDE 1 – (1) Görevler:\na) Bir,\nb) İki.\n"
            "129 10/1/2019 tarihli ve 30651 sayılı Resmî Gazete'de yayımlanan karar.\n"
            "inci maddesiyle değiştirilmiştir."
        )
        truncated, removed = truncate_page_footnotes(page)
        assert "inci maddesiyle" not in truncated
        assert "a) Bir" in truncated
        assert removed == 2

    def test_first_line_not_truncated(self) -> None:
        page = "129 10/1/2019 tarihli dipnot\nGövde"
        truncated, removed = truncate_page_footnotes(page)
        assert removed == 0

    def test_strip_page_noise_page_numbers(self) -> None:
        cleaned, removed = strip_page_noise("Metin\n42\nDevam")
        assert "42" not in cleaned
        assert removed == 1


class TestParsePdfText:
    def test_parse_full(self) -> None:
        result = parse_pdf_text([PAGE_1])
        by = result.by_number()
        assert set(by) == {"1", "2", "3"}
        assert by["1"].fikralar and by["1"].fikralar[0].no == 1
        assert len(by["1"].fikralar[1].bentler) == 3
        # Madde 3 fıkra numarasız, A)/B) bentli.
        assert by["3"].bentler and [b.harf for b in by["3"].bentler] == ["A", "B"]
        # Sonraki madde başlığı gövdeye dahil edilmemeli.
        assert "Nüfus ve Vatandaşlık" not in by["3"].text

    def test_article_to_dict_counts(self) -> None:
        result = parse_pdf_text([PAGE_1])
        payload = result.to_dict()
        assert payload["article_count"] == 3
        a1 = next(a for a in payload["articles"] if a["madde_no"] == "1")
        assert a1["bent_count"] == 3

    def test_empty(self) -> None:
        result = parse_pdf_text([])
        assert result.articles == []
        assert result.warnings


class TestMaddeInRange:
    @pytest.mark.parametrize(
        ("no", "spec", "expected"),
        [
            ("257", "257", True),
            ("257", "256-257", True),
            ("256", "256-257", True),
            ("258", "256-257", False),
            ("100", "99-100", True),
            ("99", "99-100", True),
            ("101", "99-100", False),
            ("258/A", "256-257", False),
            ("258/A", "258", True),
        ],
    )
    def test_ranges(self, no: str, spec: str, expected: bool) -> None:
        assert madde_in_range(no, spec) is expected


# ── Gerçek veri (varsa) ─────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    not (ROOT / "data" / "raw" / "mulki_idare" / "tbb-belediyeler.html").exists(),
    reason="Gerçek TBB dosyası indirilmemiş",
)
class TestRealTbb:
    def test_real_counts(self) -> None:
        html = (ROOT / "data" / "raw" / "mulki_idare" / "tbb-belediyeler.html").read_text(
            encoding="utf-8", errors="replace"
        )
        result = parse_tbb_page(html)
        assert result.total_links == 1003
        assert len(result.provinces) >= 81
