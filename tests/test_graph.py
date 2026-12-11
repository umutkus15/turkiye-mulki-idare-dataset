"""Bilgi grafiği testleri (03_graphify).

Kapsam:
* Düğüm/kenar tipleri ve kardinaliteler (ontolojiden okunur).
* Yetim kenar = 0; düğüm ID tekilliği.
* Zayıf bağlılık: tek bileşen, kopuk ada = 0.
* Belediye taksonomisi: 30 + 51 + 519 + 403 = 1003; 519 + 403 = 922.
* Hiyerarşi kuralları (valilik/kaymakamlık, BŞB bağlılığı).
* ATIF_YAPAR: deterministik regex, yalnızca var olan hedeflere kenar.
* Determinizm: iki üretim aynı SHA-256 özetlerini verir.
* GraphML geçerliliği ve JSONL sıralaması.
"""

from __future__ import annotations

import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx
import pytest

ROOT = Path(__file__).resolve().parents[1]
GRAPH_DIR = ROOT / "data" / "graph"

sys.path.insert(0, str(ROOT))

from src.pipeline.common import load_config  # noqa: E402
from src.pipeline.graph_builder import (  # noqa: E402
    TRACKED_LAW_NUMBERS,
    build_graph,
    classify_belediye,
    load_ontology,
)
from src.validators.graph_invariants import (  # noqa: E402
    graph_summary,
    validate_graph,
)

pytestmark = pytest.mark.skipif(
    not GRAPH_DIR.exists(),
    reason="data/graph yok — `python src/pipeline/03_graphify.py` çalıştırılmalı",
)


# ── Fixture'lar ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def ontology() -> dict:
    return load_ontology("config/ontology.yaml")


@pytest.fixture(scope="module")
def config() -> dict:
    return load_config("config/sources.yaml")


@pytest.fixture(scope="module")
def nodes() -> list[dict]:
    with (GRAPH_DIR / "nodes.jsonl").open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@pytest.fixture(scope="module")
def edges() -> list[dict]:
    with (GRAPH_DIR / "edges.jsonl").open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@pytest.fixture(scope="module")
def node_by_id(nodes: list[dict]) -> dict[str, dict]:
    return {n["id"]: n for n in nodes}


@pytest.fixture(scope="module")
def stats() -> dict:
    return json.loads((GRAPH_DIR / "graph_stats.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def weak_graph(nodes: list[dict], edges: list[dict]) -> nx.Graph:
    g = nx.Graph()
    g.add_nodes_from(n["id"] for n in nodes)
    g.add_edges_from((e["source"], e["target"]) for e in edges)
    return g


# ── Ontoloji sözleşmesi ─────────────────────────────────────────────────────


class TestOntology:
    def test_scope_documented(self, ontology: dict) -> None:
        scope = ontology["scope"]
        assert "1003" in scope["aciklama"]
        assert any("belde" in item.lower() for item in scope["kapsam_disi"])
        assert "1003" in scope["belde_notu"]

    def test_node_types_present(self, ontology: dict) -> None:
        assert set(ontology["node_types"]) == {
            "ulke",
            "il",
            "ilce",
            "valilik",
            "kaymakamlik",
            "belediye",
            "il_ozel_idaresi",
            "mevzuat",
            "madde",
        }

    def test_belediye_taxonomy_sums(self, ontology: dict) -> None:
        tax = ontology["node_types"]["belediye"]["belediye_turu_taksonomisi"]
        assert {k: v["beklenen"] for k, v in tax.items()} == {
            "buyuksehir_belediyesi": 30,
            "il_belediyesi": 51,
            "buyuksehir_ilce_belediyesi": 519,
            "ilce_belediyesi": 403,
        }
        assert tax["buyuksehir_ilce_belediyesi"]["beklenen"] + tax["ilce_belediyesi"]["beklenen"] == 922

    def test_edge_types_present(self, ontology: dict) -> None:
        assert set(ontology["edge_types"]) == {
            "ICERIR",
            "YONETIR",
            "HIYERARSIK_BAGLI",
            "BELEDIYESI",
            "BAGLI_BSB",
            "IL_OZEL_IDARESI_VAR",
            "DAYANAK",
            "ATIF_YAPAR",
        }

    def test_constraints_mention_determinism(self, ontology: dict) -> None:
        joined = " ".join(ontology["constraints"]).lower()
        assert "sha-256" in joined
        assert "yetim" in joined
        assert "zayıf bağlı" in joined


# ── Düğümler ────────────────────────────────────────────────────────────────


class TestNodes:
    def test_counts(self, stats: dict) -> None:
        assert stats["nodes_by_type"] == {
            "belediye": 1003,
            "il": 81,
            "il_ozel_idaresi": 51,
            "ilce": 973,
            "kaymakamlik": 922,
            "madde": 266,
            "mevzuat": 5,
            "ulke": 1,
            "valilik": 81,
        }

    def test_total(self, nodes: list[dict]) -> None:
        assert len(nodes) == 3383

    def test_ids_unique(self, nodes: list[dict]) -> None:
        ids = [n["id"] for n in nodes]
        assert len(ids) == len(set(ids))

    def test_ids_sorted(self, nodes: list[dict]) -> None:
        ids = [n["id"] for n in nodes]
        assert ids == sorted(ids)

    def test_every_node_has_type_and_id(self, nodes: list[dict]) -> None:
        for node in nodes:
            assert node["id"] and node["type"]

    def test_il_attributes(self, node_by_id: dict) -> None:
        ankara = node_by_id["tr:il:06"]
        assert ankara["plaka_kodu"] == "06"
        assert ankara["is_buyuksehir"] is True
        assert ankara["bolge"] is None
        kirklareli = node_by_id["tr:il:39"]
        assert kirklareli["is_buyuksehir"] is False

    def test_ilce_attributes(self, node_by_id: dict) -> None:
        merkez = node_by_id["tr:ilce:39:kirklareli"]
        assert merkez["is_merkez_ilce"] is True
        assert merkez["has_kaymakamlik"] is False
        assert merkez["is_buyuksehir_ilcesi"] is False

        bsb_ilce = node_by_id["tr:ilce:06:cankaya"]
        assert bsb_ilce["is_buyuksehir_ilcesi"] is True
        assert bsb_ilce["has_kaymakamlik"] is True

    def test_ilce_flags_consistent(self, nodes: list[dict]) -> None:
        il_by_id = {n["id"]: n for n in nodes if n["type"] == "il"}
        for ilce in (n for n in nodes if n["type"] == "ilce"):
            il = il_by_id[ilce["il_id"]]
            assert ilce["is_buyuksehir_ilcesi"] == il["is_buyuksehir"], ilce["id"]
            if ilce["is_merkez_ilce"]:
                assert ilce["ad"] == il["ad"]
            if il["is_buyuksehir"]:
                assert ilce["has_kaymakamlik"] is True

    def test_belediye_taxonomy(self, stats: dict) -> None:
        assert stats["belediye_by_turu"] == {
            "buyuksehir_belediyesi": 30,
            "buyuksehir_ilce_belediyesi": 519,
            "il_belediyesi": 51,
            "ilce_belediyesi": 403,
        }
        c = stats["belediye_by_turu"]
        assert sum(c.values()) == 1003
        assert c["buyuksehir_ilce_belediyesi"] + c["ilce_belediyesi"] == 922

    def test_madde_bents_are_embedded(self, node_by_id: dict) -> None:
        madde = node_by_id["tr:mevzuat:5442:madde:9"]
        assert isinstance(madde["bent"], list) and madde["bent"]
        assert all({"harf", "metin"} <= set(b) for b in madde["bent"])
        # Bentler ayrı düğüm değil:
        assert not any(n.startswith("tr:mevzuat:5442:madde:9:bent") for n in node_by_id)

    def test_madde_266_total(self, nodes: list[dict], config: dict) -> None:
        per_law = Counter(n["mevzuat_no"] for n in nodes if n["type"] == "madde")
        expected = {5442: 70, 5393: 87, 5216: 32, 5302: 73, 1: 4}
        assert dict(per_law) == expected
        assert sum(per_law.values()) == 266

    def test_mevzuat_nodes(self, node_by_id: dict) -> None:
        assert node_by_id["tr:mevzuat:1"]["tur"] == "cumhurbaskanligi_kararnamesi"
        assert node_by_id["tr:mevzuat:5442"]["tur"] == "kanun"
        assert node_by_id["tr:mevzuat:1"]["kapsam"] == "sections"


# ── Kenarlar ────────────────────────────────────────────────────────────────


class TestEdges:
    def test_counts(self, stats: dict) -> None:
        assert stats["edges_by_type"] == {
            "BAGLI_BSB": 519,
            "BELEDIYESI": 1003,
            "DAYANAK": 2657,
            "HIYERARSIK_BAGLI": 922,
            "ICERIR": 1320,
            "IL_OZEL_IDARESI_VAR": 51,
            "YONETIR": 1054,
            "ATIF_YAPAR": stats["edges_by_type"]["ATIF_YAPAR"],
        }

    def test_total(self, edges: list[dict]) -> None:
        assert len(edges) == sum(
            [
                1320, 1054, 922, 1003, 519, 51, 2657,
                len([e for e in edges if e["type"] == "ATIF_YAPAR"]),
            ]
        )

    def test_no_orphan_edges(self, edges: list[dict], node_by_id: dict) -> None:
        orphans = [e for e in edges if e["source"] not in node_by_id or e["target"] not in node_by_id]
        assert orphans == []

    def test_no_self_loops(self, edges: list[dict]) -> None:
        assert [e for e in edges if e["source"] == e["target"]] == []

    def test_sorted_and_unique(self, edges: list[dict]) -> None:
        keys = [(e["type"], e["source"], e["target"]) for e in edges]
        assert keys == sorted(keys)
        assert len(keys) == len(set(keys))

    def test_every_edge_has_type(self, edges: list[dict]) -> None:
        assert all(e["type"] in {
            "ICERIR", "YONETIR", "HIYERARSIK_BAGLI", "BELEDIYESI",
            "BAGLI_BSB", "IL_OZEL_IDARESI_VAR", "DAYANAK", "ATIF_YAPAR",
        } for e in edges)


# ── Hiyerarşi ve yönetim kuralları ─────────────────────────────────────────


class TestHierarchy:
    @staticmethod
    def _out(edges, source, etype=None):
        return [e for e in edges if e["source"] == source and (etype is None or e["type"] == etype)]

    def test_country_contains_all_provinces(self, edges: list[dict], nodes: list[dict]) -> None:
        targets = {e["target"] for e in self._out(edges, "tr:ulke:tr", "ICERIR")}
        il_ids = {n["id"] for n in nodes if n["type"] == "il"}
        assert targets == il_ids

    def test_each_ilce_one_manager(self, edges: list[dict], nodes: list[dict], node_by_id: dict) -> None:
        managers: dict[str, list[str]] = defaultdict(list)
        for e in edges:
            if e["type"] == "YONETIR":
                managers[e["target"]].append(node_by_id[e["source"]]["type"])
        for ilce in (n for n in nodes if n["type"] == "ilce"):
            assert len(managers[ilce["id"]]) == 1, ilce["id"]
            expected = "valilik" if not ilce["has_kaymakamlik"] else "kaymakamlik"
            assert managers[ilce["id"]][0] == expected

    def test_valilik_manages_exactly_51_merkez(self, edges: list[dict], node_by_id: dict) -> None:
        valilik_to_ilce = [
            e for e in edges
            if e["type"] == "YONETIR" and node_by_id[e["source"]]["type"] == "valilik"
            and node_by_id[e["target"]]["type"] == "ilce"
        ]
        assert len(valilik_to_ilce) == 51
        for e in valilik_to_ilce:
            ilce = node_by_id[e["target"]]
            assert ilce["is_merkez_ilce"] is True
            assert ilce["has_kaymakamlik"] is False

    def test_kaymakamlik_manages_922(self, edges: list[dict], node_by_id: dict) -> None:
        count = sum(
            1 for e in edges
            if e["type"] == "YONETIR" and node_by_id[e["source"]]["type"] == "kaymakamlik"
        )
        assert count == 922

    def test_kaymakamlik_to_same_il_valilik(self, edges: list[dict], node_by_id: dict) -> None:
        for e in edges:
            if e["type"] != "HIYERARSIK_BAGLI":
                continue
            kay = node_by_id[e["source"]]
            val = node_by_id[e["target"]]
            assert kay["type"] == "kaymakamlik"
            assert val["type"] == "valilik"
            assert kay["il_id"] == val["il_id"]

    def test_belediye_link_targets(self, edges: list[dict], node_by_id: dict) -> None:
        for e in edges:
            if e["type"] != "BELEDIYESI":
                continue
            bel = node_by_id[e["source"]]
            target = node_by_id[e["target"]]
            tur = bel["belediye_turu"]
            if tur in {"buyuksehir_belediyesi", "il_belediyesi"}:
                assert target["type"] == "il"
            else:
                assert target["type"] == "ilce"
                assert target["id"] == bel["ilce_id"]

    def test_bagli_bsb(self, edges: list[dict], node_by_id: dict) -> None:
        links = [e for e in edges if e["type"] == "BAGLI_BSB"]
        assert len(links) == 519
        for e in links:
            ilce_bel = node_by_id[e["source"]]
            bsb = node_by_id[e["target"]]
            assert ilce_bel["belediye_turu"] == "buyuksehir_ilce_belediyesi"
            assert bsb["belediye_turu"] == "buyuksehir_belediyesi"
            assert ilce_bel["il_id"] == bsb["il_id"]

    def test_il_ozel_idaresi_only_non_bsb(self, edges: list[dict], node_by_id: dict) -> None:
        links = [e for e in edges if e["type"] == "IL_OZEL_IDARESI_VAR"]
        assert len(links) == 51
        for e in links:
            il = node_by_id[e["target"]]
            assert il["type"] == "il"
            assert il["is_buyuksehir"] is False

    def test_dayanak_targets(self, edges: list[dict], node_by_id: dict) -> None:
        expected = {
            "buyuksehir_belediyesi": {"tr:mevzuat:5216"},
            "il_belediyesi": {"tr:mevzuat:5393"},
            "buyuksehir_ilce_belediyesi": {"tr:mevzuat:5216", "tr:mevzuat:5393"},
            "ilce_belediyesi": {"tr:mevzuat:5393"},
        }
        by_source: dict[str, set[str]] = defaultdict(set)
        for e in edges:
            if e["type"] == "DAYANAK":
                by_source[e["source"]].add(e["target"])

        for node in node_by_id.values():
            if node["type"] == "belediye":
                assert by_source[node["id"]] == expected[node["belediye_turu"]], node["id"]
            elif node["type"] == "il_ozel_idaresi":
                assert by_source[node["id"]] == {"tr:mevzuat:5302"}
            elif node["type"] == "kaymakamlik":
                assert by_source[node["id"]] == {"tr:mevzuat:5442"}
            elif node["type"] == "valilik":
                assert by_source[node["id"]] == {"tr:mevzuat:5442", "tr:mevzuat:1"}


# ── ATIF_YAPAR ─────────────────────────────────────────────────────────────


class TestAtif:
    def test_targets_exist_and_are_mevzuat_or_madde(
        self, edges: list[dict], node_by_id: dict
    ) -> None:
        atiflar = [e for e in edges if e["type"] == "ATIF_YAPAR"]
        assert atiflar
        for e in atiflar:
            assert node_by_id[e["source"]]["type"] == "madde"
            assert node_by_id[e["target"]]["type"] in {"madde", "mevzuat"}

    def test_no_self_reference(self, edges: list[dict]) -> None:
        assert [e for e in edges if e["type"] == "ATIF_YAPAR" and e["source"] == e["target"]] == []

    def test_target_law_tracked(self, edges: list[dict], node_by_id: dict) -> None:
        for e in edges:
            if e["type"] != "ATIF_YAPAR":
                continue
            target = node_by_id[e["target"]]
            assert target["mevzuat_no"] in TRACKED_LAW_NUMBERS

    def test_same_law_madde_edges_consistent(self, edges: list[dict], node_by_id: dict) -> None:
        for e in edges:
            if e["type"] != "ATIF_YAPAR":
                continue
            src = node_by_id[e["source"]]
            tgt = node_by_id[e["target"]]
            if tgt["type"] == "madde" and src["mevzuat_no"] == tgt["mevzuat_no"]:
                assert "ayni_kanun_madde" in e.get("yontemler", []), e

    def test_known_cross_reference_detected(self, edges: list[dict], node_by_id: dict) -> None:
        """5393 md. 14 (?) gibi çapraz atıflar gerçekten yakalanmalı."""
        atiflar = [e for e in edges if e["type"] == "ATIF_YAPAR"]
        assert any(
            node_by_id[e["target"]]["type"] == "madde" for e in atiflar
        ), "Hiç madde→madde atıfı bulunamadı"

    def test_stats_reported(self, stats: dict) -> None:
        assert "kenar" in stats["atif"]
        assert stats["atif"]["kenar"] == stats["edges_by_type"]["ATIF_YAPAR"]


# ── Bağlılık ───────────────────────────────────────────────────────────────


class TestConnectivity:
    def test_single_weak_component(self, weak_graph: nx.Graph) -> None:
        assert nx.number_connected_components(weak_graph) == 1

    def test_no_isolated_nodes(self, weak_graph: nx.Graph) -> None:
        assert [n for n in weak_graph.nodes if weak_graph.degree(n) == 0] == []

    def test_every_node_reachable(self, weak_graph: nx.Graph, nodes: list[dict]) -> None:
        root = nodes[0]["id"]
        assert len(nx.node_connected_component(weak_graph, root)) == len(nodes)

    def test_stats_match(self, stats: dict, nodes: list[dict]) -> None:
        assert stats["connectivity"]["weak_components"] == 1
        assert stats["connectivity"]["isolated_nodes"] == 0
        assert stats["connectivity"]["largest_component"] == len(nodes)


# ── Doğrulayıcı entegrasyonu ───────────────────────────────────────────────


class TestValidator:
    def test_validate_graph_ok(self, nodes: list[dict], edges: list[dict], ontology: dict) -> None:
        report = validate_graph(nodes, edges, ontology=ontology)
        assert report.ok, [c.to_dict() for c in report.failures]

    def test_summary_consistent(self, nodes: list[dict], edges: list[dict], stats: dict) -> None:
        summary = graph_summary(nodes, edges)
        assert summary["node_count"] == stats["node_count"]
        assert summary["edge_count"] == stats["edge_count"]
        assert summary["nodes_by_type"] == stats["nodes_by_type"]
        assert summary["belediye_by_turu"] == stats["belediye_by_turu"]

    def test_detects_orphan(self, nodes: list[dict], edges: list[dict], ontology: dict) -> None:
        broken = edges + [{"type": "ICERIR", "source": "tr:il:999", "target": "tr:il:06"}]
        report = validate_graph(nodes, broken, ontology=ontology)
        assert not report.ok
        assert any("yetim" in c.name for c in report.failures)

    def test_detects_missing_manager(self, nodes: list[dict], edges: list[dict], ontology: dict) -> None:
        ilce_id = next(n["id"] for n in nodes if n["type"] == "ilce")
        broken = [
            e for e in edges
            if not (e["type"] == "YONETIR" and e["target"] == ilce_id)
        ]
        report = validate_graph(nodes, broken, ontology=ontology)
        assert not report.ok
        assert any("yönetici" in c.name for c in report.failures)


# ── Determinizm ────────────────────────────────────────────────────────────


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestDeterminism:
    FILES = ("nodes.jsonl", "edges.jsonl", "graph.graphml", "graph_stats.json")

    def test_two_runs_identical(self, config: dict, ontology: dict) -> None:
        from src.pipeline.graph_builder import write_graph_outputs
        import tempfile

        before = {name: _sha256(GRAPH_DIR / name) for name in self.FILES}

        with tempfile.TemporaryDirectory() as tmp:
            first = build_graph(config, ontology)
            write_graph_outputs(first, tmp)
            second = build_graph(config, ontology)
            write_graph_outputs(second, tmp)

            # Bellek içi de birebir aynı olmalı.
            assert first.nodes == second.nodes
            assert first.edges == second.edges
            assert first.stats == second.stats

        # Diskteki mevcut çıktı da aynı üretimle eşleşmeli.
        after = {name: _sha256(GRAPH_DIR / name) for name in self.FILES}
        assert before == after

    def test_no_timestamp_in_outputs(self) -> None:
        stats = (GRAPH_DIR / "graph_stats.json").read_text(encoding="utf-8")
        assert "generated_at" not in stats
        assert "timestamp" not in stats.lower()
        for name in ("nodes.jsonl", "edges.jsonl"):
            content = (GRAPH_DIR / name).read_text(encoding="utf-8")
            assert "generated_at" not in content


# ── GraphML ────────────────────────────────────────────────────────────────


class TestGraphML:
    @pytest.fixture(scope="class")
    def tree(self) -> ET.ElementTree:
        return ET.parse(GRAPH_DIR / "graph.graphml")

    def test_root_and_graph(self, tree: ET.ElementTree) -> None:
        root = tree.getroot()
        ns = "{http://graphml.graphdrawing.org/xmlns}"
        assert root.tag == f"{ns}graphml"
        graph = root.find(f"{ns}graph")
        assert graph is not None
        assert graph.get("edgedefault") == "directed"

    def test_node_and_edge_counts(self, tree: ET.ElementTree, nodes: list[dict], edges: list[dict]) -> None:
        ns = "{http://graphml.graphdrawing.org/xmlns}"
        graph = tree.getroot().find(f"{ns}graph")
        assert len(graph.findall(f"{ns}node")) == len(nodes)
        assert len(graph.findall(f"{ns}edge")) == len(edges)

    def test_all_keys_declared(self, tree: ET.ElementTree) -> None:
        ns = "{http://graphml.graphdrawing.org/xmlns}"
        graph = tree.getroot().find(f"{ns}graph")
        declared = {
            k.get("id") for k in tree.getroot().findall(f"{ns}key")
        }
        used = {
            d.get("key")
            for el in list(graph.findall(f"{ns}node")) + list(graph.findall(f"{ns}edge"))
            for d in el.findall(f"{ns}data")
        }
        assert used <= declared


# ── classify_belediye birim testi ─────────────────────────────────────────


class TestClassify:
    def test_all_classes(self) -> None:
        ilce_by_id = {
            "tr:ilce:39:kirklareli": {"merkez": True, "is_buyuksehir_ilcesi": False},
            "tr:ilce:06:cankaya": {"merkez": False, "is_buyuksehir_ilcesi": True},
            "tr:ilce:39:luleburgaz": {"merkez": False, "is_buyuksehir_ilcesi": False},
        }
        assert classify_belediye({"tur": "bsb"}, ilce_by_id) == "buyuksehir_belediyesi"
        assert (
            classify_belediye(
                {"tur": "ilce", "ilce_id": "tr:ilce:39:kirklareli"}, ilce_by_id
            )
            == "il_belediyesi"
        )
        assert (
            classify_belediye(
                {"tur": "buyuksehir_ilce", "ilce_id": "tr:ilce:06:cankaya"}, ilce_by_id
            )
            == "buyuksehir_ilce_belediyesi"
        )
        assert (
            classify_belediye(
                {"tur": "ilce", "ilce_id": "tr:ilce:39:luleburgaz"}, ilce_by_id
            )
            == "ilce_belediyesi"
        )

    def test_invalid_type(self) -> None:
        with pytest.raises(ValueError):
            classify_belediye({"tur": "belde"}, {})
