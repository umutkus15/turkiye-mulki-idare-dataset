"""Mülki idare ontolojik kuralları — saf (pure), test edilebilir.

Türkiye'de idari statüler kanunla deterministiktir. Bu modül, TBB'den gelen
belediye envanterini il/ilçe/belediye/kaymakamlık/il özel idaresi
varlıklarına dönüştürürken **tek doğruluk kaynağıdır**.

Kurallar (config/sources.yaml → derivation_rules ile hizalı)
------------------------------------------------------------
* Büyükşehir ili ise  → `il_ozel_idaresi = False`, tüm ilçelerde
  `kaymakamlik = True`, `belde_belediyesi = False`, her ilçe belediyesi
  `buyuksehir_ilce` türündedir ve ayrıca bir `bsb` belediyesi vardır.
* Büyükşehir değilse → `il_ozel_idaresi = True`, merkez ilçede
  `kaymakamlik = False` (valilik yönetir), diğer tüm ilçelerde `True`.
* İl merkezi ilçe, adı il adıyla aynı olan ilçedir.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.utils.tr_text import slugify

__all__ = [
    "IlGirdi",
    "IlKarari",
    "IlceKarari",
    "BuyuksehirKumesi",
    "IlceKaydi",
    "derive_il_karari",
    "derive_ilce_karari",
    "is_merkez_ilce",
]


@dataclass(frozen=True, slots=True)
class IlGirdi:
    """Ham il kaydı (TBB başlığı veya yapılandırma)."""

    kod: int
    ad: str
    buyuksehir: bool
    ilce_sayisi: int  # TBB'den türetilen ilçe sayısı


@dataclass(frozen=True, slots=True)
class IlKarari:
    kod: str
    ad: str
    slug: str
    buyuksehir: bool
    il_ozel_idaresi: bool
    ilce_sayisi: int
    kaymakamlik_sayisi: int

    @property
    def kaymakamligi_olmayan_merkez(self) -> int:
        return 0 if self.buyuksehir else 1


@dataclass(frozen=True, slots=True)
class IlceKarari:
    """Bir ilçenin türetilmiş statüsü."""

    il_kodu: str
    il_adi: str
    ad: str
    slug: str
    merkez: bool
    kaymakamlik: bool
    belediye_turu: str  # bsb | buyuksehir_ilce | ilce | belde
    il_ozel_idaresi: bool


class BuyuksehirKumesi:
    """Büyükşehir illeri kümesi; ad → normalize karşılaştırma."""

    def __init__(self, adlar: list[str] | set[str]) -> None:
        self._slugs = {slugify(a) for a in adlar}

    def __contains__(self, il_adi: object) -> bool:
        return isinstance(il_adi, str) and slugify(il_adi) in self._slugs

    def __len__(self) -> int:
        return len(self._slugs)

    @property
    def slugs(self) -> frozenset[str]:
        return frozenset(self._slugs)


def is_merkez_ilce(il_adi: str, ilce_adi: str) -> bool:
    """İlçe, il adıyla aynı adı taşıyorsa merkez ilçedir."""
    return slugify(il_adi) == slugify(ilce_adi)


def derive_il_karari(girdi: IlGirdi, *, buyuksehir: bool | None = None) -> IlKarari:
    """İl düzeyinde statüleri türetir."""
    if girdi.ilce_sayisi < 0:
        raise ValueError(f"ilçe sayısı negatif olamaz: {girdi.ad}")
    bs = girdi.buyuksehir if buyuksehir is None else buyuksehir
    kod = f"{girdi.kod:02d}"
    kaymakamlik = girdi.ilce_sayisi if bs else girdi.ilce_sayisi - 1
    return IlKarari(
        kod=kod,
        ad=girdi.ad,
        slug=slugify(girdi.ad),
        buyuksehir=bs,
        il_ozel_idaresi=not bs,
        ilce_sayisi=girdi.ilce_sayisi,
        kaymakamlik_sayisi=kaymakamlik,
    )


def derive_ilce_karari(
    il: IlKarari,
    ilce_adi: str,
    *,
    belediye_turu: str | None = None,
) -> IlceKarari:
    """Bir ilçenin kaymakamlık/il özel idaresi/belediye statüsünü türetir.

    ``belediye_turu`` verilmezse kanun kuralına göre belirlenir:
    büyükşehirde ``buyuksehir_ilce``, diğerlerinde ``ilce``.
    """
    merkez = is_merkez_ilce(il.ad, ilce_adi)
    if il.buyuksehir:
        kaymakamlik = True       # büyükşehirde tüm ilçelerde kaymakam var
        tur = belediye_turu or "buyuksehir_ilce"
        ozel = False
    else:
        kaymakamlik = not merkez  # merkez ilçeyi valilik yönetir
        tur = belediye_turu or "ilce"
        ozel = True

    if tur not in {"bsb", "buyuksehir_ilce", "ilce", "belde"}:
        raise ValueError(f"Geçersiz belediye türü: {tur!r}")

    return IlceKarari(
        il_kodu=il.kod,
        il_adi=il.ad,
        ad=ilce_adi,
        slug=slugify(ilce_adi),
        merkez=merkez,
        kaymakamlik=kaymakamlik,
        belediye_turu=tur,
        il_ozel_idaresi=ozel,
    )


# ── TBB envanterinden il/ilçe modeline dönüşüm ─────────────────────────────


@dataclass(slots=True)
class IlceKaydi:
    """TBB'den gelen tek belediye satırı."""

    il_adi: str
    belediye_adi: str
    website: str

    @property
    def ilce_adi(self) -> str:
        """'Çankaya Belediyesi' → 'Çankaya'; 'X Büyükşehir Belediyesi' → 'X'."""
        ad = self.belediye_adi.strip()
        for suffix in (" Büyükşehir Belediyesi", " Belediyesi"):
            if ad.endswith(suffix):
                return ad[: -len(suffix)].strip()
        return ad
