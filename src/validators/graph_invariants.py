"""Graf değişmezleri (graph invariants) doğrulayıcısı.

Kurallar `config/ontology.yaml` içinden okunur; sayılar koda gömülmez.
Tek bir ihlal bile raporu `ok=False` yapar.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable

import networkx as nx

from src.validators.invariants import InvariantReport

__all__ = ["validate_graph", "graph_summary"]

_MANAGED_TYPES = {"belediye", "valilik", "kaymakamlik", "il_ozel_idaresi"}


def _index_edges(edges: Iterable[dict[str, Any]]) -> tuple[
    dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]
]:
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in edges:
        outgoing[edge["source"]].append(edge)
        incoming[edge["target"]].append(edge)
    return outgoing, incoming


def _count(edges: list[dict[str, Any]], edge_type: str) -> int:
    return sum(1 for e in edges if e["type"] == edge_type)


def validate_graph(
    nodes: Iterable[dict[str, Any]],
    edges: Iterable[dict[str, Any]],
    *,
    ontology: dict[str, Any],
) -> InvariantReport:
    nodes = list(nodes)
    edges = list(edges)
    report = InvariantReport()

    ids = [n["id"] for n in nodes]
    id_set = set(ids)
    node_by_id = {n["id"]: n for n in nodes}
    outgoing, incoming = _index_edges(edges)

    # ── Bütünlük ──
    report.add("düğüm kimliği tekilliği (çakışma)", 0, len(ids) - len(id_set))
    orphan = sum(
        1 for e in edges if e["source"] not in id_set or e["target"] not in id_set
    )
    report.add("yetim kenar (uçları eksik)", 0, orphan)
    self_loops = sum(1 for e in edges if e["source"] == e["target"])
    report.add("öz-döngü (self-loop)", 0, self_loops)

    # ── Düğüm sayıları ──
    by_type = Counter(n["type"] for n in nodes)
    for node_type, spec in ontology.get("node_types", {}).items():
        expected = spec.get("beklenen")
        if expected is not None:
            report.add(f"düğüm sayısı: {node_type}", expected, by_type.get(node_type, 0))

    # ── Belediye taksonomisi ──
    belediye_by_turu = Counter(
        n["belediye_turu"] for n in nodes if n["type"] == "belediye"
    )
    taxonomy = (
        ontology.get("node_types", {})
        .get("belediye", {})
        .get("belediye_turu_taksonomisi", {})
    )
    for tur, spec in taxonomy.items():
        expected = spec.get("beklenen")
        if expected is not None:
            report.add(
                f"belediye türü: {tur}", expected, belediye_by_turu.get(tur, 0)
            )
    report.add(
        "buyuksehir_ilce_belediyesi + ilce_belediyesi",
        922,
        belediye_by_turu.get("buyuksehir_ilce_belediyesi", 0)
        + belediye_by_turu.get("ilce_belediyesi", 0),
    )

    # ── Kenar sayıları (ATIF hariç sabit olanlar) ──
    edge_by_type = Counter(e["type"] for e in edges)
    for edge_type, spec in ontology.get("edge_types", {}).items():
        expected = spec.get("beklenen")
        if expected is not None and edge_type != "ATIF_YAPAR":
            report.add(f"kenar sayısı: {edge_type}", expected, edge_by_type.get(edge_type, 0))

    # ── Hiyerarşi tutarlılığı ──
    il_nodes = [n for n in nodes if n["type"] == "il"]
    ilce_nodes = [n for n in nodes if n["type"] == "ilce"]

    bad_il_country = 0
    bad_il_valilik = 0
    for il in il_nodes:
        parents = [e for e in incoming.get(il["id"], []) if e["type"] == "ICERIR"]
        if len(parents) != 1 or node_by_id[parents[0]["source"]]["type"] != "ulke":
            bad_il_country += 1
        managers = [
            e
            for e in incoming.get(il["id"], [])
            if e["type"] == "YONETIR" and node_by_id[e["source"]]["type"] == "valilik"
        ]
        if len(managers) != 1:
            bad_il_valilik += 1
    report.add("her il tam bir ülke ICERIR ebeveynine sahip", 0, bad_il_country)
    report.add("her il tam bir valilik YONETIR kenarına sahip", 0, bad_il_valilik)

    bad_ilce_parent = 0
    bad_ilce_manager = 0
    for ilce in ilce_nodes:
        parents = [e for e in incoming.get(ilce["id"], []) if e["type"] == "ICERIR"]
        if len(parents) != 1 or node_by_id[parents[0]["source"]]["type"] != "il":
            bad_ilce_parent += 1
        managers = [
            e
            for e in incoming.get(ilce["id"], [])
            if e["type"] == "YONETIR"
            and node_by_id[e["source"]]["type"] in {"valilik", "kaymakamlik"}
        ]
        if len(managers) != 1:
            bad_ilce_manager += 1
    report.add("her ilçe tam bir il ICERIR ebeveynine sahip", 0, bad_ilce_parent)
    report.add("her ilçe tam bir yönetici (valilik/kaymakamlık)", 0, bad_ilce_manager)

    # ── Kurum bağlantı kardinaliteleri ──
    bad_kay_hierarchy = 0
    for node in nodes:
        if node["type"] != "kaymakamlik":
            continue
        ups = [e for e in outgoing.get(node["id"], []) if e["type"] == "HIYERARSIK_BAGLI"]
        if len(ups) != 1 or node_by_id[ups[0]["target"]]["type"] != "valilik":
            bad_kay_hierarchy += 1
    report.add("her kaymakamlık tam bir valiliğe HIYERARSIK_BAGLI", 0, bad_kay_hierarchy)

    bad_belediye_link = 0
    for node in nodes:
        if node["type"] != "belediye":
            continue
        links = [e for e in outgoing.get(node["id"], []) if e["type"] == "BELEDIYESI"]
        if len(links) != 1 or node_by_id[links[0]["target"]]["type"] not in {"il", "ilce"}:
            bad_belediye_link += 1
    report.add("her belediye tam bir BELEDIYESI kenarına sahip", 0, bad_belediye_link)

    bad_bsb_link = 0
    for node in nodes:
        if node["type"] != "belediye" or node["belediye_turu"] != "buyuksehir_ilce_belediyesi":
            continue
        links = [e for e in outgoing.get(node["id"], []) if e["type"] == "BAGLI_BSB"]
        if len(links) != 1:
            bad_bsb_link += 1
            continue
        target = node_by_id[links[0]["target"]]
        if (
            target["type"] != "belediye"
            or target["belediye_turu"] != "buyuksehir_belediyesi"
            or target["il_id"] != node["il_id"]
        ):
            bad_bsb_link += 1
    report.add("her BŞB ilçe belediyesi aynı ilin BŞB'sine bağlı", 0, bad_bsb_link)

    bad_ozel_link = 0
    for node in nodes:
        if node["type"] != "il_ozel_idaresi":
            continue
        links = [e for e in outgoing.get(node["id"], []) if e["type"] == "IL_OZEL_IDARESI_VAR"]
        if len(links) != 1 or node_by_id[links[0]["target"]]["type"] != "il":
            bad_ozel_link += 1
    report.add("her il özel idaresi tam bir ile bağlı", 0, bad_ozel_link)

    bad_dayanak = 0
    for node in nodes:
        if node["type"] not in _MANAGED_TYPES:
            continue
        if not any(e["type"] == "DAYANAK" for e in outgoing.get(node["id"], [])):
            bad_dayanak += 1
    report.add("her statü/kurum düğümünde en az bir DAYANAK", 0, bad_dayanak)

    bad_madde_parent = 0
    for node in nodes:
        if node["type"] != "madde":
            continue
        parents = [e for e in incoming.get(node["id"], []) if e["type"] == "ICERIR"]
        if len(parents) != 1 or node_by_id[parents[0]["source"]]["type"] != "mevzuat":
            bad_madde_parent += 1
    report.add("her madde tam bir mevzuat ICERIR ebeveynine sahip", 0, bad_madde_parent)

    # ── ATIF hedefleri ──
    bad_atif = 0
    for edge in edges:
        if edge["type"] != "ATIF_YAPAR":
            continue
        if edge["target"] not in id_set:
            bad_atif += 1
            continue
        if node_by_id[edge["source"]]["type"] != "madde":
            bad_atif += 1
    report.add("ATIF_YAPAR kaynağı madde ve hedefi mevcut", 0, bad_atif)

    # ── Bağlılık ──
    graph = nx.Graph()
    graph.add_nodes_from(id_set)
    graph.add_edges_from((e["source"], e["target"]) for e in edges if e["source"] in id_set and e["target"] in id_set)
    components = list(nx.connected_components(graph))
    isolated = sum(1 for n in graph.nodes if graph.degree(n) == 0)
    report.add("zayıf bağlı bileşen sayısı", 1, len(components))
    report.add("kopuk ada düğüm sayısı", 0, isolated)
    report.add(
        "en büyük bileşen = tüm düğümler",
        len(id_set),
        max((len(c) for c in components), default=0),
    )

    return report


def graph_summary(
    nodes: Iterable[dict[str, Any]], edges: Iterable[dict[str, Any]]
) -> dict[str, Any]:
    """Hızlı özet (test ve CLI çıktısı için)."""
    nodes = list(nodes)
    edges = list(edges)
    return {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes_by_type": dict(sorted(Counter(n["type"] for n in nodes).items())),
        "edges_by_type": dict(sorted(Counter(e["type"] for e in edges).items())),
        "belediye_by_turu": dict(
            sorted(
                Counter(
                    n["belediye_turu"] for n in nodes if n["type"] == "belediye"
                ).items()
            )
        ),
    }
