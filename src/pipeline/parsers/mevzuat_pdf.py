"""mevzuat.gov.tr PDF'lerinden madde / fıkra / bent ayrıştırıcısı.

Türk mevzuat yapısı
-------------------
::

    MADDE 9 – (1) Birinci fıkra metni…
    (2) İkinci fıkra metni…
    a) Birinci bent,
    b) İkinci bent,
    c) Üçüncü bent.

* **Madde** başlığı ``MADDE <no> –`` ile başlar (HTML'de ``Madde``, PDF'te ``MADDE``).
* **Fıkra** numaraları parantez içindedir: ``(1)``, ``(2)`` …
* **Bent** harfleri ``a)``, ``b)``, ``c)``, ``ç)``, ``d)`` … biçimindedir ve
  çoğunlukla satır başında gelir.

Bu modül PDF metnini **sayfa numarasını koruyarak** ayrıştırır; böylece
kaynak izlenebilirliği (madde → sayfa) korunur.

Bilinen gürültü kaynakları ve ele alınışı
-----------------------------------------
* Sayfa altı dipnotları (``129 10/1/2019 tarihli …``) ve salt sayfa
  numaraları ayıklanır; ayıklanan satır sayısı raporlanır.
* Fıkra/bent referanslarındaki üst simge numaraları (``şunlardır:129130``)
  metinde kalabilir; ``text_raw`` alanında korunur, ``text`` alanında
  yalnızca boşluk sadeleştirmesi yapılır.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "Article",
    "Fikra",
    "Bent",
    "MevzuatParseResult",
    "parse_pdf_text",
    "parse_mevzuat_pdf",
    "split_articles",
    "parse_article_body",
    "strip_page_noise",
    "madde_in_range",
]

ARTICLE_RE = re.compile(r"(?m)^[ \t]*(MADDE|Madde)\s+(\d+(?:/[A-Z])?)\s*[-–—]")
FIKRA_RE = re.compile(r"(?<!\d)\((\d{1,2})\)\s*")
BENT_RE = re.compile(r"(?m)^[ \t]*([a-zA-ZçğıöşüÇĞİÖŞÜ])\)[ \t]+")
FOOTNOTE_RE = re.compile(r"(?m)^[ \t]*\d{1,3}[ \t]+\d{1,2}/\d{1,2}/\d{4}\b.*$")
PAGE_NO_RE = re.compile(r"(?m)^[ \t]*\d{1,4}[ \t]*$")

BENT_LETTERS = "abcdefghijklmnopqrstuvwxyzçğıöşü"


@dataclass(slots=True)
class Bent:
    harf: str
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"harf": self.harf, "text": self.text}


@dataclass(slots=True)
class Fikra:
    no: int
    text: str
    bentler: list[Bent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "no": self.no,
            "text": self.text,
            "bentler": [b.to_dict() for b in self.bentler],
        }


@dataclass(slots=True)
class Article:
    madde_no: str
    page: int
    text: str
    text_raw: str
    fikralar: list[Fikra] = field(default_factory=list)
    bentler: list[Bent] = field(default_factory=list)  # fıkra numarası olmayan maddelerde
    lead: str = ""  # ilk fıkradan/bentten önceki başlık/açıklama

    def to_dict(self) -> dict[str, Any]:
        return {
            "madde_no": self.madde_no,
            "page": self.page,
            "lead": self.lead,
            "text": self.text,
            "text_raw": self.text_raw,
            "fikralar": [f.to_dict() for f in self.fikralar],
            "bentler": [b.to_dict() for b in self.bentler],
            "fikra_count": len(self.fikralar),
            "bent_count": len(self.bentler) + sum(len(f.bentler) for f in self.fikralar),
        }


@dataclass(slots=True)
class MevzuatParseResult:
    articles: list[Article] = field(default_factory=list)
    pages: int = 0
    footnote_lines_removed: int = 0
    warnings: list[str] = field(default_factory=list)

    def by_number(self) -> dict[str, Article]:
        return {a.madde_no: a for a in self.articles}

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages": self.pages,
            "article_count": len(self.articles),
            "footnote_lines_removed": self.footnote_lines_removed,
            "warnings": self.warnings,
            "articles": [a.to_dict() for a in self.articles],
        }


# ── Metin temizliği ─────────────────────────────────────────────────────────


def strip_page_noise(text: str) -> tuple[str, int]:
    """Sayfa altı dipnotları ve salt sayfa numaralarını ayıklar.

    Döndürür: (temizlenmiş metin, ayıklanan satır sayısı)
    """
    removed = 0
    lines: list[str] = []
    for line in text.split("\n"):
        if FOOTNOTE_RE.match(line) or PAGE_NO_RE.match(line):
            removed += 1
            continue
        lines.append(line)
    return "\n".join(lines), removed


def truncate_page_footnotes(page_text: str) -> tuple[str, int]:
    """Sayfa altındaki dipnot bloğunu keser.

    Dipnotlar sayfanın en altında yer alır; ilk dipnot satırından sonraki
    tüm satırlar (dipnot devamları dahil) atılır. Sayfa gövdesinin tamamı
    korunur.
    """
    lines = page_text.split("\n")
    for i, line in enumerate(lines):
        if i > 0 and FOOTNOTE_RE.match(line):
            removed = len(lines) - i
            return "\n".join(lines[:i]), removed
    return page_text, 0


_HEADING_ENDINGS = (".", ",", ";", ":", ")", "”", '"')


def drop_trailing_heading(body: str) -> str:
    """Madde gövdesinin sonundaki bir sonraki madde başlığını ayıklar.

    Türk mevzuat PDF'lerinde bir sonraki maddenin başlığı, ``MADDE N``
    satırından hemen önce gelir; ayrıştırıcı bunu gövdeye dahil etmemeli.
    """
    lines = body.rstrip().split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return body.strip()
    last = lines[-1].strip()
    looks_heading = (
        len(last) <= 120
        and not last.endswith(_HEADING_ENDINGS)
        and not re.match(r"^[a-zA-ZçğıöşüÇĞİÖŞÜ]\)", last)
        and not last.startswith("(")
    )
    if looks_heading and len(lines) > 1:
        lines.pop()
    return "\n".join(lines).strip()


def _normalize_ws(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ── Madde ayrıştırma ────────────────────────────────────────────────────────


def split_articles(pages: list[str]) -> list[tuple[str, int, str]]:
    """Sayfa metinlerini (madde_no, sayfa, gövde) üçlülerine böler."""
    # Her satıra sayfa bilgisini ekleyerek tek düzlemde tara.
    tagged: list[tuple[int, str]] = []
    for i, page_text in enumerate(pages, start=1):
        for line in page_text.split("\n"):
            tagged.append((i, line))

    articles: list[tuple[str, int, str]] = []
    current_no: str | None = None
    current_page: int = 0
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_no, current_lines
        if current_no is not None:
            body = "\n".join(current_lines)
            articles.append((current_no, current_page, body))
        current_no = None
        current_lines = []

    for page, line in tagged:
        m = ARTICLE_RE.match(line)
        if m:
            flush()
            current_no = m.group(2)
            current_page = page
            # Başlık satırından sonra gelen kısım gövdeye dahil.
            rest = line[m.end():].strip()
            current_lines = [rest] if rest else []
        elif current_no is not None:
            current_lines.append(line)

    flush()
    return articles


def _split_bents(chunk: str) -> tuple[str, list[Bent]]:
    """Bir metni bent listesine ayırır; bent yoksa (metin, []) döndürür."""
    matches = list(BENT_RE.finditer(chunk))
    if not matches:
        return chunk.strip(), []
    intro = chunk[: matches[0].start()].strip()
    bentler: list[Bent] = []
    for i, bm in enumerate(matches):
        start = bm.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(chunk)
        btext = _normalize_ws(chunk[start:end])
        bentler.append(Bent(harf=bm.group(1), text=btext))
    return intro, bentler


def parse_article_body(body: str) -> tuple[str, list[Fikra], list[Bent]]:
    """Madde gövdesini fıkra ve bentlere ayırır.

    Döndürür: ``(lead, fikralar, madde_düzeyi_bentler)``.

    * Fıkra numarası (``(1)``) varsa bentler ilgili fıkraya bağlanır.
    * Fıkra numarası yoksa (eski kanunlar: 5442, 5393, 5216, 5302) bentler
      madde düzeyinde toplanır. Bu, ``A)``/``a)`` biçimlerini kapsar.
    """
    cleaned, _ = strip_page_noise(body)
    cleaned = _normalize_ws(cleaned)

    matches = list(FIKRA_RE.finditer(cleaned))
    if not matches:
        intro, bentler = _split_bents(cleaned)
        return intro, [], bentler

    lead = cleaned[: matches[0].start()].strip()
    fikralar: list[Fikra] = []

    for idx, m in enumerate(matches):
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        chunk = cleaned[start:end].strip()
        no = int(m.group(1))

        intro, bentler = _split_bents(chunk)
        fikralar.append(Fikra(no=no, text=_normalize_ws(intro), bentler=bentler))

    return lead, fikralar, []


def parse_pdf_text(pages: list[str]) -> MevzuatParseResult:
    """Sayfa metin listesinden tüm maddeleri ayrıştırır."""
    result = MevzuatParseResult(pages=len(pages))
    cleaned_pages: list[str] = []
    for page_text in pages:
        truncated, removed = truncate_page_footnotes(page_text)
        result.footnote_lines_removed += removed
        cleaned_pages.append(truncated)

    for no, page, body in split_articles(cleaned_pages):
        if not body.strip():
            result.warnings.append(f"MADDE {no} boş gövde (sayfa {page})")
            continue
        body = drop_trailing_heading(body)
        cleaned_body, removed = strip_page_noise(body)
        result.footnote_lines_removed += removed
        lead, fikralar, bentler = parse_article_body(cleaned_body)
        result.articles.append(
            Article(
                madde_no=no,
                page=page,
                text=_normalize_ws(cleaned_body),
                text_raw=body,
                fikralar=fikralar,
                bentler=bentler,
                lead=lead,
            )
        )
    if not result.articles:
        result.warnings.append("Hiç madde bulunamadı")
    return result


def parse_mevzuat_pdf(pdf_bytes: bytes) -> MevzuatParseResult:
    """PDF baytlarını pdfplumber ile okuyup maddelere ayırır."""
    try:
        import pdfplumber
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pdfplumber kurulu değil") from exc

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pages = [(p.extract_text() or "") for p in pdf.pages]
    return parse_pdf_text(pages)


def madde_in_range(madde_no: str, spec: str) -> bool:
    """``"256-257"`` veya ``"257"`` gibi aralık belirtimini sınar.

    ``"258/A"`` gibi alt maddeler, ana numaraya (258) göre değerlendirilir.
    """
    base = int(re.split(r"[/\-]", madde_no)[0])
    spec = spec.strip()
    if "-" in spec:
        lo, hi = (int(x) for x in spec.split("-", 1))
        return lo <= base <= hi
    return base == int(spec)
