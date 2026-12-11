"""Boru hattı ortak yardımcıları: yapılandırma, yollar, JSON ve manifest.

Tüm aşamalar (01..05) bu modülü kullanır; böylece yol, kodlama ve
zaman damgası davranışı tek yerden yönetilir.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "ROOT",
    "load_config",
    "resolve_path",
    "ensure_dir",
    "now_iso",
    "write_json",
    "read_json",
    "sha256_bytes",
    "sha256_file",
    "file_record",
    "iter_source_files",
    "setup_stdio",
]


ROOT = Path(__file__).resolve().parents[2]

# Türkçe karakterlerin Windows konsolunda bozulmaması için.
def setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, OSError):  # pragma: no cover
            pass
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")


def load_config(path: str | Path = "config/sources.yaml") -> dict[str, Any]:
    """YAML yapılandırmasını yükler (UTF-8)."""
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    with p.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Geçersiz yapılandırma: {p}")
    return data


def resolve_path(relative: str | Path) -> Path:
    """Proje köküne göre yolu çözer (mutlak yollar korunur)."""
    p = Path(relative)
    return p if p.is_absolute() else ROOT / p


def ensure_dir(path: str | Path) -> Path:
    p = resolve_path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def now_iso() -> str:
    """Yerel saat diliminde ISO-8601 zaman damgası."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def write_json(path: str | Path, payload: Any, *, indent: int = 2) -> Path:
    """JSON'u deterministik biçimde yazar (anahtarlar sıralı, UTF-8)."""
    p = resolve_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=indent, sort_keys=False)
    p.write_text(text + "\n", encoding="utf-8", newline="\n")
    return p


def read_json(path: str | Path) -> Any:
    p = resolve_path(path)
    return json.loads(p.read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, *, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with resolve_path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def file_record(path: str | Path) -> dict[str, Any]:
    """Bir dosyanın manifest kaydı (göreli yol, boyut, sha256)."""
    p = resolve_path(path)
    return {
        "path": p.relative_to(ROOT).as_posix(),
        "bytes": p.stat().st_size,
        "sha256": sha256_file(p),
    }


def iter_source_files(raw_dir: str | Path | None = None) -> list[Path]:
    """`data/raw` altındaki indirilmiş kaynak dosyalarını listeler."""
    base = resolve_path(raw_dir or "data/raw")
    if not base.exists():
        return []
    return sorted(
        p for p in base.rglob("*") if p.is_file() and p.name != "manifest.json"
        and not p.name.startswith(".")
    )
