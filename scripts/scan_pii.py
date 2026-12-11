"""Yayın öncesi kişisel veri / sır taraması (bağlam duyarlı).

JSONL/JSON dosyalarını **alan bazında** tarar; kimlik/hash alanları ve
resmî kurumsal web adresleri yanlış pozitif üretmemesi için dışlanır.

Denetlenen alanlar:
  * QA: ``question``, ``answer``
  * Graf düğümleri: ``ad``, ``metin``, ``bent[].metin``
  * Manifest: yalnızca ``url`` alanları

Hariç tutulan alanlar: ``id``, ``sha256``, ``content_hash``, ``icerik_hash``,
``website`` (TBB'nin resmî kurum adresleri; kişisel veri değil).

Kullanım:
    python scripts/scan_pii.py
    python scripts/scan_pii.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_FILES = (
    "data/graph/nodes.jsonl",
    "data/graph/edges.jsonl",
    "data/graph/graph_stats.json",
    "data/qa/qa.jsonl",
    "data/qa/master_qa.jsonl",
    "data/qa/train.jsonl",
    "data/qa/validation.jsonl",
    "data/qa/test.jsonl",
    "data/qa/qa_stats.json",
    "data/qa/qa_generation_stats.json",
    "data/raw/manifest.json",
)

# Taranacak metin alanları (diğer alanlar atlanır).
TEXT_FIELDS = frozenset({"question", "answer", "ad", "metin", "name", "text", "url"})
# İç içe geçmiş yapılarda taranacak anahtarlar.
NESTED_KEYS = frozenset({"bent"})

PATTERNS = (
    ("e-posta", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "E-posta adresi"),
    (
        "telefon_TR",
        re.compile(r"(?<![\d.])(?:\+90[\s\-]?)?0?5\d{2}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?![\d.])"),
        "TR cep telefonu",
    ),
    (
        "telefon_sabit",
        re.compile(r"(?<![\d.])0?[2-4]\d{2}[\s\-]\d{3}[\s\-]\d{2}[\s\-]\d{2}(?![\d.])"),
        "TR sabit hat",
    ),
    ("tc_kimlik", re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)"), "11 haneli TC kimlik benzeri sayı"),
    ("hf_token", re.compile(r"hf_[A-Za-z0-9]{20,}"), "Hugging Face token"),
    ("gh_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token"),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}"), "OpenAI benzeri anahtar"),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{16}"), "AWS erişim anahtarı"),
    (
        "generic_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"
        ),
        "Sır anahtarı ataması",
    ),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"), "Özel anahtar"),
)

# Resmî kurum alan adları: e-posta/IP eşleşmelerinde masum sayılır.
OFFICIAL_DOMAINS = (
    "bel.tr",
    "gov.tr",
    "mevzuat.gov.tr",
    "tbb.gov.tr",
    "icisleri.gov.tr",
    "tuik.gov.tr",
    "nvi.gov.tr",
    "csb.gov.tr",
    "w3id.org",
    "creativecommons.org",
    "apache.org",
    "huggingface.co",
    "github.com",
)

# Kanun metinlerinde geçen masum bağlamlar.
LEGAL_CONTEXT = ("madde", "sayılı", "tarihli", "resmî gazete", "resmi gazete", "rg-", "kanun")


def _is_official(text: str) -> bool:
    low = text.lower()
    return any(d in low for d in OFFICIAL_DOMAINS)


def _iter_texts(record: dict):
    """Bir kayıttan taranacak (alan, metin) çiftlerini üretir."""
    for key, value in record.items():
        if key in TEXT_FIELDS and isinstance(value, str):
            yield key, value
        elif key in NESTED_KEYS and isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict) and isinstance(item.get("metin"), str):
                    yield f"{key}[{i}].metin", item["metin"]
        elif key == "sources" and isinstance(value, list):
            # manifest.json
            for i, item in enumerate(value):
                if isinstance(item, dict) and isinstance(item.get("url"), str):
                    yield f"sources[{i}].url", item["url"]


def scan_record(record: dict, file_rel: str, line_no: int) -> list[dict]:
    findings: list[dict] = []
    for field, text in _iter_texts(record):
        for name, pattern, desc in PATTERNS:
            for m in pattern.finditer(text):
                value = m.group(0)
                # Resmî kurum adresleri (e-posta/IP) kişisel veri değildir.
                if name in {"e-posta", "ipv4"} and _is_official(text):
                    continue
                if name == "tc_kimlik":
                    ctx = text[max(0, m.start() - 40) : m.end() + 40].lower()
                    if any(k in ctx for k in LEGAL_CONTEXT):
                        continue
                    # Harf/rakam karışık kimliklerde (hash) yakalanmaz; yalnızca
                    # ayrık 11 haneli sayı gerçek risk sayılır.
                findings.append(
                    {
                        "file": file_rel,
                        "line": line_no,
                        "field": field,
                        "type": name,
                        "desc": desc,
                        "match": value[:60],
                        "context": text.strip()[:140],
                    }
                )
    return findings


def scan_file(path: Path, rel: str) -> list[dict]:
    findings: list[dict] = []
    if path.suffix in {".jsonl"}:
        for lineno, line in enumerate(path.open(encoding="utf-8-sig"), 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                findings.extend(scan_record(record, rel, lineno))
    elif path.suffix == ".json":
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(record, dict):
            findings.extend(scan_record(record, rel, 1))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kişisel veri / sır taraması")
    parser.add_argument("--files", nargs="*", help="Taranacak dosyalar")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    files = args.files or list(DEFAULT_FILES)
    findings: list[dict] = []
    missing: list[str] = []

    for rel in files:
        path = ROOT / rel
        if not path.exists():
            missing.append(rel)
            continue
        found = scan_file(path, rel)
        findings.extend(found)
        if not args.json:
            if found:
                print(f"  {len(found):>3} BULGU  {rel}")
            else:
                print(f"  {'TEMİZ':<8} {rel}")

    if missing:
        print("Eksik dosyalar: " + ", ".join(missing), file=sys.stderr)

    if args.json:
        print(json.dumps({"findings": findings, "missing": missing}, ensure_ascii=False, indent=2))
    elif findings:
        print("\nBulgular:")
        for f in findings:
            print(f"  {f['file']}:{f['line']} [{f['field']}] {f['desc']}: {f['match']}")
    else:
        print("\n✓ Kişisel veri / sır bulgusu yok.")

    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
