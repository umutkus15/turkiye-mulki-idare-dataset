"""Yayın/sürüm kontrolü sözleşmesi testleri.

Kapsam:
* Kod (Apache-2.0) ve veri (CC-BY-4.0) lisans dosyaları mevcut ve tutarlı.
* `pyproject.toml` `publish` ekstrası `huggingface_hub` içerir.
* `scripts/publish_hf.py` beklenen dosya listesini yükler ve dry-run çalışır.
* `.gitignore` yayınlanacak `data/graph/` ve `data/qa/` dosyalarını izler;
  geçici önbellekleri dışlar.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Yayınlanması gereken dosyalar (depo içi yol).
PUBLISHED = (
    "data/qa/train.jsonl",
    "data/qa/validation.jsonl",
    "data/qa/test.jsonl",
    "data/qa/master_qa.jsonl",
    "data/graph/nodes.jsonl",
    "data/graph/edges.jsonl",
    "data/graph/graph.graphml",
    "data/graph/graph_stats.json",
)

# İzlenmemesi gereken yollar.
IGNORED = (
    "src/__pycache__/x.pyc",
    ".pytest_cache/README.md",
    ".venv/pyvenv.cfg",
    "data/raw/_probe/probe_results.json",
)


# ── Lisanslar ──────────────────────────────────────────────────────────────


class TestLicenses:
    def test_code_license_is_apache(self) -> None:
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        assert "Apache License" in text
        assert "Version 2.0" in text
        assert "http://www.apache.org/licenses/LICENSE-2.0" in text

    def test_data_license_is_cc_by(self) -> None:
        text = (ROOT / "LICENSE-DATA").read_text(encoding="utf-8")
        assert "CC BY 4.0" in text
        assert "creativecommons.org/licenses/by/4.0" in text

    def test_data_license_scopes_outputs(self) -> None:
        text = (ROOT / "LICENSE-DATA").read_text(encoding="utf-8")
        for path in ("data/graph/", "data/qa/"):
            assert path in text, path

    def test_data_license_excludes_source_law_text(self) -> None:
        text = (ROOT / "LICENSE-DATA").read_text(encoding="utf-8")
        assert "kamu kurumlar" in text.lower()
        assert "LICENSE" in text

    def test_pyproject_license(self) -> None:
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert data["project"]["license"]["text"] == "Apache-2.0"

    def test_readme_mentions_both(self) -> None:
        body = (ROOT / "README.md").read_text(encoding="utf-8")
        assert "CC BY 4.0" in body
        assert "Apache-2.0" in body


# ── Yayın bağımlılığı ve betiği ────────────────────────────────────────────


class TestPublishScript:
    def test_pyproject_publush_extra(self) -> None:
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = data["project"]["optional-dependencies"]
        assert "publish" in extras
        assert any("huggingface" in dep for dep in extras["publish"])

    def test_script_exists(self) -> None:
        assert (ROOT / "scripts" / "publish_hf.py").exists()

    def test_script_lists_expected_files(self) -> None:
        source = (ROOT / "scripts" / "publish_hf.py").read_text(encoding="utf-8")
        for rel in PUBLISHED + ("README.md", "LICENSE-DATA"):
            assert rel in source, rel

    def test_dry_run(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "publish_hf.py"),
                "--repo-id",
                "ornek/test-dataset",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
        )
        assert result.returncode == 0, result.stderr
        assert "dry-run" in result.stdout
        assert "data/qa/train.jsonl" in result.stdout
        assert "data/graph/nodes.jsonl" in result.stdout

    def test_requires_repo_id(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "publish_hf.py"), "--dry-run"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
        )
        assert result.returncode != 0


# ── .gitignore sözleşmesi ──────────────────────────────────────────────────


class TestGitignore:
    @pytest.fixture(scope="class")
    def patterns(self) -> list[str]:
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    def test_published_dirs_not_ignored(self, patterns: list[str]) -> None:
        for pat in patterns:
            normalized = pat.rstrip("/")
            assert normalized not in ("data/qa", "data/graph"), f"Yayın dizini dışlanmış: {pat}"
            assert not normalized.startswith("data/qa/"), pat
            assert not normalized.startswith("data/graph/"), pat

    @pytest.mark.parametrize(
        "pattern",
        ["__pycache__/", ".pytest_cache/", ".venv/", "data/raw/_probe/"],
    )
    def test_cache_patterns_present(self, patterns: list[str], pattern: str) -> None:
        assert pattern in patterns, pattern

    def test_published_files_exist_and_nonempty(self) -> None:
        for rel in PUBLISHED:
            path = ROOT / rel
            assert path.exists(), rel
            assert path.stat().st_size > 0, rel

    def test_published_files_are_lf_only(self) -> None:
        """Yayınlanan dosyalar platformdan bağımsız LF olmalı (SHA-256 determinizmi)."""
        crlf_files = []
        for rel in PUBLISHED + ("data/qa/qa.jsonl", "data/qa/qa_generation_stats.json"):
            data = (ROOT / rel).read_bytes()
            if b"\r\n" in data:
                crlf_files.append(rel)
        assert crlf_files == [], f"CRLF içeren dosyalar: {crlf_files}"

    @pytest.mark.skipif(
        subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=ROOT,
            capture_output=True,
        ).returncode
        != 0,
        reason="git deposu değil",
    )
    def test_published_files_not_ignored_by_git(self) -> None:
        for rel in PUBLISHED:
            result = subprocess.run(
                ["git", "check-ignore", "-q", rel],
                cwd=ROOT,
                capture_output=True,
            )
            assert result.returncode != 0, f"git bu dosyayı yok sayıyor: {rel}"

    @pytest.mark.skipif(
        subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=ROOT,
            capture_output=True,
        ).returncode
        != 0,
        reason="git deposu değil",
    )
    def test_caches_ignored_by_git(self) -> None:
        for rel in IGNORED:
            result = subprocess.run(
                ["git", "check-ignore", "-q", rel],
                cwd=ROOT,
                capture_output=True,
            )
            assert result.returncode == 0, f"önbellek izleniyor: {rel}"
