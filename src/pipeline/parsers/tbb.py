"""TBB belediye listesi ayrıştırıcısı.

Kaynak: `https://www.tbb.gov.tr/tr/buyuksehir-ve-il-belediyeleri`

Yapı
----
Sayfa, il adlarını başlık (h1..h5) olarak, her ilin altında da
``<a>… Belediyesi</a>`` bağlantılarını listeler. Örnek::

    <h4>Adana</h4>
    <a href="https://www.adana.bel.tr">Adana Büyükşehir Belediyesi</a>
    <a href="https://www.aladag.bel.tr/">Aladağ Belediyesi</a>
    …

Bu ayrıştırıcı yalnızca **yapıyı** çıkarır; statü türetmesi
``mulki_rules`` modülündedir.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from bs4 import BeautifulSoup

__all__ = ["TbbParseResult", "parse_tbb_page", "clean_municipality_name"]

_MUNICIPALITY_SUFFIX = re.compile(r"\s+(Büyükşehir\s+)?Belediyesi\s*$", re.IGNORECASE)
_NOISE_HEADINGS = {
    "Social media",
    "Social menu",
    "Contact information",
    "Hizmet Binası",
    "Stratejik Araştırma Merkezi",
    "Konuk Evi",
    "Brüksel Ofisi",
    "Footer",
    "Belediyeler",
    "Ana gezinti menüsü",
}


@dataclass(slots=True)
class TbbParseResult:
    provinces: "OrderedDict[str, list[tuple[str, str]]]" = field(default_factory=OrderedDict)
    total_links: int = 0
    duplicate_names: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provinces": {k: [{"name": n, "website": w} for n, w in v] for k, v in self.provinces.items()},
            "province_count": len(self.provinces),
            "total_links": self.total_links,
            "duplicate_names": self.duplicate_names,
            "warnings": self.warnings,
        }


def clean_municipality_name(text: str) -> str:
    """Bağlantı metnini sadeleştirir; 'Belediyesi' ekini korur (ayrım için)."""
    return re.sub(r"\s+", " ", text).strip()


def parse_tbb_page(html: str, *, known_provinces: set[str] | None = None) -> TbbParseResult:
    """TBB sayfasını il → belediye listesi olarak ayrıştırır.

    ``known_provinces`` verilirse yalnızca bu adlar il başlığı kabul edilir;
    böylece menü/footer başlıkları elenir.
    """
    soup = BeautifulSoup(html, "lxml")
    result = TbbParseResult()

    # İçerik başlığını bul.
    start = None
    for h in soup.find_all(["h1", "h2"]):
        if "Büyükşehir ve İl Belediyeleri" in h.get_text(" ", strip=True):
            start = h
            break
    if start is None:
        # Başlık yoksa tüm belgeyi tara.
        start = soup

    current: str | None = None
    recent_heading: str | None = None

    for el in start.find_all_next(["h1", "h2", "h3", "h4", "h5", "a"]):
        if el.name.startswith("h"):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if not txt or txt in _NOISE_HEADINGS:
                continue
            # Bir önceki eleman "Belediyeler" ise bu bir il başlığıdır.
            if txt.endswith("Belediyesi"):
                continue
            if known_provinces is not None and txt not in known_provinces:
                recent_heading = txt
                continue
            current = txt
            result.provinces.setdefault(current, [])
            recent_heading = txt
        elif el.name == "a" and el.get("href"):
            text = clean_municipality_name(el.get_text(" ", strip=True))
            if not text.endswith("Belediyesi"):
                continue
            if current is None:
                continue
            href = el["href"].strip()
            result.provinces[current].append((text, href))
            result.total_links += 1

    # Boş il başlıklarını at.
    result.provinces = OrderedDict((k, v) for k, v in result.provinces.items() if v)

    # Yineleme kontrolü.
    for province, items in result.provinces.items():
        seen: dict[str, int] = {}
        for name, _w in items:
            seen[name] = seen.get(name, 0) + 1
        dups = [n for n, c in seen.items() if c > 1]
        if dups:
            result.duplicate_names[province] = dups

    if recent_heading and not result.provinces:
        result.warnings.append("Hiç il/ilçe kaydı bulunamadı")

    return result
