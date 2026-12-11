"""Dokümantasyon ve Makefile sözleşmesi testleri.

Hugging Face veri kartı ön bilgisinin geçerliliğini ve `make all` hedefinin
01 → 05 zincirini gerçekten çalıştırdığını garanti eder.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
QA_README = ROOT / "data" / "qa" / "README.md"
MAKEFILE = ROOT / "Makefile"


# ── README / HF veri kartı ─────────────────────────────────────────────────


def _front_matter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---"), f"{path.name}: YAML ön bilgisi yok"
    _, front, _body = text.split("---", 2)
    return yaml.safe_load(front)


class TestHuggingFaceCard:
    @pytest.fixture(scope="class")
    def meta(self) -> dict:
        return _front_matter(README)

    def test_language(self, meta: dict) -> None:
        assert meta["language"] == ["tr"]

    def test_data_license(self, meta: dict) -> None:
        assert meta["license"] == "cc-by-4.0"
        assert "creativecommons.org/licenses/by/4.0" in meta["license_link"]

    def test_code_license_documented(self) -> None:
        body = README.read_text(encoding="utf-8")
        assert "Apache-2.0" in body

    def test_tasks(self, meta: dict) -> None:
        assert "question-answering" in meta["task_categories"]

    def test_splits_declared(self, meta: dict) -> None:
        files = meta["configs"][0]["data_files"]
        assert [f["split"] for f in files] == ["train", "validation", "test"]
        for entry in files:
            assert (ROOT / entry["path"]).exists(), entry["path"]

    def test_pipeline_documented(self) -> None:
        body = README.read_text(encoding="utf-8")
        for stage in (
            "01_fetch_raw",
            "02_parse",
            "03_graphify",
            "04_graph_to_qa",
            "05_build_master_qa",
        ):
            assert stage in body

    def test_exact_counts_documented(self) -> None:
        body = README.read_text(encoding="utf-8")
        for token in ("3.383", "7.542", "6.574", "5.258", "658", "1003", "922", "973"):
            assert token in body, token

    def test_official_sources_attributed(self) -> None:
        body = README.read_text(encoding="utf-8")
        assert "tbb.gov.tr" in body
        assert "mevzuat.gov.tr" in body

    def test_qa_card_consistent(self, meta: dict) -> None:
        qa_meta = _front_matter(QA_README)
        assert qa_meta["license"] == meta["license"]
        assert qa_meta["language"] == meta["language"]

    def test_qa_card_splits_exist(self) -> None:
        qa_meta = _front_matter(QA_README)
        for entry in qa_meta["configs"][0]["data_files"]:
            assert (ROOT / "data" / "qa" / Path(entry["path"]).name).exists()


# ── Makefile ───────────────────────────────────────────────────────────────


class TestMakefile:
    @pytest.fixture(scope="class")
    def parsed(self) -> dict[str, list[str]]:
        targets: dict[str, list[str]] = {}
        current: str | None = None
        for line in MAKEFILE.read_text(encoding="utf-8").split("\n"):
            if line.startswith("\t"):
                if current:
                    targets[current].append(line.strip())
                continue
            m = re.match(r"^([A-Za-z0-9_.-]+):", line)
            if m:
                current = m.group(1)
                targets.setdefault(current, [])
        return targets

    def test_required_targets(self, parsed: dict) -> None:
        for target in ("setup", "test", "fetch", "parse", "graphify", "qa", "master", "all"):
            assert target in parsed, target

    def test_every_target_has_recipe(self, parsed: dict) -> None:
        empty = [t for t, r in parsed.items() if not r and t not in ("all", ".PHONY")]
        assert empty == []

    def test_recipes_use_tabs(self) -> None:
        """Make reçeteleri gerçek sekme ile başlamalı."""
        for line in MAKEFILE.read_text(encoding="utf-8").split("\n"):
            if line.startswith("    $("):
                pytest.fail(f"Boşlukla girintilenmiş reçete: {line!r}")

    def test_all_runs_full_pipeline(self, parsed: dict) -> None:
        recipe = " ".join(parsed["all"])
        assert "scripts/run_pipeline.py" in recipe

    def test_runner_covers_all_stages(self) -> None:
        runner = (ROOT / "scripts" / "run_pipeline.py").read_text(encoding="utf-8")
        stages = ("01_fetch_raw", "02_parse", "03_graphify", "04_graph_to_qa", "05_build_master_qa")
        for stage in stages:
            assert stage in runner, stage
        assert "--verify-determinism" in runner

    def test_qa_targets_do_not_pass_unsupported_config(self, parsed: dict) -> None:
        """04/05 betikleri --config kabul etmez; Makefile geçirmemeli."""
        for target in ("qa", "master"):
            assert "--config" not in " ".join(parsed[target]), target


class TestStageCli:
    """Tüm aşama betikleri ortak `--quiet` bayrağını desteklemeli."""

    STAGES = (
        "01_fetch_raw",
        "02_parse",
        "03_graphify",
        "04_graph_to_qa",
        "05_build_master_qa",
    )

    @pytest.mark.parametrize("stage", STAGES)
    def test_quiet_flag_supported(self, stage: str) -> None:
        source = (ROOT / "src" / "pipeline" / f"{stage}.py").read_text(encoding="utf-8")
        assert '"--quiet"' in source, stage

    @pytest.mark.parametrize("stage", STAGES)
    def test_script_runs_quiet(self, stage: str) -> None:
        """--help ile bayrağın gerçekten kayıtlı olduğunu doğrula."""
        import subprocess
        import sys

        result = subprocess.run(
            [sys.executable, str(ROOT / "src" / "pipeline" / f"{stage}.py"), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
        )
        assert result.returncode == 0, result.stderr
        assert "--quiet" in result.stdout
