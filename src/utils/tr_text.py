"""Türkçe metin normalizasyonu ve deterministik slug üretimi.

Türkçe'nin noktalı/noktasız i ayrımı (İ/i, I/ı) Python'un varsayılan
``str.lower()`` davranışıyla uyuşmaz: ``"I".lower() == "i"`` iken Türkçe'de
``"I"`` harfinin küçüğü ``"ı"``'dır. Bu modül, tüm dönüşümleri açık bir
karakter tablosu üzerinden yaparak platformdan bağımsız, deterministik
sonuç garanti eder.

Temel sözleşmeler
-----------------
* ``normalize``  : NFC + boşluk sadeleştirme; harflere dokunmaz.
* ``tr_lower``   : Türkçe kurallarına göre küçük harfe çevirir.
* ``tr_upper``   : Türkçe kurallarına göre büyük harfe çevirir.
* ``fold_ascii`` : Aksanlı Türkçe harfleri ASCII karşılıklarına indirger.
* ``slugify``    : URL/ID güvenli, ASCII, küçük harfli slug üretir.
* ``ascii_slug`` : ``slugify`` için geriye dönük uyumlu takma ad.
* ``case_suffix`` / ``with_case`` : Özel isimlere Türkçe hâl eki getirir
  (ünlü uyumu + ünsüz benzeşmesi).

Tüm fonksiyonlar saftır (pure); global durum tutmaz ve aynı girdi için
her zaman aynı çıktıyı verir. Bu, boru hattının determinizm garantisinin
temelidir.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = [
    "ASCII_FOLD_MAP",
    "normalize",
    "tr_lower",
    "tr_upper",
    "fold_ascii",
    "slugify",
    "ascii_slug",
    "is_ascii",
    "collapse_whitespace",
    "case_suffix",
    "with_case",
    "locative_suffix",
    "genitive_suffix",
    "dative_suffix",
    "accusative_suffix",
]

# Türkçe'ye özgü büyük/küçük harf eşlemeleri. Python'un yerleşik
# ``str.lower``/``str.upper`` çağrılarından ÖNCE uygulanır.
_TR_LOWER_MAP = str.maketrans({"I": "ı", "İ": "i"})
_TR_UPPER_MAP = str.maketrans({"i": "İ", "ı": "I"})

# Aksanlı harflerin ASCII karşılıkları. Hem küçük hem büyük harf
# varyantları ayrı ayrı tanımlanır; böylece ``fold_ascii`` tek başına
# (küçük harfe çevirmeden) de kullanılabilir.
ASCII_FOLD_MAP: dict[str, str] = {
    "ç": "c", "Ç": "C",
    "ğ": "g", "Ğ": "G",
    "ı": "i", "I": "I",
    "İ": "I", "i": "i",
    "ö": "o", "Ö": "O",
    "ş": "s", "Ş": "S",
    "ü": "u", "Ü": "U",
    "â": "a", "Â": "A",
    "î": "i", "Î": "I",
    "û": "u", "Û": "U",
    "ê": "e", "Ê": "E",
    "ô": "o", "Ô": "O",
    "é": "e", "É": "E",
    "è": "e", "È": "E",
    "á": "a", "Á": "A",
    "à": "a", "À": "A",
    "ñ": "n", "Ñ": "N",
}

_FOLD_TABLE = str.maketrans(ASCII_FOLD_MAP)

_WHITESPACE_RE = re.compile(r"\s+")
_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")


def collapse_whitespace(text: str) -> str:
    """Tüm boşluk dizilerini tek boşluğa indirger ve uçları kırpar."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def normalize(text: str) -> str:
    """Unicode NFC normalizasyonu + boşluk sadeleştirme.

    Harflerin büyüklüğüne veya aksanına dokunmaz; yalnızca bileşik
    karakterleri (ör. ``ç̧``) tek kod noktasına indirger ve satır
    sonu/sekme gibi boşlukları tek boşluğa çevirir.
    """
    if not isinstance(text, str):
        raise TypeError(f"text str olmalı, alınan: {type(text).__name__}")
    return collapse_whitespace(unicodedata.normalize("NFC", text))


def tr_lower(text: str) -> str:
    """Türkçe kurallarına göre küçük harfe çevirir.

    >>> tr_lower("İSTANBUL")
    'istanbul'
    >>> tr_lower("IĞDIR")
    'ığdır'
    """
    return text.translate(_TR_LOWER_MAP).lower()


def tr_upper(text: str) -> str:
    """Türkçe kurallarına göre büyük harfe çevirir.

    >>> tr_upper("istanbul")
    'İSTANBUL'
    >>> tr_upper("ığdır")
    'IĞDIR'
    """
    return text.translate(_TR_UPPER_MAP).upper()


def fold_ascii(text: str) -> str:
    """Aksanlı harfleri ASCII karşılıklarına indirger (büyüklük korunur)."""
    return text.translate(_FOLD_TABLE)


def is_ascii(text: str) -> bool:
    """Metnin yalnızca ASCII karakterler içerip içermediğini döndürür."""
    return text.isascii()


def slugify(text: str, *, max_length: int = 80) -> str:
    """Türkçe metinden ASCII, küçük harfli, deterministik slug üretir.

    Kurallar
    --------
    1. NFC normalizasyonu ve boşluk sadeleştirme.
    2. Türkçe küçük harfe çevirme (``I`` → ``ı`` → ``i``).
    3. ASCII indirgeme (``ı`` → ``i``, ``ş`` → ``s``, ...).
    4. Alfanümerik olmayan her dizi tek ``-`` olur.
    5. Baş/son ``-`` kırpılır; ``max_length`` sınırında kelime ortasından
       kesilmemeye çalışılır.

    >>> slugify("Çankaya")
    'cankaya'
    >>> slugify("Kahramanmaraş")
    'kahramanmaras'
    >>> slugify("Hakkâri / Yüksekova")
    'hakkari-yuksekova'
    """
    if not isinstance(text, str):
        raise TypeError(f"text str olmalı, alınan: {type(text).__name__}")
    if max_length < 1:
        raise ValueError("max_length en az 1 olmalı")

    folded = fold_ascii(tr_lower(normalize(text)))
    slug = _NON_SLUG_RE.sub("-", folded).strip("-")

    if len(slug) > max_length:
        cut = slug[:max_length]
        # Kelime ortasından kesmemek için son tam kelimeye geri dön.
        if "-" in cut:
            cut = cut[: cut.rfind("-")]
        slug = cut.strip("-")

    return slug


# Geriye dönük uyumluluk / okunabilirlik için takma ad.
ascii_slug = slugify


# ═══════════════════════════════════════════════════════════════════════════
# Türkçe hâl ekleri (özel isimler)
# ═══════════════════════════════════════════════════════════════════════════
#
# Kurallar (TDK):
#   * Büyük ünlü uyumu: son ünlü a,ı,o,u → art; e,i,ö,ü → ön.
#   * Küçük ünlü uyumu (4'lü): a,ı → ı · e,i → i · o,u → u · ö,ü → ü.
#   * Ünsüz benzeşmesi ("fıstıkçı şahap"): p,ç,t,k,f,s,ş,h ile biten
#     sözcüklerde bulunma eki d → t olur (Kars'ta, Ürgüp'te).
#   * Ünlüyle biten özel isimlerde kaynaştırma: ilgi "n", yönelme "y",
#     belirtme "y" (Ankara'nın, Ankara'ya, Ankara'yı).

_VOWELS = frozenset("aeıioöuü")
_BACK_VOWELS = frozenset("aıou")
_FRONT_VOWELS = frozenset("eiöü")
_UNVOICED = frozenset("pçtkfşsh")  # fıstıkçı şahap: p, ç, t, k, f, s, ş, h
_VOWEL_FOLD = {"â": "a", "î": "i", "û": "u"}

_CASES = frozenset({"locative", "genitive", "dative", "accusative"})


def _last_letter(name: str) -> str:
    """İsmin son harfini (küçük) döndürür; noktalama/boşluk atlanır."""
    for ch in reversed(name):
        low = tr_lower(ch)
        if low.isalpha():
            return low
    raise ValueError(f"İsimde harf bulunamadı: {name!r}")


def _last_vowel(name: str) -> str:
    """İsmin son ünlüsünü (küçük, â→a vb. sadeleştirilmiş) döndürür."""
    for ch in reversed(name):
        low = tr_lower(ch)
        low = _VOWEL_FOLD.get(low, low)
        if low in _VOWELS:
            return low
    raise ValueError(f"İsimde ünlü bulunamadı: {name!r}")


def _four_way(name: str) -> str:
    v = _last_vowel(name)
    if v in "aı":
        return "ı"
    if v in "ei":
        return "i"
    if v in "ou":
        return "u"
    return "ü"


def _two_way(name: str) -> str:
    return "a" if _last_vowel(name) in _BACK_VOWELS else "e"


def _ends_with_vowel(name: str) -> bool:
    return _last_letter(name) in _VOWELS


def locative_suffix(name: str) -> str:
    """Bulunma hâli eki: ``da / de / ta / te``.

    >>> locative_suffix("Kars")
    'ta'
    >>> locative_suffix("Ürgüp")
    'te'
    >>> locative_suffix("Ankara")
    'da'
    """
    d = "t" if _last_letter(name) in _UNVOICED else "d"
    return d + _two_way(name)


def genitive_suffix(name: str) -> str:
    """İlgi (tamlayan) hâli eki: ``nın / nin / nun / nün / ın / in / un / ün``.

    Ünlüyle biten isimlerde kaynaştırma ``n`` kullanılır.

    >>> genitive_suffix("Ankara")
    'nın'
    >>> genitive_suffix("Kars")
    'ın'
    >>> genitive_suffix("Ürgüp")
    'ün'
    """
    core = _four_way(name)
    return ("n" + core + "n") if _ends_with_vowel(name) else (core + "n")


def dative_suffix(name: str) -> str:
    """Yönelme hâli eki: ``a / e / ya / ye``.

    >>> dative_suffix("Ankara")
    'ya'
    >>> dative_suffix("Kars")
    'a'
    >>> dative_suffix("Ürgüp")
    'e'
    """
    core = _two_way(name)
    return ("y" + core) if _ends_with_vowel(name) else core


def accusative_suffix(name: str) -> str:
    """Belirtme hâli eki: ``ı / i / u / ü / yı / yi / yu / yü``.

    >>> accusative_suffix("Ankara")
    'yı'
    >>> accusative_suffix("Kars")
    'ı'
    >>> accusative_suffix("Ürgüp")
    'ü'
    """
    core = _four_way(name)
    return ("y" + core) if _ends_with_vowel(name) else core


_SUFFIX_FUNCS = {
    "locative": locative_suffix,
    "genitive": genitive_suffix,
    "dative": dative_suffix,
    "accusative": accusative_suffix,
}


def case_suffix(name: str, case: str) -> str:
    """Verilen hâl için eki döndürür.

    ``case`` ∈ ``{locative, genitive, dative, accusative}``.
    """
    if case not in _CASES:
        raise ValueError(
            f"Geçersiz hâl: {case!r}; geçerli olanlar: {sorted(_CASES)}"
        )
    if not isinstance(name, str) or not name.strip():
        raise ValueError("İsim boş olamaz")
    return _SUFFIX_FUNCS[case](name.strip())


def with_case(name: str, case: str) -> str:
    """Özel isme kesme işaretiyle hâl eki ekler.

    >>> with_case("Kars", "locative")
    "Kars'ta"
    >>> with_case("Ankara", "genitive")
    "Ankara'nın"
    """
    return f"{name.strip()}'{case_suffix(name, case)}"
