"""Nazik (rate-limited) HTTP istemcisi — tüm aşamalarda ortak kullanılır.

Özellikler
----------
* İstekler arası zorunlu bekleme (varsayılan 1.5 sn) — sunucuyu yormaz.
* Tekrar deneme (retry) + üstel geri çekilme (exponential backoff).
* UTF-8 / Windows-1254 kodlama tespiti ve doğru çözümleme.
* Yönlendirme zincirinin kaydı (SSO/gate tespiti için kritik).
* Boyut sınırı ve zaman aşımı.
* Deterministik ``User-Agent`` ve ``Accept-Language`` başlıkları.

Bu modül **ağ durumunu** değil, **istek politikasını** uygular; böylece
boru hattının farklı aşamaları aynı politikayı paylaşır.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Final

import httpx

__all__ = ["HttpConfig", "ResponseInfo", "PoliteClient", "detect_encoding", "decode_body"]

_DEFAULT_UA: Final[str] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Türkçe sitelerde yaygın kodlamalar; sırayla denenir.
_ENCODING_CANDIDATES: Final[tuple[str, ...]] = ("utf-8", "windows-1254", "iso-8859-9")


@dataclass(slots=True)
class HttpConfig:
    """İstek politikası. ``config/sources.yaml`` → ``http`` bölümünden doldurulur."""

    user_agent: str = _DEFAULT_UA
    polite_delay_seconds: float = 1.5
    timeout_seconds: float = 60.0
    max_retries: int = 3
    backoff_factor: float = 2.0
    encoding: str = "utf-8"
    follow_redirects: bool = True
    accept_language: str = "tr-TR,tr;q=0.9,en;q=0.8"
    max_bytes: int = 25_000_000

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> HttpConfig:
        if not data:
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass(slots=True)
class ResponseInfo:
    """Bir isteğin tam kaydı — keşif raporuna ve loglara yazılır."""

    url: str
    final_url: str = ""
    status_code: int | None = None
    content_type: str = ""
    location: str | None = None
    content_length: int = 0
    elapsed_seconds: float = 0.0
    encoding: str | None = None
    redirect_chain: list[str] = field(default_factory=list)
    error: str | None = None
    body: bytes = b""

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code is not None and 200 <= self.status_code < 300

    @property
    def redirected(self) -> bool:
        return bool(self.redirect_chain) or (self.final_url and self.final_url != self.url)

    def to_dict(self, *, include_body: bool = False) -> dict[str, Any]:
        out = {
            "url": self.url,
            "final_url": self.final_url,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "content_length": self.content_length,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "encoding": self.encoding,
            "redirect_chain": list(self.redirect_chain),
            "error": self.error,
        }
        if include_body:
            out["body"] = self.body
        return out


def detect_encoding(body: bytes, declared: str | None = None) -> str:
    """Gövde için en olası kodlamayı belirler.

    Sıra: konfigürasyon → ``Content-Type`` charset → meta charset →
    sırayla adayların denenmesi. Bozuk çözümleme yerine ilk **hatasız**
    çözümlenen kodlama seçilir.
    """
    if declared:
        declared = declared.strip().lower()
        if declared in _ENCODING_CANDIDATES:
            try:
                body.decode(declared)
                return declared
            except UnicodeDecodeError:
                pass

    head = body[:4096].lower()
    for hint in (b"windows-1254", b"iso-8859-9", b"utf-8"):
        if hint in head:
            enc = hint.decode("ascii")
            try:
                body.decode(enc)
                return enc
            except UnicodeDecodeError:
                continue

    for enc in _ENCODING_CANDIDATES:
        try:
            body.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "utf-8"  # son çare: hatalı baytları değiştir


def decode_body(body: bytes, encoding: str) -> str:
    """Gövdeyi verilen kodlamayla çözer; hatalı baytları ``�`` ile değiştirir."""
    return body.decode(encoding, errors="replace")


class PoliteClient:
    """Senkron, nazik HTTP istemcisi.

    Kullanım::

        cfg = HttpConfig(polite_delay_seconds=1.5)
        with PoliteClient(cfg) as client:
            info = client.get("https://example.com")
            if info.ok:
                text = decode_body(info.body, info.encoding or "utf-8")
    """

    def __init__(self, config: HttpConfig | None = None) -> None:
        self.config = config or HttpConfig()
        self._last_request_at: float = 0.0
        headers = {
            "User-Agent": self.config.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.8,*/*;q=0.7",
            "Accept-Language": self.config.accept_language,
            "Accept-Encoding": "gzip, deflate",
        }
        self._client = httpx.Client(
            headers=headers,
            follow_redirects=self.config.follow_redirects,
            timeout=self.config.timeout_seconds,
        )

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        """Önceki istekten bu yana yeterli süre geçmediyse bekler."""
        if self.config.polite_delay_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_at
        remaining = self.config.polite_delay_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def get(self, url: str, *, stream_limit: bool = True) -> ResponseInfo:
        """Tek bir GET isteği; tüm hatalar ``ResponseInfo.error`` içinde döner."""
        info = ResponseInfo(url=url)
        attempts = max(1, self.config.max_retries)
        last_error: str | None = None

        for attempt in range(attempts):
            self._throttle()
            started = time.monotonic()
            try:
                response = self._client.get(url)
                info.elapsed_seconds = time.monotonic() - started
                info.status_code = response.status_code
                info.final_url = str(response.url)
                info.content_type = response.headers.get("content-type", "")
                info.location = response.headers.get("location")
                info.redirect_chain = [str(u) for u in response.history]
                info.body = response.content
                info.content_length = len(info.body)

                if stream_limit and info.content_length > self.config.max_bytes:
                    info.body = b""
                    info.error = f"boyut sınırı aşıldı: {info.content_length} > {self.config.max_bytes}"

                declared = response.headers.get("content-encoding", "")
                if "charset=" in info.content_type:
                    declared_enc = info.content_type.split("charset=", 1)[1].split(";")[0].strip()
                else:
                    declared_enc = None
                info.encoding = (
                    detect_encoding(info.body, declared_enc) if info.body else None
                )
                if declared and "gzip" in declared:
                    pass  # httpx gzip'i kendisi açar

                if 200 <= response.status_code < 300:
                    info.error = None
                    return info

                last_error = f"HTTP {response.status_code}"
                # 4xx kalıcıdır; yeniden denemek anlamsız.
                if 400 <= response.status_code < 500:
                    info.error = last_error
                    return info
            except (httpx.HTTPError, OSError) as exc:
                info.elapsed_seconds = time.monotonic() - started
                last_error = f"{type(exc).__name__}: {exc}"
                info.error = last_error

            if attempt < attempts - 1 and self.config.backoff_factor > 0:
                time.sleep(self.config.backoff_factor ** attempt)

        info.error = last_error
        return info
