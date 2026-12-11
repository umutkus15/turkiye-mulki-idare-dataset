"""Deterministik düğüm kimliği (ID) üretimi.

Boru hattının her aşaması aynı varlık için aynı ID'yi üretmek zorundadır;
aksi halde grafik birleştirme (03_graphify) ve QA eşleştirme
(04_graph_to_qa) kırılır. Bu modül, ID'leri **tek bir şablon kaydından**
(``ID_TEMPLATES``) üretir ve doğrular.

Şablonlar (config/sources.yaml ``id_templates`` ile hizalı)
-----------------------------------------------------------
======================================== ============================================
Şablon                                    Örnek
======================================== ============================================
``tr:il:{il_kodu}``                       ``tr:il:06``
``tr:ilce:{il_kodu}:{ilce_slug}``         ``tr:ilce:06:cankaya``
``tr:belediye:bsb:{il_kodu}``             ``tr:belediye:bsb:06``
``tr:belediye:ilce:{il}:{ilce_slug}``     ``tr:belediye:ilce:06:cankaya``
``tr:ilozelidare:{il_kodu}``              ``tr:ilozelidare:06``
``tr:kaymakamlik:{il}:{ilce_slug}``       ``tr:kaymakamlik:06:cankaya``
``tr:valilik:{il_kodu}``                  ``tr:valilik:06``
``tr:mevzuat:{mevzuat_no}``               ``tr:mevzuat:5442``
``tr:mevzuat:{no}:madde:{madde_no}``      ``tr:mevzuat:5442:madde:9``
``tr:kurum:{slug}``                       ``tr:kurum:iller-idaresi-gm``
======================================== ============================================

İlkeler
-------
* İl kodları 2 haneye sıfırla doldurulur (``6`` → ``"06"``).
* İlçe/mahalle adları ``tr_text.slugify`` ile ASCII'ye indirgenir.
* Serbest metin asla doğrudan ID'ye girmez; önce slug üretilir.
* Tüm serbest metin parçaları ``_slug_part`` ile doğrulanır; boş veya
  yalnızca tire içeren değerler ``ValueError`` fırlatır.
* ``stable_hash`` içerik tabanlı kimlik (idempotent kaynaklar) içindir.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

from src.utils.tr_text import slugify

__all__ = [
    "ID_TEMPLATES",
    "ID_PATTERNS",
    "BELEDIYE_TURLERI",
    "normalize_il_kodu",
    "stable_hash",
    "content_hash",
    "make_id",
    "il_id",
    "ilce_id",
    "belediye_id",
    "il_ozel_idaresi_id",
    "kaymakamlik_id",
    "valilik_id",
    "mevzuat_id",
    "madde_id",
    "kurum_id",
    "is_valid_id",
    "parse_id",
]

# Belediye türleri: büyükşehir, büyükşehir ilçe, ilçe, belde.
BELEDIYE_TURLERI: Final[frozenset[str]] = frozenset(
    {"bsb", "buyuksehir_ilce", "ilce", "belde"}
)

ID_TEMPLATES: Final[dict[str, str]] = {
    "il": "tr:il:{il_kodu}",
    "ilce": "tr:ilce:{il_kodu}:{ilce_slug}",
    "belediye": "tr:belediye:{tur}:{il_kodu}",
    "belediye_ilce": "tr:belediye:{tur}:{il_kodu}:{ilce_slug}",
    "il_ozel_idaresi": "tr:ilozelidare:{il_kodu}",
    "kaymakamlik": "tr:kaymakamlik:{il_kodu}:{ilce_slug}",
    "valilik": "tr:valilik:{il_kodu}",
    "mevzuat": "tr:mevzuat:{mevzuat_no}",
    "mevzuat_madde": "tr:mevzuat:{mevzuat_no}:madde:{madde_no}",
    "kurum": "tr:kurum:{slug}",
}

# Doğrulama için derlenmiş düzenli ifadeler (şablonlarla birebir).
ID_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    "il": re.compile(r"^tr:il:\d{2}$"),
    "ilce": re.compile(r"^tr:ilce:\d{2}:[a-z0-9]+(?:-[a-z0-9]+)*$"),
    "belediye": re.compile(r"^tr:belediye:(?:bsb|buyuksehir_ilce|ilce|belde):\d{2}$"),
    "belediye_ilce": re.compile(
        r"^tr:belediye:(?:bsb|buyuksehir_ilce|ilce|belde):\d{2}:[a-z0-9]+(?:-[a-z0-9]+)*$"
    ),
    "il_ozel_idaresi": re.compile(r"^tr:ilozelidare:\d{2}$"),
    "kaymakamlik": re.compile(r"^tr:kaymakamlik:\d{2}:[a-z0-9]+(?:-[a-z0-9]+)*$"),
    "valilik": re.compile(r"^tr:valilik:\d{2}$"),
    "mevzuat": re.compile(r"^tr:mevzuat:\d{1,4}$"),
    "mevzuat_madde": re.compile(r"^tr:mevzuat:\d{1,4}:madde:[0-9]+(?:-[0-9]+)?$"),
    "kurum": re.compile(r"^tr:kurum:[a-z0-9]+(?:-[a-z0-9]+)*$"),
}

_IL_KODU_RE = re.compile(r"^\d{1,2}$")
_MADDE_RE = re.compile(r"^\d+(?:-\d+)?$")


# ── Yardımcılar ──────────────────────────────────────────────────────────────


def normalize_il_kodu(kod: int | str) -> str:
    """İl kodunu 2 haneli, sıfır dolgulu metne çevirir ve aralığını doğrular.

    >>> normalize_il_kodu(6)
    '06'
    >>> normalize_il_kodu("34")
    '34'
    """
    raw = str(kod).strip()
    if not _IL_KODU_RE.match(raw):
        raise ValueError(f"Geçersiz il kodu: {kod!r} (1-2 haneli sayı bekleniyor)")
    value = int(raw)
    if not 1 <= value <= 81:
        raise ValueError(f"İl kodu 1-81 aralığında olmalı: {kod!r}")
    return f"{value:02d}"


def _slug_part(value: str, *, field: str, max_length: int = 80) -> str:
    """Serbest metni slug'a çevirir; boş sonuçta açıklayıcı hata verir."""
    slug = slugify(value, max_length=max_length)
    if not slug:
        raise ValueError(f"{field} için slug üretilemedi: {value!r}")
    return slug


def _madde_part(value: int | str) -> str:
    raw = str(value).strip()
    if not _MADDE_RE.match(raw):
        raise ValueError(f"Geçersiz madde numarası: {value!r}")
    return raw


def _render(template_key: str, **parts: Any) -> str:
    """Şablonu doldurur ve sonucu ilgili düzenli ifade ile doğrular."""
    try:
        template = ID_TEMPLATES[template_key]
    except KeyError as exc:  # pragma: no cover - programlama hatası
        raise KeyError(
            f"Bilinmeyen ID şablonu: {template_key!r}; "
            f"geçerli olanlar: {sorted(ID_TEMPLATES)}"
        ) from exc

    rendered = template.format(**parts)
    pattern = ID_PATTERNS[template_key]
    if not pattern.match(rendered):
        raise ValueError(
            f"Üretilen ID şablonla uyuşmuyor ({template_key}): {rendered!r}"
        )
    return rendered


# ── İçerik tabanlı kimlikler ────────────────────────────────────────────────


def stable_hash(payload: Any, *, length: int = 16, prefix: str = "") -> str:
    """Herhangi bir JSON-serileştirilebilir nesnenin kararlı SHA-256 özeti.

    Anahtar sırasından bağımsızdır (``sort_keys=True``) ve Türkçe
    karakterleri ``ensure_ascii=False`` ile korur. Aynı içerik her
    platformda aynı özeti üretir.
    """
    if not 1 <= length <= 64:
        raise ValueError("length 1-64 aralığında olmalı")
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}{digest}"


def content_hash(text: str, *, length: int = 16) -> str:
    """Bir metnin (ör. madde gövdesi) kararlı içerik özeti."""
    if not isinstance(text, str):
        raise TypeError("text str olmalı")
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:length]


# ── Varlık ID üreticileri ───────────────────────────────────────────────────


def il_id(il_kodu: int | str) -> str:
    """``tr:il:06``"""
    return _render("il", il_kodu=normalize_il_kodu(il_kodu))


def ilce_id(il_kodu: int | str, ilce_adi: str) -> str:
    """``tr:ilce:06:cankaya``"""
    return _render(
        "ilce",
        il_kodu=normalize_il_kodu(il_kodu),
        ilce_slug=_slug_part(ilce_adi, field="ilce_adi"),
    )


def belediye_id(
    tur: str,
    il_kodu: int | str,
    *,
    ilce_adi: str | None = None,
) -> str:
    """Belediye ID'si.

    * Büyükşehir belediyesi → ``tr:belediye:bsb:06``
    * Büyükşehir ilçe / ilçe / belde → ``tr:belediye:<tur>:06:cankaya``

    ``tur="bsb"`` için ``ilce_adi`` verilmemelidir; diğer türler için
    ``ilce_adi`` zorunludur.
    """
    if tur not in BELEDIYE_TURLERI:
        raise ValueError(
            f"Geçersiz belediye türü: {tur!r}; geçerli olanlar: {sorted(BELEDIYE_TURLERI)}"
        )
    kod = normalize_il_kodu(il_kodu)
    if tur == "bsb":
        if ilce_adi is not None:
            raise ValueError("'bsb' türünde ilce_adi verilmemeli")
        return _render("belediye", tur=tur, il_kodu=kod)
    if not ilce_adi:
        raise ValueError(f"'{tur}' türünde ilce_adi zorunlu")
    return _render(
        "belediye_ilce",
        tur=tur,
        il_kodu=kod,
        ilce_slug=_slug_part(ilce_adi, field="ilce_adi"),
    )


def il_ozel_idaresi_id(il_kodu: int | str) -> str:
    """``tr:ilozelidare:06``"""
    return _render("il_ozel_idaresi", il_kodu=normalize_il_kodu(il_kodu))


def kaymakamlik_id(il_kodu: int | str, ilce_adi: str) -> str:
    """``tr:kaymakamlik:06:cankaya``"""
    return _render(
        "kaymakamlik",
        il_kodu=normalize_il_kodu(il_kodu),
        ilce_slug=_slug_part(ilce_adi, field="ilce_adi"),
    )


def valilik_id(il_kodu: int | str) -> str:
    """``tr:valilik:06``"""
    return _render("valilik", il_kodu=normalize_il_kodu(il_kodu))


def mevzuat_id(mevzuat_no: int | str) -> str:
    """``tr:mevzuat:5442``"""
    raw = str(mevzuat_no).strip()
    if not raw.isdigit():
        raise ValueError(f"Geçersiz mevzuat numarası: {mevzuat_no!r}")
    return _render("mevzuat", mevzuat_no=str(int(raw)))


def madde_id(mevzuat_no: int | str, madde_no: int | str) -> str:
    """``tr:mevzuat:5442:madde:9`` (aralık: ``madde:9-14``)"""
    return _render(
        "mevzuat_madde",
        mevzuat_no=str(int(str(mevzuat_no).strip())),
        madde_no=_madde_part(madde_no),
    )


def kurum_id(kurum_adi: str) -> str:
    """``tr:kurum:iller-idaresi-gm``"""
    return _render(
        "kurum",
        slug=_slug_part(kurum_adi, field="kurum_adi", max_length=60),
    )


# ── Genel amaçlı üretim ve doğrulama ────────────────────────────────────────


def make_id(template_key: str, parts: Mapping[str, Any]) -> str:
    """Şablon anahtarı + parça sözlüğünden ID üretir.

    ``parts`` içindeki ``il_kodu`` ve ``*_slug`` alanları otomatik
    normalize edilir; böylece çağıran taraf biçimlendirme detaylarını
    bilmek zorunda kalmaz.
    """
    key = template_key
    if key == "belediye_ilce":
        key = "belediye_ilce"
    template = ID_TEMPLATES.get(key)
    if template is None:
        raise KeyError(f"Bilinmeyen ID şablonu: {template_key!r}")

    prepared = dict(parts)
    if "il_kodu" in prepared:
        prepared["il_kodu"] = normalize_il_kodu(prepared["il_kodu"])
    for name in list(prepared):
        if name.endswith("_slug") and isinstance(prepared[name], str):
            prepared[name] = _slug_part(prepared[name], field=name)
    if "madde_no" in prepared:
        prepared["madde_no"] = _madde_part(prepared["madde_no"])

    return _render(key, **prepared)


def is_valid_id(value: str, *, kind: str | None = None) -> bool:
    """ID'nin bilinen şablonlardan en az birine (veya ``kind``'a) uyduğunu sınar."""
    if not isinstance(value, str) or not value:
        return False
    patterns: Iterable[re.Pattern[str]]
    if kind is None:
        patterns = ID_PATTERNS.values()
    else:
        try:
            patterns = [ID_PATTERNS[kind]]
        except KeyError:
            raise KeyError(f"Bilinmeyen ID türü: {kind!r}") from None
    return any(p.match(value) for p in patterns)


def parse_id(value: str) -> dict[str, str]:
    """Geçerli bir ID'yi tür ve parçalarına ayırır.

    >>> parse_id("tr:ilce:06:cankaya")
    {'kind': 'ilce', 'il_kodu': '06', 'ilce_slug': 'cankaya'}
    """
    if not isinstance(value, str):
        raise TypeError("value str olmalı")
    for kind, pattern in ID_PATTERNS.items():
        if not pattern.match(value):
            continue
        rest = value[len("tr:") :]
        if kind == "il":
            return {"kind": kind, "il_kodu": rest.split(":")[1]}
        if kind == "ilce":
            _, kod, slug = rest.split(":")
            return {"kind": kind, "il_kodu": kod, "ilce_slug": slug}
        if kind == "belediye":
            _, tur, kod = rest.split(":")
            return {"kind": kind, "tur": tur, "il_kodu": kod}
        if kind == "belediye_ilce":
            _, tur, kod, slug = rest.split(":")
            return {"kind": kind, "tur": tur, "il_kodu": kod, "ilce_slug": slug}
        if kind == "il_ozel_idaresi":
            return {"kind": kind, "il_kodu": rest.split(":")[1]}
        if kind == "kaymakamlik":
            _, kod, slug = rest.split(":")
            return {"kind": kind, "il_kodu": kod, "ilce_slug": slug}
        if kind == "valilik":
            return {"kind": kind, "il_kodu": rest.split(":")[1]}
        if kind == "mevzuat":
            return {"kind": kind, "mevzuat_no": rest.split(":")[1]}
        if kind == "mevzuat_madde":
            _, no, _, madde = rest.split(":")
            return {"kind": kind, "mevzuat_no": no, "madde_no": madde}
        if kind == "kurum":
            return {"kind": kind, "slug": rest.split(":")[1]}
    raise ValueError(f"Tanınmayan ID: {value!r}")
