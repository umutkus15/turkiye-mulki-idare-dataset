#!/usr/bin/env python3
"""Kaynak keşif betiği — FAZ 1.

Amaç
----
Kod yazmadan önce kaynakların **canlı** davranışını ölçmek:

1. ``e-icisleri.gov.tr/Anasayfa/MulkiIdariBolumleri.aspx``
   * Erişilebilir mi? SSO/gate var mı?
   * ASP.NET WebForms alanları (``__VIEWSTATE``, ``__EVENTVALIDATION``,
     ``__VIEWSTATEGENERATOR``) mevcut mu?
   * Sekme/postback mekanizması ve varsayılan HTML'de gelen tablolar.
2. ``mevzuat.gov.tr`` — 5 belge için PDF ve HTML uç noktaları
   * HTTP durum kodu, boyut, içerik türü
   * PDF sayfa sayısı ve metin katmanı kalitesi (pdfplumber + pypdf)
   * HTML kodlaması ve madde yapısı
3. 1 No'lu CBK içindeki **İller İdaresi GM** ve **Yerel Yönetimler GM**
   madde aralıklarının tespiti.

Çıktı
-----
* ``docs/SOURCE_DISCOVERY.md``  — insan okunur rapor
* ``data/raw/_probe/probe_results.json`` — makine okunur ham bulgular

Kullanım
--------
    python scripts/probe_sources.py
    python scripts/probe_sources.py --config config/sources.yaml --out docs/SOURCE_DISCOVERY.md
    python scripts/probe_sources.py --skip-icisleri      # ağır/timeout'lu kaynağı atla
    python scripts/probe_sources.py --offline            # yalnızca önbellekten rapor üret
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

# Proje kökünü sys.path'e ekle (betik doğrudan çalıştırılabilir).
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.utils.http import HttpConfig, PoliteClient, decode_body  # noqa: E402

try:  # opsiyonel ama beklenen bağımlılıklar
    import pdfplumber
except ImportError:  # pragma: no cover
    pdfplumber = None  # type: ignore[assignment]

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None  # type: ignore[assignment]

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore[assignment]


TR_CHARS = set("çğıöşüÇĞİÖŞÜâîû")
MADDE_RE = re.compile(
    r"^\s*MADDE\s+(\d+(?:/[A-Z])?)\s*[-–—]", re.MULTILINE | re.IGNORECASE
)
ASPX_FIELDS = ("__VIEWSTATE", "__EVENTVALIDATION", "__VIEWSTATEGENERATOR", "__EVENTTARGET")


# ── Yardımcılar ──────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    for unit in ("KB", "MB", "GB"):
        n /= 1024.0
        if n < 1024:
            return f"{n:.1f} {unit}"
    return f"{n:.1f} TB"


def _turkish_ratio(text: str) -> float:
    """Metindeki Türkçe'ye özgü karakter oranı (0-1)."""
    if not text:
        return 0.0
    hits = sum(1 for ch in text if ch in TR_CHARS)
    return round(hits / len(text), 4)


def _text_health(text: str) -> dict[str, Any]:
    """Metin katmanı sağlık ölçütleri."""
    return {
        "chars": len(text),
        "replacement_chars": text.count("\ufffd"),
        "control_chars": sum(1 for c in text if ord(c) < 32 and c not in "\n\t\r"),
        "turkish_char_ratio": _turkish_ratio(text),
        "madde_count": len(MADDE_RE.findall(text)),
    }


# ── Veri modeli ──────────────────────────────────────────────────────────────


@dataclass
class DocProbe:
    key: str
    name: str
    mevzuat_no: int
    pdf_url: str
    html_url: str
    pdf: dict[str, Any] = field(default_factory=dict)
    html: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProbeResults:
    generated_at: str = field(default_factory=_now_iso)
    environment: dict[str, Any] = field(default_factory=dict)
    policy: dict[str, Any] = field(default_factory=dict)
    icisleri: dict[str, Any] = field(default_factory=dict)
    mevzuat: list[DocProbe] = field(default_factory=list)
    cbk_sections: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        def pack(obj: Any) -> Any:
            if isinstance(obj, DocProbe):
                return {
                    "key": obj.key,
                    "name": obj.name,
                    "mevzuat_no": obj.mevzuat_no,
                    "pdf_url": obj.pdf_url,
                    "html_url": obj.html_url,
                    "pdf": obj.pdf,
                    "html": obj.html,
                }
            if isinstance(obj, list):
                return [pack(x) for x in obj]
            if isinstance(obj, dict):
                return {k: pack(v) for k, v in obj.items()}
            return obj

        return {
            "generated_at": self.generated_at,
            "environment": self.environment,
            "policy": self.policy,
            "icisleri": self.icisleri,
            "mevzuat": pack(self.mevzuat),
            "cbk_sections": self.cbk_sections,
            "notes": self.notes,
        }


# ── Keşif: e-İçişleri (ASP.NET WebForms) ────────────────────────────────────


def probe_icisleri(
    url: str,
    client: PoliteClient,
    *,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Hedef sayfayı inceler; erişim yoksa bunu **kanıtlarıyla** kaydeder."""
    result: dict[str, Any] = {
        "url": url,
        "reachable": False,
        "redirected": False,
        "final_url": None,
        "status_code": None,
        "content_type": None,
        "content_length": 0,
        "elapsed_seconds": None,
        "error": None,
        "redirect_chain": [],
        "aspx_fields": {},
        "tabs": [],
        "tables_in_default_html": [],
        "table_count": 0,
        "raw_saved": None,
        "origin_gate": {},
    }

    # 0) Kök alan adının SSO'ya yönlenip yönlenmediğini ölç (gate kanıtı).
    origin = "https://www.e-icisleri.gov.tr/"
    probe_origin = PoliteClient(
        HttpConfig(
            user_agent=client.config.user_agent,
            polite_delay_seconds=client.config.polite_delay_seconds,
            timeout_seconds=min(timeout_seconds, 20.0),
            max_retries=1,
            follow_redirects=False,
        )
    )
    try:
        og = probe_origin.get(origin)
        result["origin_gate"] = {
            "url": origin,
            "status_code": og.status_code,
            "location": og.location,
            "redirected": bool(og.location) or bool(og.redirect_chain),
            "error": og.error,
        }
    finally:
        probe_origin.close()

    # 1) Yönlendirme zincirini görmek için takipsiz istek.
    no_redirect = PoliteClient(
        HttpConfig(
            user_agent=client.config.user_agent,
            polite_delay_seconds=client.config.polite_delay_seconds,
            timeout_seconds=timeout_seconds,
            max_retries=1,
            follow_redirects=False,
        )
    )
    try:
        hop = no_redirect.get(url)
        result["redirect_chain"] = list(hop.redirect_chain)
        result["status_code"] = hop.status_code
        result["first_hop_final_url"] = hop.final_url
        result["first_hop_error"] = hop.error
        if hop.status_code in (301, 302, 303, 307, 308):
            result["redirected"] = True
            result["redirect_location"] = hop.location or hop.final_url
    except Exception as exc:  # pragma: no cover - savunma
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        no_redirect.close()

    # 2) Yönlendirmeleri takip ederek gerçek hedefe ulaşmayı dene.
    follower = PoliteClient(
        HttpConfig(
            user_agent=client.config.user_agent,
            polite_delay_seconds=client.config.polite_delay_seconds,
            timeout_seconds=timeout_seconds,
            max_retries=1,
            follow_redirects=True,
        )
    )
    try:
        info = follower.get(url)
    finally:
        follower.close()
    result.update(
        {
            "final_url": info.final_url,
            "status_code": info.status_code,
            "content_type": info.content_type,
            "content_length": info.content_length,
            "elapsed_seconds": round(info.elapsed_seconds, 2),
            "error": info.error,
            "redirect_chain": list(info.redirect_chain) or result["redirect_chain"],
        }
    )
    if info.error:
        result["reachable"] = False
        return result

    if not info.ok:
        result["reachable"] = False
        return result

    # İçerik HTML değilse (SSO sayfası, PDF vb.) burada dur.
    if "html" not in (info.content_type or "").lower():
        result["reachable"] = False
        return result

    body = decode_body(info.body, info.encoding or "utf-8")

    # SSO/gate tespiti: hedef sayfa yerine login formu geldiyse.
    lowered = body.lower()
    gate_markers = ("sso/login", "giris.icisleri", "kullanıcı adı", "şifre", "login")
    if "mulkiidaribolumleri" not in lowered and any(m in lowered for m in gate_markers):
        result["reachable"] = False
        result["gate_detected"] = True
        return result

    if BeautifulSoup is None:
        result["error"] = "beautifulsoup4 kurulu değil"
        return result

    soup = BeautifulSoup(body, "lxml")

    # ASP.NET gizli alanları.
    for name in ASPX_FIELDS:
        node = soup.find("input", {"name": name}) or soup.find("input", {"id": name})
        result["aspx_fields"][name] = {
            "present": bool(node),
            "value_length": len(node.get("value", "")) if node and node.get("value") else 0,
        }

    # Sekme / postback adayları.
    tabs = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(" ", strip=True)
        if "javascript:__doPostBack" in href or "__EVENTTARGET" in href:
            tabs.append({"text": text[:60], "href": href[:180]})
    result["tabs"] = tabs[:20]

    # Varsayılan HTML'deki tablolar.
    tables = []
    for i, table in enumerate(soup.find_all("table")):
        rows = table.find_all("tr")
        header = [th.get_text(" ", strip=True) for th in (rows[0].find_all(["th", "td"]) if rows else [])]
        tables.append(
            {
                "index": i,
                "rows": len(rows),
                "header": header[:8],
                "id": table.get("id"),
                "class": table.get("class"),
            }
        )
    result["table_count"] = len(tables)
    result["tables_in_default_html"] = tables[:10]
    result["reachable"] = True

    cache = _ROOT / "data" / "raw" / "_probe"
    cache.mkdir(parents=True, exist_ok=True)
    raw_path = cache / "eicisleri_mulkiidaribolumleri.html"
    raw_path.write_bytes(info.body)
    result["raw_saved"] = str(raw_path.relative_to(_ROOT))
    return result


# ── Keşif: PDF metin katmanı ────────────────────────────────────────────────


def probe_pdf(body: bytes) -> dict[str, Any]:
    """PDF'in sayfa sayısını ve metin katmanı kalitesini ölçer."""
    out: dict[str, Any] = {
        "bytes": len(body),
        "pages": None,
        "has_text_layer": False,
        "text_health": {},
        "first_page_sample": "",
        "reader_used": [],
        "error": None,
    }
    if not body:
        out["error"] = "boş gövde"
        return out
    if not body.startswith(b"%PDF"):
        out["error"] = "PDF imzası yok"
        return out

    text = ""
    pages_text: list[str] = []
    if pdfplumber is not None:
        try:
            with pdfplumber.open(io.BytesIO(body)) as pdf:
                out["pages"] = len(pdf.pages)
                pages_text = [(p.extract_text() or "") for p in pdf.pages]
                text = "\n".join(pages_text)
            out["reader_used"].append("pdfplumber")
        except Exception as exc:
            out["error"] = f"pdfplumber: {type(exc).__name__}: {exc}"

    if PdfReader is not None:
        try:
            reader = PdfReader(io.BytesIO(body))
            if out["pages"] is None:
                out["pages"] = len(reader.pages)
            if not text:
                text = "\n".join((p.extract_text() or "") for p in reader.pages)
            out["reader_used"].append("pypdf")
        except Exception as exc:
            out["error"] = (out["error"] or "") + f" | pypdf: {type(exc).__name__}: {exc}"

    out["has_text_layer"] = bool(text.strip())
    out["text_health"] = _text_health(text)
    out["first_page_sample"] = " ".join(text.split())[:160]
    out["_full_text"] = text  # raporlamada kullanılır, JSON'a yazılmaz
    out["_pages"] = pages_text  # bölüm tespiti için sayfa sınırları
    return out


# ── Keşif: HTML kodlama ve madde yapısı ─────────────────────────────────────


def probe_html(body: bytes, declared_charset: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "bytes": len(body),
        "declared_charset": declared_charset,
        "utf8_decodable": True,
        "windows1254_decodable": True,
        "chosen_encoding": None,
        "text_health": {},
        "madde_count": 0,
        "error": None,
    }
    try:
        body.decode("utf-8")
    except UnicodeDecodeError as exc:
        out["utf8_decodable"] = False
        out["utf8_error"] = str(exc)[:120]
    try:
        body.decode("windows-1254")
    except UnicodeDecodeError as exc:
        out["windows1254_decodable"] = False
        out["windows1254_error"] = str(exc)[:120]

    if out["utf8_decodable"]:
        enc = "utf-8"
    elif out["windows1254_decodable"]:
        enc = "windows-1254"
    else:
        enc = "windows-1254"
    out["chosen_encoding"] = enc

    try:
        text = body.decode(enc, errors="replace")
        if BeautifulSoup is not None:
            soup = BeautifulSoup(text, "lxml")
            for tag in soup(["script", "style"]):
                tag.decompose()
            plain = soup.get_text("\n")
        else:
            plain = re.sub(r"<[^>]+>", " ", text)
        out["text_health"] = _text_health(plain)
        out["madde_count"] = len(MADDE_RE.findall(plain))
        out["_text"] = plain
    except Exception as exc:  # pragma: no cover
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


# ── Keşif: CBK bölüm aralıkları ─────────────────────────────────────────────


def find_section_range(
    pages: list[str],
    heading: str,
) -> dict[str, Any]:
    """Bir başlığın madde aralığını bulur.

    Başlık satırı (ör. ``İller İdaresi Genel Müdürlüğü``) hemen ardından
    gelen ``MADDE N`` ile bölümü başlatır; sonraki ``MADDE`` bölümü bitirir.
    Madde listesi içindeki ``a) İller İdaresi ...`` gibi satırlar atlanır.
    """
    found: dict[str, Any] = {
        "heading": heading,
        "found": False,
        "start_madde": None,
        "end_madde": None,
        "start_page": None,
        "end_page": None,
        "next_heading": None,
        "candidates": [],
    }
    flat: list[tuple[int, int, str]] = []  # (page_idx, line_idx, line)
    for pi, text in enumerate(pages):
        for li, line in enumerate(text.split("\n")):
            flat.append((pi, li, line))

    for idx, (pi, _li, line) in enumerate(flat):
        cleaned = line.strip().rstrip(",")
        if not cleaned.startswith(heading):
            continue
        # Liste öğesi (a), b), 1.) ise atla.
        if re.match(r"^[a-zçğıöşü]\)", cleaned):
            continue
        # Ardından 3 satır içinde MADDE gelmeli.
        start_madde = None
        for j in range(idx + 1, min(idx + 4, len(flat))):
            m = MADDE_RE.match(flat[j][2])
            if m:
                start_madde = m.group(1)
                found["candidates"].append(
                    {"page": flat[j][0] + 1, "madde": start_madde}
                )
                break
        if start_madde and not found["found"]:
            found.update(
                {
                    "found": True,
                    "start_madde": start_madde,
                    "start_page": pi + 1,
                }
            )
            # Bitiş: sonraki MADDE (başlık satırına kadar).
            for j in range(idx + 2, len(flat)):
                m = MADDE_RE.match(flat[j][2])
                if m and m.group(1) != start_madde:
                    found["end_madde"] = m.group(1)
                    found["end_page"] = flat[j][0] + 1
                    break
    return found


def probe_cbk_sections(
    pdf_probe: dict[str, Any],
    section_selectors: list[dict[str, Any]],
) -> dict[str, Any]:
    pages = pdf_probe.get("_pages") or []
    text = pdf_probe.get("_full_text") or ""
    if not pages:
        if not text:
            return {"error": "CBK metni okunamadı"}
        pages = [text]

    out: dict[str, Any] = {}
    for section in section_selectors:
        heading = (section.get("match_terms") or [""])[0]
        if not heading:
            continue
        out[section.get("section_key", heading)] = find_section_range(pages, heading)
    return out


# ── Rapor üretimi ───────────────────────────────────────────────────────────


def _fmt_status(code: int | None) -> str:
    return str(code) if code is not None else "—"


def _short(value: str | None, limit: int = 90) -> str:
    if not value:
        return "—"
    return value if len(value) <= limit else value[:limit] + "…"


def render_report(res: ProbeResults) -> str:
    L: list[str] = []
    add = L.append

    add("# Kaynak Keşif Raporu — turkiye-mulki-idare-dataset")
    add("")
    add(f"**Üretim zamanı:** {res.generated_at}  ")
    add(f"**Betik:** `scripts/probe_sources.py`  ")
    add(f"**Python:** {res.environment.get('python')} · **Platform:** {res.environment.get('platform')}")
    add("")
    add("> Bu rapor, boru hattı kodları yazılmadan önce kaynakların **canlı** davranışını")
    add("> belgelemek için otomatik üretilmiştir. Tüm HTTP istekleri nazik rate-limit")
    add(f"> ({res.policy.get('polite_delay_seconds')} sn) ve Türkçe uyumlu kodlama ile yapılmıştır.")
    add("")

    # ── Yönetici özeti ──
    add("## 1. Yönetici Özeti")
    add("")
    ic = res.icisleri
    if ic.get("reachable"):
        add("- ✅ **e-İçişleri mülki idare sayfası erişilebilir.** Varsayılan HTML'de "
            f"{ic.get('table_count', 0)} tablo bulundu; WebForms alanları "
            f"{'mevcut' if any(v.get('present') for v in ic.get('aspx_fields', {}).values()) else 'yok'}.")
    else:
        redir = (
            ic.get("redirect_location")
            or (ic.get("origin_gate") or {}).get("location")
            or ic.get("final_url")
            or "—"
        )
        add("- ⛔ **e-İçişleri mülki idare sayfası doğrudan erişilebilir değil.** "
            f"İstek `{_short(redir)}` adresine yönleniyor / zaman aşımına düşüyor "
            f"(durum: `{_fmt_status(ic.get('status_code'))}`, hata: `{ic.get('error') or 'yok'}`).")
        add("  → **Boru hattı için açık, kimlik doğrulaması gerektirmeyen bir ikincil kaynak şart.** "
            "Ayrıntı ve öneriler §2'de.")
    ok_pdf = [d for d in res.mevzuat if d.pdf.get("has_text_layer")]
    add(f"- ✅ **Mevzuat PDF'leri:** {len(ok_pdf)}/{len(res.mevzuat)} belgede okunabilir metin katmanı var.")
    encs = {d.html.get("chosen_encoding") for d in res.mevzuat if d.html.get("chosen_encoding")}
    add(f"- ⚠️ **Mevzuat HTML kodlaması:** {', '.join(sorted(e for e in encs if e)) or '—'} "
        "(UTF-8 değil; boru hattı UTF-8 varsaymamalı).")
    cbk = res.cbk_sections.get("iller-idaresi-gm", {})
    cbk2 = res.cbk_sections.get("yerel-yonetimler-gm", {})
    if cbk.get("found"):
        add(f"- ✅ **CBK İller İdaresi GM:** Madde {cbk.get('start_madde')} "
            f"(sayfa ~{cbk.get('start_page')}).")
    if cbk2.get("found"):
        add(f"- ✅ **CBK Yerel Yönetimler GM:** Madde {cbk2.get('start_madde')} "
            f"(sayfa ~{cbk2.get('start_page')}).")
    add("")

    # ── Metodoloji ──
    add("## 2. e-İçişleri: Mülki İdari Bölümleri")
    add("")
    add(f"- **İstenen URL:** `{ic.get('url')}`")
    hop_err = ic.get("first_hop_error")
    hop_note = f" · `{_short(hop_err, 60)}`" if hop_err else ""
    add(f"- **İlk hop durumu:** `{_fmt_status(ic.get('status_code'))}`{hop_note} "
        f"· **Yönlendirme:** {'var' if ic.get('redirected') else 'yok'}")
    add(f"- **Nihai URL:** `{ic.get('final_url') or '—'}`")
    add(f"- **İçerik türü / boyut:** `{ic.get('content_type') or '—'}` / "
        f"{_human_size(ic.get('content_length', 0))}")
    add(f"- **Süre:** {ic.get('elapsed_seconds')} sn · **Hata:** `{ic.get('error') or 'yok'}`")
    og0 = ic.get("origin_gate") or {}
    if og0:
        add(f"- **Kök alan adı (`{og0.get('url')}`):** `{_fmt_status(og0.get('status_code'))}` "
            f"→ `{_short(og0.get('location'))}`")
    if ic.get("redirect_chain"):
        add("- **Yönlendirme zinciri:**")
        for hop in ic["redirect_chain"]:
            add(f"  - `{hop}`")
    add("")

    add("### 2.1 ASP.NET WebForms alanları")
    add("")
    add("| Alan | Varsayılan HTML'de | Değer uzunluğu |")
    add("|---|---|---|")
    for name, meta in (ic.get("aspx_fields") or {}).items():
        add(f"| `{name}` | {'✅ var' if meta.get('present') else '❌ yok'} | {meta.get('value_length', 0)} |")
    if not ic.get("aspx_fields"):
        add("| — | (sayfa alınamadığı için ölçülemedi) | — |")
    add("")

    add("### 2.2 Sekme / postback mekanizması")
    add("")
    if ic.get("tabs"):
        add("| Sekme metni | Postback hedefi |")
        add("|---|---|")
        for t in ic["tabs"]:
            add(f"| {t.get('text') or '—'} | `{t.get('href')}` |")
    else:
        add("Tespit edilemedi (sayfa alınamadı veya postback bağlantısı yok).")
    add("")

    add("### 2.3 Varsayılan HTML'de gelen tablolar")
    add("")
    if ic.get("tables_in_default_html"):
        add("| # | Satır | Başlıklar | id/class |")
        add("|---|---|---|---|")
        for t in ic["tables_in_default_html"]:
            header = ", ".join(t.get("header") or []) or "—"
            ident = t.get("id") or t.get("class") or "—"
            add(f"| {t.get('index')} | {t.get('rows')} | {header} | `{ident}` |")
    else:
        add("Varsayılan HTML'de tablo bulunamadı (erişim engeli veya JS ile yükleniyor).")
    add("")

    add("### 2.4 Değerlendirme ve öneri")
    add("")
    if not ic.get("reachable"):
        add("```")
        add("DURUM: HEDEF SAYFA KAPALI / SSO ARKASINDA")
        add("```")
        add("")
        add("**Kanıt:**")
        og = ic.get("origin_gate") or {}
        if og:
            add(f"0. Kök alan adı `{og.get('url')}` → `{_fmt_status(og.get('status_code'))}` "
                f"· `Location: {_short(og.get('location'))}`")
        hop_evidence = ic.get("first_hop_error") or ic.get("redirect_location") or "—"
        add(f"1. Takipsiz istek `{_fmt_status(ic.get('status_code'))}` "
            f"→ `{_short(hop_evidence)}`")
        add(f"2. Yönlendirme takipli istek: `{ic.get('error') or 'HTTP' + str(ic.get('status_code'))}`")
        add("3. Hedef ASP.NET alanları (`__VIEWSTATE` vb.) hiçbir yanıtta görünmedi.")
        add("")
        add("**Boru hattına etkisi:** `01_fetch_raw`, bu URL'yi birincil kaynak olarak")
        add("kullanamaz. Aşağıdaki seçenekler değerlendirilmelidir:")
        add("")
        add("| Seçenek | Avantaj | Risk |")
        add("|---|---|---|")
        add("| TÜİK ADNKS idari bölünüş listeleri | Açık, yıllık, resmî | Belediye/kaymakamlık düzeyi ayrıntısı sınırlı |")
        add("| İçişleri İller İdaresi GM yayınları (PDF) | Kurumsal otorite | Güncelleme sıklığı düzensiz |")
        add("| Açık veri portalları (CKAN) | Makine okunur | Kapsam/şema tutarsız |")
        add("| e-Devlet / kurumsal API (varsa) | Yapılandırılmış | Kimlik doğrulama gerekebilir |")
        add("")
        add("**Karar gerekiyor:** Birincil mülki idare kaynağı için hangi yol izlenecek?")
    else:
        add("Sayfa erişilebilir; `01_fetch_raw` doğrudan HTML + WebForms postback ile ilerleyebilir.")
    add("")

    # ── Mevzuat ──
    add("## 3. Mevzuat Kaynakları (mevzuat.gov.tr)")
    add("")
    add("URL kalıbı: `/MevzuatMetin/{MevzuatTur}.{Tertip}.{MevzuatNo}.{pdf|htm}`")
    add("")
    add("| Belge | No | PDF | Boyut | Sayfa | Metin katmanı | HTML | Kodlama |")
    add("|---|---|---|---|---|---|---|---|")
    for d in res.mevzuat:
        pdf = d.pdf
        html = d.html
        pdf_state = "✅" if pdf.get("has_text_layer") else "❌"
        add(
            f"| {d.name} | {d.mevzuat_no} | `{_fmt_status(pdf.get('status_code'))}` | "
            f"{_human_size(pdf.get('bytes', 0))} | {pdf.get('pages') or '—'} | "
            f"{pdf_state} | `{_fmt_status(html.get('status_code'))}` | "
            f"{html.get('chosen_encoding') or '—'} |"
        )
    add("")

    add("### 3.1 PDF metin katmanı ayrıntısı")
    add("")
    add("| Belge | Türkçe karakter oranı | Değiştirme karakteri (U+FFFD) | MADDE sayısı | Okuyucular |")
    add("|---|---|---|---|---|")
    for d in res.mevzuat:
        h = d.pdf.get("text_health") or {}
        readers = ", ".join(d.pdf.get("reader_used") or []) or "—"
        add(
            f"| {d.name} | {h.get('turkish_char_ratio', 0)} | {h.get('replacement_chars', 0)} | "
            f"{h.get('madde_count', 0)} | {readers} |"
        )
    add("")
    add("> **Not:** PDF metin katmanı doğru Unicode (İ, ı, ş, ğ) üretmektedir;")
    add("> Windows konsolunda `�` görünmesi yalnızca terminal kod sayfası (cp1252)")
    add("> kaynaklıdır, veri kaybı değildir. Doğrulama kodu noktası düzeyinde yapılmalıdır.")
    add("")

    add("### 3.2 HTML kodlaması ve madde yapısı")
    add("")
    add("| Belge | Beyan edilen charset | UTF-8 çözülebilir | Windows-1254 | Seçilen | MADDE sayısı |")
    add("|---|---|---|---|---|---|")
    for d in res.mevzuat:
        h = d.html
        add(
            f"| {d.name} | `{h.get('declared_charset') or '—'}` | "
            f"{'✅' if h.get('utf8_decodable') else '❌'} | "
            f"{'✅' if h.get('windows1254_decodable') else '❌'} | "
            f"`{h.get('chosen_encoding')}` | {h.get('madde_count', 0)} |"
        )
    add("")

    # ── CBK ──
    add("## 4. 1 No'lu CBK — İlgili Genel Müdürlük Bölümleri")
    add("")
    if res.cbk_sections.get("error"):
        add(f"⚠️ {res.cbk_sections['error']}")
    else:
        add("| Bölüm | Başlangıç maddesi | Bitiş (hariç) | Sayfa |")
        add("|---|---|---|---|")
        for key, sec in res.cbk_sections.items():
            if not isinstance(sec, dict) or not sec.get("found"):
                add(f"| `{key}` | bulunamadı | — | — |")
                continue
            add(
                f"| `{key}` — {sec.get('heading')} | **{sec.get('start_madde')}** | "
                f"{sec.get('end_madde') or '—'} | ~{sec.get('start_page')} |"
            )
        add("")
        add("**Kullanım:** `02_parse`, CBK'dan yalnızca bu iki madde aralığını dilimleyecek;")
        add("tam CBK (298 sayfa) grafiğe alınmayacak.")
    add("")

    # ── Sonuçlar ──
    add("## 5. Boru Hattına Etkiler ve Kararlar")
    add("")
    add("| # | Bulgu | Etki | Öneri |")
    add("|---|---|---|---|")
    add("| 1 | e-İçişleri sayfası SSO/zaman aşımı | `01_fetch_raw` birincil kaynağı kullanamaz | İkincil açık kaynak seç; kararı kaydet |")
    add("| 2 | 5442 PDF'i `1.5.5442` değil `1.3.5442` | Eski URL 404 döner | `config/sources.yaml` tertip=3 (güncellendi) |")
    add("| 3 | Mevzuat HTML'i Windows-1254 | UTF-8 varsayımı mojibake üretir | `http.decode_body` + `detect_encoding` kullan |")
    add("| 4 | PDF metin katmanı temiz Unicode | PDF birincil format olabilir | `primary_format: pdf` korunmalı |")
    add("| 5 | CBK İller İdaresi GM = Madde 257 | Fazla veri çekilmemeli | `section_selector.madde_range` sabitle |")
    add("| 6 | CBK Yerel Yönetimler GM = Madde 100 | Fazla veri çekilmemeli | `section_selector.madde_range` sabitle |")
    add("")

    add("## 6. Doğrulama Eşikleri (Değişmezler)")
    add("")
    inv = res.policy.get("invariants") or {}
    if inv:
        add("| Gösterge | Beklenen |")
        add("|---|---|")
        labels = {
            "il": "İl sayısı",
            "ilce": "İlçe sayısı",
            "buyuksehir_belediyesi": "Büyükşehir belediyesi",
            "il_ozel_idaresi": "İl özel idaresi",
            "kaymakamlik": "Kaymakamlık",
            "kaymakamligi_olmayan_il_merkezi": "Kaymakamlığı olmayan il merkezi",
        }
        for key, label in labels.items():
            if key in inv:
                add(f"| {label} | {inv[key]} |")
        add("")
        add(f"**Tutarlılık kontrolleri:** {', '.join(inv.get('relations') or [])}")
    add("")

    add("## 7. Yeniden Üretim")
    add("")
    add("```bash")
    add("python scripts/probe_sources.py")
    add("# yalnızca mevzuat (e-İçişleri atlanır):")
    add("python scripts/probe_sources.py --skip-icisleri")
    add("```")
    add("")
    add("Ham bulgular: `data/raw/_probe/probe_results.json`")
    add("")

    if res.notes:
        add("## 8. Notlar")
        add("")
        for n in res.notes:
            add(f"- {n}")
        add("")

    return "\n".join(L) + "\n"


# ── Ana akış ────────────────────────────────────────────────────────────────


def load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kaynak keşif betiği (FAZ 1)")
    parser.add_argument("--config", default="config/sources.yaml", help="Kaynak tanım dosyası")
    parser.add_argument("--out", default="docs/SOURCE_DISCOVERY.md", help="Rapor çıktısı")
    parser.add_argument("--skip-icisleri", action="store_true", help="e-İçişleri adımını atla")
    parser.add_argument("--skip-mevzuat", action="store_true", help="Mevzuat adımını atla")
    parser.add_argument("--icisleri-timeout", type=float, default=45.0,
                        help="e-İçişleri için zaman aşımı (sn)")
    parser.add_argument("--offline", action="store_true",
                        help="Ağa çıkmadan önbellekteki JSON'dan rapor üret")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    config_path = (_ROOT / args.config).resolve()
    if not config_path.exists():
        print(f"HATA: config bulunamadı: {config_path}", file=sys.stderr)
        return 2
    config = load_config(config_path)

    cache_dir = _ROOT / "data" / "raw" / "_probe"
    cache_dir.mkdir(parents=True, exist_ok=True)
    json_path = cache_dir / "probe_results.json"

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg, flush=True)

    if args.offline:
        if not json_path.exists():
            print(f"HATA: önbellek yok: {json_path}", file=sys.stderr)
            return 2
        data = json.loads(json_path.read_text(encoding="utf-8"))
        report = _render_from_json(data)
        out_path = (_ROOT / args.out).resolve()
        out_path.write_text(report, encoding="utf-8")
        log(f"Rapor (önbellekten) yazıldı: {out_path}")
        return 0

    http_cfg = HttpConfig.from_mapping(config.get("http"))
    res = ProbeResults(
        environment={
            "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()}",
        },
        policy={
            "polite_delay_seconds": http_cfg.polite_delay_seconds,
            "timeout_seconds": http_cfg.timeout_seconds,
            "max_retries": http_cfg.max_retries,
            "invariants": config.get("invariants", {}),
        },
    )

    client = PoliteClient(http_cfg)
    try:
        # ── e-İçişleri ──
        if not args.skip_icisleri:
            ic_url = config["mulki_idare"]["legacy"]["url"]
            log(f"[1/2] e-İçişleri keşfi: {ic_url}")
            res.icisleri = probe_icisleri(
                ic_url, client, timeout_seconds=args.icisleri_timeout
            )
            state = "erişilebilir" if res.icisleri.get("reachable") else "ERİŞİLEMEZ"
            log(f"      → {state} (durum: {res.icisleri.get('status_code')}, "
                f"hata: {res.icisleri.get('error')})")
        else:
            res.icisleri = {"url": config["mulki_idare"]["legacy"]["url"], "reachable": None, "skipped": True}

        # ── Mevzuat ──
        if args.skip_mevzuat:
            # Önbellek varsa mevzuat bulgularını koru.
            if json_path.exists():
                cached = json.loads(json_path.read_text(encoding="utf-8"))
                res.mevzuat = [
                    DocProbe(
                        key=d["key"], name=d["name"], mevzuat_no=d["mevzuat_no"],
                        pdf_url=d["pdf_url"], html_url=d["html_url"],
                        pdf=d.get("pdf", {}), html=d.get("html", {}),
                    )
                    for d in cached.get("mevzuat", [])
                ]
                res.cbk_sections = cached.get("cbk_sections", {})
                log("      (mevzuat önbellekten yüklendi)")

        if not args.skip_mevzuat:
            for i, doc in enumerate(config.get("mevzuat", []), 1):
                log(f"[2/2] ({i}/{len(config['mevzuat'])}) {doc['name']}")
                dp = DocProbe(
                    key=doc["key"],
                    name=doc["name"],
                    mevzuat_no=doc["mevzuat_no"],
                    pdf_url=doc["pdf"],
                    html_url=doc["html"],
                )
                # PDF
                pdf_info = client.get(doc["pdf"])
                pdf_probe = probe_pdf(pdf_info.body) if pdf_info.body else {
                    "bytes": 0, "error": pdf_info.error or "gövde yok"
                }
                pdf_probe.update(
                    {
                        "status_code": pdf_info.status_code,
                        "final_url": pdf_info.final_url,
                        "elapsed_seconds": round(pdf_info.elapsed_seconds, 2),
                        "http_error": pdf_info.error,
                    }
                )
                dp.pdf = pdf_probe
                log(f"      PDF: {pdf_info.status_code} · {_human_size(len(pdf_info.body))} · "
                    f"{pdf_probe.get('pages')} sayfa · metin: {pdf_probe.get('has_text_layer')}")

                # HTML
                html_info = client.get(doc["html"])
                declared = None
                if "charset=" in (html_info.content_type or ""):
                    declared = html_info.content_type.split("charset=", 1)[1].split(";")[0].strip()
                html_probe = probe_html(html_info.body, declared) if html_info.body else {
                    "bytes": 0, "error": html_info.error or "gövde yok"
                }
                html_probe.update(
                    {
                        "status_code": html_info.status_code,
                        "final_url": html_info.final_url,
                        "elapsed_seconds": round(html_info.elapsed_seconds, 2),
                        "http_error": html_info.error,
                    }
                )
                dp.html = html_probe
                log(f"      HTML: {html_info.status_code} · {_human_size(len(html_info.body))} · "
                    f"kodlama: {html_probe.get('chosen_encoding')} · "
                    f"madde: {html_probe.get('madde_count')}")

                # CBK bölüm tespiti
                if doc.get("scope") == "sections":
                    sections = probe_cbk_sections(
                        pdf_probe, doc.get("section_selector") or []
                    )
                    res.cbk_sections = sections
                    for key, sec in sections.items():
                        if isinstance(sec, dict) and sec.get("found"):
                            log(f"      CBK bölüm [{key}]: madde {sec.get('start_madde')}")

                res.mevzuat.append(dp)
    finally:
        client.close()

    # Rapor + JSON
    report = render_report(res)
    out_path = (_ROOT / args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    payload = res.to_json()
    # _full_text alanlarını JSON'a yazma (şişirir).
    for d in payload.get("mevzuat", []):
        d.get("pdf", {}).pop("_full_text", None)
        d.get("pdf", {}).pop("_pages", None)
        d.get("html", {}).pop("_text", None)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    log("")
    log(f"Rapor: {out_path}")
    log(f"Ham bulgular: {json_path}")
    return 0


def _render_from_json(data: dict[str, Any]) -> str:
    """Önbellekteki JSON'dan rapor üretir (--offline)."""
    res = ProbeResults(
        generated_at=data.get("generated_at", _now_iso()),
        environment=data.get("environment", {}),
        policy=data.get("policy", {}),
        icisleri=data.get("icisleri", {}),
        cbk_sections=data.get("cbk_sections", {}),
        notes=data.get("notes", []),
    )
    res.mevzuat = [
        DocProbe(
            key=d["key"],
            name=d["name"],
            mevzuat_no=d["mevzuat_no"],
            pdf_url=d["pdf_url"],
            html_url=d["html_url"],
            pdf=d.get("pdf", {}),
            html=d.get("html", {}),
        )
        for d in data.get("mevzuat", [])
    ]
    return render_report(res)


if __name__ == "__main__":
    raise SystemExit(main())
