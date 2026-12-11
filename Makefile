# ─────────────────────────────────────────────────────────────────────────────
# turkiye-mulki-idare-dataset — 5 aşamalı deterministik boru hattı
#  01_fetch_raw → 02_parse → 03_graphify → 04_graph_to_qa → 05_build_master_qa
# ─────────────────────────────────────────────────────────────────────────────

VENV      ?= .venv
PYTHON    ?= python
ARGS      ?=
CONFIG    ?= config/sources.yaml

ifeq ($(OS),Windows_NT)
VENV_PY   := $(VENV)/Scripts/python.exe
VENV_PIP  := $(VENV)/Scripts/pip.exe
else
VENV_PY   := $(VENV)/bin/python
VENV_PIP  := $(VENV)/bin/pip
endif

.DEFAULT_GOAL := help
.PHONY: help setup install test lint fmt probe fetch parse graphify qa master all clean clean-data tree

help: ## Bu yardım metnini gösterir
	@echo "turkiye-mulki-idare-dataset"
	@echo ""
	@echo "Kullanim: make <hedef> [ARGS='...']"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup: ## Sanal ortamı oluşturur ve bağımlılıkları kurar
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install --upgrade pip
	$(VENV_PIP) install -e ".[dev]"

install: ## Mevcut sanal ortama bağımlılıkları kurar
	$(VENV_PIP) install -e ".[dev]"

test: ## Birim testlerini çalıştırır
	$(VENV_PY) -m pytest

lint: ## Ruff ile statik analiz
	$(VENV_PY) -m ruff check src scripts tests

fmt: ## Ruff ile biçimlendirme
	$(VENV_PY) -m ruff format src scripts tests

probe: ## Kaynak keşif betiğini çalıştırır ve docs/SOURCE_DISCOVERY.md üretir
	$(VENV_PY) scripts/probe_sources.py --config $(CONFIG) $(ARGS)

fetch: ## 01 — Ham kaynakları indirir ve SHA-256 manifest yazar
	$(VENV_PY) src/pipeline/01_fetch_raw.py --config $(CONFIG) $(ARGS)

parse: ## 02 — Ham kaynakları ayrıştırır ve invariantları doğrular
	$(VENV_PY) src/pipeline/02_parse.py --config $(CONFIG) $(ARGS)

verify: ## 02 — Dosya yazmadan invariant doğrulaması
	$(VENV_PY) src/pipeline/02_parse.py --config $(CONFIG) --check-only $(ARGS)

manifest: ## Ham kaynak manifestini gösterir
	$(VENV_PY) -c "import json;d=json.load(open('data/raw/manifest.json',encoding='utf-8'));[print(f\"{s['key']:22} {s['status_code']} {s.get('bytes',0):>9} {s.get('sha256','')[:12]}\") for s in d['sources']]"

graphify: ## 03 — Bilgi grafiğini üretir ve değişmezleri doğrular
	$(VENV_PY) src/pipeline/03_graphify.py --config $(CONFIG) $(ARGS)

verify-graph: ## 03 — Grafiği dosya yazmadan doğrular
	$(VENV_PY) src/pipeline/03_graphify.py --config $(CONFIG) --check-only $(ARGS)

graph-stats: ## Grafik istatistik özetini gösterir
	$(VENV_PY) -c "import json;s=json.load(open('data/graph/graph_stats.json',encoding='utf-8'));print(json.dumps({k:s[k] for k in ('node_count','edge_count','nodes_by_type','edges_by_type','belediye_by_turu','atif','connectivity')},ensure_ascii=False,indent=2))"

qa: ## 04 — Grafikten QA çiftleri üretir
	$(VENV_PY) src/pipeline/04_graph_to_qa.py $(ARGS)

master: ## 05 — Nihai master QA setini derler
	$(VENV_PY) src/pipeline/05_build_master_qa.py $(ARGS)

all: ## Tüm boru hattını uçtan uca çalıştırır (01 → 05)
	$(VENV_PY) scripts/run_pipeline.py $(ARGS)

verify-all: ## Uçtan uca çalıştırır ve determinizmi SHA-256 ile doğrular
	$(VENV_PY) scripts/run_pipeline.py --verify-determinism $(ARGS)

test-all: ## Tüm test paketini ayrıntılı çalıştırır
	$(VENV_PY) -m pytest -o addopts="" -q $(ARGS)

publish-dry: ## HF yükleme planını gösterir (REPO_ID=... gerekir)
	$(VENV_PY) scripts/publish_hf.py --repo-id $(REPO_ID) --dry-run

publish: ## Veri setini Hugging Face'e yükler (REPO_ID=... gerekir)
	$(VENV_PY) scripts/publish_hf.py --repo-id $(REPO_ID) $(ARGS)

clean: ## Derleme/test artıklarını temizler (veriye dokunmaz)
	$(VENV_PY) -c "import shutil,pathlib;[shutil.rmtree(p,ignore_errors=True) for p in map(pathlib.Path,['build','dist','.pytest_cache','.ruff_cache','.coverage','src/__pycache__','tests/__pycache__'])]"

clean-data: ## Üretilmiş veriyi siler (data/raw, parsed, graph, qa)
	$(VENV_PY) -c "import shutil,pathlib;[shutil.rmtree(p,ignore_errors=True) for p in map(pathlib.Path,['data/raw','data/parsed','data/graph','data/qa'])]"

tree: ## Proje ağacını gösterir
	$(VENV_PY) -c "import pathlib;[print(p) for p in sorted(pathlib.Path('.').rglob('*')) if '.venv' not in p.parts and '__pycache__' not in p.parts]"
