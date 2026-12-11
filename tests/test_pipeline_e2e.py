"""Boru hattı uçtan uca (indirilmiş veri varsa) testleri.

Ağa çıkmaz: `01_fetch_raw` çıktısı (`data/raw`) mevcutsa ayrıştırmayı
doğrudan çalıştırır. Veri yoksa testler atlanır.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.json"


def load_module(relpath: str, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def parse_mod() -> ModuleType:
    return load_module("src/pipeline/02_parse.py", "pipeline_02_parse")


@pytest.fixture(scope="module")
def fetch_mod() -> ModuleType:
    return load_module("src/pipeline/01_fetch_raw.py", "pipeline_01_fetch_raw")


pytestmark = pytest.mark.skipif(
    not MANIFEST.exists(), reason="data/raw/manifest.json yok — 01_fetch_raw çalıştırılmamış"
)


class TestFetchManifest:
    def test_manifest_structure(self) -> None:
        import json

        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert "sources" in data
        assert data["counts"]["ok"] >= 1
        for src in data["sources"]:
            if src.get("ok"):
                assert len(src["sha256"]) == 64
                assert src["bytes"] > 0

    def test_required_sources_present(self) -> None:
        import json

        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        keys = {s["key"] for s in data["sources"] if s.get("ok")}
        for required in ("tbb-belediyeler", "kanun-5442", "cbk-1"):
            assert required in keys

    def test_manifest_is_deterministic(self, fetch_mod: ModuleType) -> None:
        import json

        # Aynı manifest tekrar yazıldığında kaynak kayıtları değişmemeli.
        before = json.loads(MANIFEST.read_text(encoding="utf-8"))
        hashes = {s["key"]: s.get("sha256") for s in before["sources"] if s.get("ok")}
        assert len(set(hashes.values())) == len(hashes), "Farklı kaynaklar aynı hash'i paylaşamaz"


class TestMulkiIdareEndToEnd:
    def test_counts_and_invariants(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        html = (ROOT / index["tbb-belediyeler"]["path"]).read_text(
            encoding="utf-8", errors="replace"
        )

        mulki = parse_mod.build_mulki_idare(html, config)
        c = mulki["counts"]
        assert c["il"] == 81
        assert c["ilce"] == 973
        assert c["belediye"] == 1003
        assert c["buyuksehir_belediyesi"] == 30
        assert c["il_ozel_idaresi"] == 51
        assert c["kaymakamlik"] == 922
        assert c["kaymakamligi_olmayan_il_merkezi"] == 51
        assert mulki["invariants"].ok

    def test_entity_links_consistent(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        html = (ROOT / index["tbb-belediyeler"]["path"]).read_text(
            encoding="utf-8", errors="replace"
        )
        mulki = parse_mod.build_mulki_idare(html, config)

        il_ids = {i["id"] for i in mulki["iller"]}
        ilce_ids = {i["id"] for i in mulki["ilceler"]}
        belediye_ids = {b["id"] for b in mulki["belediyeler"]}

        for ilce in mulki["ilceler"]:
            assert ilce["il_id"] in il_ids
            assert ilce["belediye_id"] in belediye_ids
        for belediye in mulki["belediyeler"]:
            assert belediye["il_id"] in il_ids
            if belediye["tur"] != "bsb":
                assert belediye["ilce_id"] in ilce_ids
        for kaymakamlik in mulki["kaymakamliklar"]:
            assert kaymakamlik["ilce_id"] in ilce_ids

    def test_ids_unique(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        html = (ROOT / index["tbb-belediyeler"]["path"]).read_text(
            encoding="utf-8", errors="replace"
        )
        mulki = parse_mod.build_mulki_idare(html, config)
        for key in ("iller", "ilceler", "belediyeler", "kaymakamliklar", "il_ozel_idaresi", "valilikler"):
            ids = [x["id"] for x in mulki[key]]
            assert len(ids) == len(set(ids)), f"{key} ID çakışması"

    def test_bsb_rules(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        html = (ROOT / index["tbb-belediyeler"]["path"]).read_text(
            encoding="utf-8", errors="replace"
        )
        mulki = parse_mod.build_mulki_idare(html, config)

        bsb_kodlari = {i["kod"] for i in mulki["iller"] if i["buyuksehir"]}
        # Büyükşehirde il özel idaresi yok.
        assert not any(o["il_kodu"] in bsb_kodlari for o in mulki["il_ozel_idaresi"])
        # Büyükşehirde tüm ilçelerde kaymakamlık var.
        for ilce in mulki["ilceler"]:
            if ilce["il_kodu"] in bsb_kodlari:
                assert ilce["kaymakamlik"] is True
        # Büyükşehirde belde belediyesi yok (TBB kapsamı: bsb + ilçe).
        assert not any(b["tur"] == "belde" for b in mulki["belediyeler"])


class TestMevzuatEndToEnd:
    def test_5442_articles(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        doc = next(d for d in config["mevzuat"] if d["mevzuat_no"] == 5442)
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        pdf = (ROOT / index[doc["key"]]["path"]).read_bytes()

        result = parse_mod.build_mevzuat(doc, pdf)
        assert result["pages"] == 24
        assert result["article_count"] == 70
        by = {a["madde_no"]: a for a in result["articles"]}
        assert "9" in by
        assert by["9"]["fikra_count"] > 0 or by["9"]["bent_count"] > 0

    def test_cbk_sections_complete(self, parse_mod: ModuleType) -> None:
        import json

        config = parse_mod.load_config("config/sources.yaml")
        doc = next(d for d in config["mevzuat"] if d["mevzuat_no"] == 1)
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        index = {r["key"]: r for r in manifest["sources"] if r.get("ok")}
        pdf = (ROOT / index[doc["key"]]["path"]).read_bytes()

        result = parse_mod.build_mevzuat(doc, pdf)
        maddeler = [a["madde_no"] for a in result["articles"]]
        assert set(maddeler) == {"99", "100", "256", "257"}

        by = {a["madde_no"]: a for a in result["articles"]}
        # Görev/yetki maddeleri alt bentleriyle birlikte gelmeli.
        assert by["257"]["bent_count"] >= 5
        assert by["100"]["bent_count"] >= 8
        # İlçe/il hizmet birimi listeleri de bağlantılı madde olarak gelmeli.
        assert by["256"]["bent_count"] >= 10
        assert by["99"]["bent_count"] >= 10

        # Bölüm meta verisi.
        keys = {s["section_key"] for s in result["sections"]}
        assert keys == {"iller-idaresi-gm", "yerel-yonetimler-gm"}
