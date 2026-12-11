"""Bilgi grafiği üretimi — saf, deterministik çekirdek.

`03_graphify.py` bu modülü çağırır. Tüm çıktılar (nodes, edges) kimliğe göre
sıralanır; zaman damgası yazılmaz. Böylece iki çalıştırma birebir aynı
SHA-256 özetlerini üretir.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import networkx as nx

from src.pipeline.common import load_config, resolve_path, write_json
from src.utils.hashing import madde_id, mevzuat_id

__all__ = [
    "GraphData",
    "build_graph",
    "classify_belediye",
    "write_graph_outputs",
    "write_graphml",
    "load_ontology",
    "compute_stats",
]

# ── Sabitler ────────────────────────────────────────────────────────────────

TRACKED_LAW_NUMBERS = frozenset({5442, 5393, 5216, 5302, 1})

# ATIF regex'leri (config/ontology.yaml ile aynı; burada derlenmiş hâli).
RE_KANUN = re.compile(
    r"(?P<no>\d{1,4})\s*sayılı\s+(?:Kanun|Kanunu|Kanunun|Cumhurbaşkanlığı\s+Kararnamesi|CBK)",
    re.IGNORECASE,
)
RE_AYNI_KANUN_MADDE = re.compile(
    r"(?:bu|aynı|işbu|mezkûr|mezkur)\s+Kanun(?:un|u)?\s+(?P<madde>\d{1,3})"
    r"\s*(?:inci|nci|uncu|üncü)?\s*maddes",
    re.IGNORECASE,
)
RE_CAPRAZ_KANUN_MADDE = re.compile(
    r"(?P<no>\d{3,4})\s*sayılı\s+Kanun(?:un|u)?\s+(?P<madde>\d{1,3})"
    r"\s*(?:inci|nci|uncu|üncü)?\s*maddes",
    re.IGNORECASE,
)


# ── Veri modeli ─────────────────────────────────────────────────────────────


@dataclass(slots=True)
class GraphData:
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


# ── Yardımcılar ─────────────────────────────────────────────────────────────


def load_ontology(path: str | Path = "config/ontology.yaml") -> dict[str, Any]:
    return load_config(path)


def _read_items(path: str | Path) -> list[dict[str, Any]]:
    payload = json.loads(resolve_path(path).read_text(encoding="utf-8"))
    return list(payload.get("items", []))


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value)


def _edge_key(edge: dict[str, Any]) -> tuple[str, str, str]:
    return (edge["type"], edge["source"], edge["target"])


class _EdgeAccumulator:
    """Aynı (tip, kaynak, hedef) üçlüsünü tek kenarda toplar."""

    def __init__(self) -> None:
        self._edges: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(self, edge_type: str, source: str, target: str, **attrs: Any) -> None:
        key = (edge_type, source, target)
        if key not in self._edges:
            edge = {"type": edge_type, "source": source, "target": target}
            edge.update({k: v for k, v in attrs.items() if v is not None})
            self._edges[key] = edge
            return
        existing = self._edges[key]
        # ATIF için adet ve yöntemleri birleştir.
        if "adet" in attrs:
            existing["adet"] = existing.get("adet", 1) + int(attrs["adet"])
        if "yontemler" in attrs:
            merged = set(existing.get("yontemler", [])) | set(attrs["yontemler"])
            existing["yontemler"] = sorted(merged)
        for k, v in attrs.items():
            if k not in ("adet", "yontemler") and k not in existing:
                existing[k] = v

    def sorted_edges(self) -> list[dict[str, Any]]:
        return [self._edges[k] for k in sorted(self._edges)]


def classify_belediye(
    belediye: dict[str, Any], ilce_by_id: dict[str, dict[str, Any]]
) -> str:
    """Parsed 3 sınıflı türü 4 sınıflı ontoloji taksonomisine çevirir."""
    raw = belediye.get("tur")
    if raw == "bsb":
        return "buyuksehir_belediyesi"
    if raw == "buyuksehir_ilce":
        return "buyuksehir_ilce_belediyesi"
    if raw == "ilce":
        ilce = ilce_by_id.get(belediye.get("ilce_id") or "")
        if ilce is not None and ilce.get("merkez") and not ilce.get("is_buyuksehir_ilcesi"):
            return "il_belediyesi"
        return "ilce_belediyesi"
    raise ValueError(f"Bilinmeyen belediye türü: {raw!r} ({belediye.get('id')})")


def _flatten_bents(article: dict[str, Any]) -> list[dict[str, Any]]:
    bents: list[dict[str, Any]] = []
    for fikra in article.get("fikralar", []):
        for bent in fikra.get("bentler", []):
            bents.append({"fikra": fikra.get("no"), "harf": bent.get("harf"), "metin": bent.get("text", "")})
    for bent in article.get("bentler", []):
        bents.append({"fikra": None, "harf": bent.get("harf"), "metin": bent.get("text", "")})
    return bents


# ── Ana üretim ──────────────────────────────────────────────────────────────


def build_graph(
    config: dict[str, Any],
    ontology: dict[str, Any],
    parsed_dir: str | Path = "data/parsed",
) -> GraphData:
    """Parsed katmandan düğüm ve kenarları üretir."""
    parsed = resolve_path(parsed_dir)

    iller = _read_items(parsed / "il.json")
    ilceler = _read_items(parsed / "ilce.json")
    belediyeler = _read_items(parsed / "belediye.json")
    valilikler = _read_items(parsed / "valilik.json")
    kaymakamliklar = _read_items(parsed / "kaymakamlik.json")
    ozel_idaresi = _read_items(parsed / "il_ozel_idaresi.json")

    ilce_by_id = {i["id"]: i for i in ilceler}
    il_by_kod = {i["kod"]: i for i in iller}

    nodes: list[dict[str, Any]] = []
    edges = _EdgeAccumulator()

    # ── Ülke ──
    nodes.append(
        {
            "id": "tr:ulke:tr",
            "type": "ulke",
            "ad": "Türkiye",
            "iso_kodu": "TR",
        }
    )

    # ── İller ──
    for il in iller:
        nodes.append(
            {
                "id": il["id"],
                "type": "il",
                "plaka_kodu": il["kod"],
                "ad": il["ad"],
                "slug": il["slug"],
                "is_buyuksehir": bool(il["buyuksehir"]),
                "bolge": None,
            }
        )
        edges.add("ICERIR", "tr:ulke:tr", il["id"])

    # ── İlçeler ──
    for ilce in ilceler:
        nodes.append(
            {
                "id": ilce["id"],
                "type": "ilce",
                "ad": ilce["ad"],
                "il_id": ilce["il_id"],
                "is_merkez_ilce": bool(ilce["merkez"]),
                "is_buyuksehir_ilcesi": ilce["belediye_turu"] == "buyuksehir_ilce",
                "has_kaymakamlik": bool(ilce["kaymakamlik"]),
            }
        )
        edges.add("ICERIR", ilce["il_id"], ilce["id"])

    # ── Valilikler ──
    for valilik in valilikler:
        nodes.append(
            {
                "id": valilik["id"],
                "type": "valilik",
                "ad": valilik["ad"],
                "il_id": valilik["il_id"],
            }
        )
        edges.add("YONETIR", valilik["id"], valilik["il_id"])

    # ── Kaymakamlıklar ──
    for kaymakamlik in kaymakamliklar:
        valilik_id = f"tr:valilik:{kaymakamlik['il_kodu']}"
        nodes.append(
            {
                "id": kaymakamlik["id"],
                "type": "kaymakamlik",
                "ad": kaymakamlik["ad"],
                "il_id": kaymakamlik["il_id"],
                "ilce_id": kaymakamlik["ilce_id"],
                "valilik_id": valilik_id,
            }
        )
        edges.add("YONETIR", kaymakamlik["id"], kaymakamlik["ilce_id"])
        edges.add("HIYERARSIK_BAGLI", kaymakamlik["id"], valilik_id)

    # ── Merkez ilçeleri valilik yönetir (kaymakamlığı olmayan 51 ilçe) ──
    for ilce in ilceler:
        if ilce["merkez"] and not ilce["kaymakamlik"]:
            valilik_id = f"tr:valilik:{ilce['il_kodu']}"
            edges.add("YONETIR", valilik_id, ilce["id"])

    # ── İl özel idareleri ──
    for ozel in ozel_idaresi:
        nodes.append(
            {
                "id": ozel["id"],
                "type": "il_ozel_idaresi",
                "ad": ozel["ad"],
                "il_id": ozel["il_id"],
            }
        )
        edges.add("IL_OZEL_IDARESI_VAR", ozel["id"], ozel["il_id"])
        edges.add("DAYANAK", ozel["id"], mevzuat_id(5302), kanun_no=5302)

    # ── Belediyeler ──
    bsb_by_il_kodu: dict[str, str] = {}
    belediye_turu_counts: dict[str, int] = {}
    for belediye in belediyeler:
        tur = classify_belediye(belediye, ilce_by_id)
        belediye_turu_counts[tur] = belediye_turu_counts.get(tur, 0) + 1
        nodes.append(
            {
                "id": belediye["id"],
                "type": "belediye",
                "ad": belediye["ad"],
                "belediye_turu": tur,
                "il_id": belediye["il_id"],
                "ilce_id": belediye["ilce_id"],
                "website": belediye.get("website"),
                "kaynak_tur": belediye["tur"],
            }
        )
        if tur == "buyuksehir_belediyesi":
            bsb_by_il_kodu[belediye["il_kodu"]] = belediye["id"]
            edges.add("BELEDIYESI", belediye["id"], belediye["il_id"])
            edges.add("DAYANAK", belediye["id"], mevzuat_id(5216), kanun_no=5216)
        elif tur == "il_belediyesi":
            edges.add("BELEDIYESI", belediye["id"], belediye["il_id"])
            edges.add("DAYANAK", belediye["id"], mevzuat_id(5393), kanun_no=5393)
        elif tur == "buyuksehir_ilce_belediyesi":
            edges.add("BELEDIYESI", belediye["id"], belediye["ilce_id"])
            edges.add("DAYANAK", belediye["id"], mevzuat_id(5216), kanun_no=5216)
            edges.add("DAYANAK", belediye["id"], mevzuat_id(5393), kanun_no=5393)
        elif tur == "ilce_belediyesi":
            edges.add("BELEDIYESI", belediye["id"], belediye["ilce_id"])
            edges.add("DAYANAK", belediye["id"], mevzuat_id(5393), kanun_no=5393)

    # ── BŞB ilçe belediyeleri -> büyükşehir belediyesi ──
    for belediye in belediyeler:
        tur = classify_belediye(belediye, ilce_by_id)
        if tur != "buyuksehir_ilce_belediyesi":
            continue
        bsb_id = bsb_by_il_kodu.get(belediye["il_kodu"])
        if bsb_id is None:
            raise ValueError(f"{belediye['id']}: bağlı büyükşehir belediyesi bulunamadı")
        edges.add("BAGLI_BSB", belediye["id"], bsb_id)

    # ── Valilik / kaymakamlık hukuki dayanakları ──
    for valilik in valilikler:
        edges.add("DAYANAK", valilik["id"], mevzuat_id(5442), kanun_no=5442)
        # CBK 1 md. 255: İçişleri Bakanlığı merkez/taşra teşkilatı; valilik taşra birimidir.
        edges.add("DAYANAK", valilik["id"], mevzuat_id(1), kanun_no=1)
    for kaymakamlik in kaymakamliklar:
        edges.add("DAYANAK", kaymakamlik["id"], mevzuat_id(5442), kanun_no=5442)

    # ── Mevzuat düğümleri ──
    for doc in config.get("mevzuat", []):
        no = int(doc["mevzuat_no"])
        nodes.append(
            {
                "id": mevzuat_id(no),
                "type": "mevzuat",
                "ad": doc["name"],
                "mevzuat_no": no,
                "tur": "kanun" if int(doc["mevzuat_tur"]) == 1 else "cumhurbaskanligi_kararnamesi",
                "tertip": int(doc["tertip"]),
                "kapsam": doc.get("scope", "full"),
                "kaynak_url": doc.get("pdf"),
            }
        )

    # ── Maddeler ──
    mevzuat_json = parsed / "mevzuat"
    madde_index: set[tuple[int, str]] = set()
    madde_node_rows: list[dict[str, Any]] = []
    for doc in config.get("mevzuat", []):
        no = int(doc["mevzuat_no"])
        path = mevzuat_json / f"{doc['key']}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        for article in payload.get("articles", []):
            node_id = article.get("id") or madde_id(no, article["madde_no"])
            madde_index.add((no, article["madde_no"]))
            row = {
                "id": node_id,
                "type": "madde",
                "mevzuat_id": mevzuat_id(no),
                "mevzuat_no": no,
                "madde_no": article["madde_no"],
                "sayfa": article["page"],
                "metin": article["text"],
                "fikra_sayisi": article.get("fikra_count", 0),
                "bent_sayisi": article.get("bent_count", 0),
                "bent": _flatten_bents(article),
                "icerik_hash": article.get("hash"),
            }
            nodes.append(row)
            madde_node_rows.append(row)
            edges.add("ICERIR", mevzuat_id(no), node_id)

    # ── ATIF_YAPAR ──
    node_ids = {n["id"] for n in nodes}
    atif_stats = {"kenar": 0, "madde_madde": 0, "madde_mevzuat": 0, "izlenmeyen_atif": 0}
    madde_edge_counts: dict[tuple[str, str], dict[str, Any]] = {}

    for row in madde_node_rows:
        own_no = int(row["mevzuat_no"])
        text = row.get("metin") or ""
        source_id = row["id"]

        # 1) Aynı kanun içi madde atıfları.
        for m in RE_AYNI_KANUN_MADDE.finditer(text):
            target_no = m.group("madde")
            if (own_no, target_no) not in madde_index:
                continue
            target_id = madde_id(own_no, target_no)
            if target_id == source_id:
                continue
            _record_atif(madde_edge_counts, source_id, target_id, "ayni_kanun_madde")

        # 2) Çapraz kanun + madde atıfları (hedef madde varsa madde->madde).
        covered: list[tuple[int, int]] = []
        for m in RE_CAPRAZ_KANUN_MADDE.finditer(text):
            law_no = int(m.group("no"))
            madde_no = m.group("madde")
            covered.append(m.span())
            if law_no not in TRACKED_LAW_NUMBERS:
                atif_stats["izlenmeyen_atif"] += 1
                continue
            if law_no == own_no:
                # Aynı kanun: madde düzeyi atıf yukarıdaki kurala bırakılır.
                continue
            if (law_no, madde_no) in madde_index:
                target_id = madde_id(law_no, madde_no)
                _record_atif(madde_edge_counts, source_id, target_id, "capraz_kanun_madde")
            else:
                target_id = mevzuat_id(law_no)
                _record_atif(madde_edge_counts, source_id, target_id, "capraz_kanun")

        # 3) Kanun düzeyi atıflar (çapraz madde kapsamındakiler hariç).
        for m in RE_KANUN.finditer(text):
            if any(start <= m.start() < end for start, end in covered):
                continue
            law_no = int(m.group("no"))
            if law_no not in TRACKED_LAW_NUMBERS:
                atif_stats["izlenmeyen_atif"] += 1
                continue
            if law_no == own_no:
                continue
            target_id = mevzuat_id(law_no)
            _record_atif(madde_edge_counts, source_id, target_id, "acik_kanun")

    for (source_id, target_id), meta in sorted(madde_edge_counts.items()):
        if target_id not in node_ids:
            continue
        edge_type_target = "madde" if target_id.startswith("tr:mevzuat:") and ":madde:" in target_id else "mevzuat"
        edges.add(
            "ATIF_YAPAR",
            source_id,
            target_id,
            adet=meta["adet"],
            yontemler=sorted(meta["yontemler"]),
            hedef_turu=edge_type_target,
        )
        atif_stats["kenar"] += 1
        atif_stats["madde_madde" if edge_type_target == "madde" else "madde_mevzuat"] += 1

    # ── Sıralama ve istatistik ──
    nodes.sort(key=lambda n: n["id"])
    edge_list = edges.sorted_edges()

    # Yineleme kontrolü.
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        duplicates = [i for i in set(ids) if ids.count(i) > 1]
        raise ValueError(f"Yinelenen düğüm kimliği: {duplicates[:5]}")

    data = GraphData(nodes=nodes, edges=edge_list)
    data.stats = compute_stats(data, config=config, ontology=ontology, belediye_turu_counts=belediye_turu_counts, atif_stats=atif_stats)
    return data


def _record_atif(
    store: dict[tuple[str, str], dict[str, Any]],
    source: str,
    target: str,
    method: str,
) -> None:
    key = (source, target)
    if key not in store:
        store[key] = {"adet": 0, "yontemler": set()}
    store[key]["adet"] += 1
    store[key]["yontemler"].add(method)


# ── İstatistik ──────────────────────────────────────────────────────────────


def compute_stats(
    data: GraphData,
    *,
    config: dict[str, Any],
    ontology: dict[str, Any],
    belediye_turu_counts: dict[str, int],
    atif_stats: dict[str, int],
) -> dict[str, Any]:
    nodes_by_type: dict[str, int] = {}
    for node in data.nodes:
        nodes_by_type[node["type"]] = nodes_by_type.get(node["type"], 0) + 1
    edges_by_type: dict[str, int] = {}
    for edge in data.edges:
        edges_by_type[edge["type"]] = edges_by_type.get(edge["type"], 0) + 1

    graph = nx.Graph()
    graph.add_nodes_from(n["id"] for n in data.nodes)
    graph.add_edges_from((e["source"], e["target"]) for e in data.edges)
    components = list(nx.connected_components(graph))
    largest = max((len(c) for c in components), default=0)
    isolated = sum(1 for n in graph.nodes if graph.degree(n) == 0)

    expected_belediye = ontology.get("node_types", {}).get("belediye", {}).get(
        "belediye_turu_taksonomisi", {}
    )
    invariant_checks = {
        "nodes_total": len(data.nodes),
        "edges_total": len(data.edges),
        "il": nodes_by_type.get("il"),
        "ilce": nodes_by_type.get("ilce"),
        "belediye": nodes_by_type.get("belediye"),
        "madde": nodes_by_type.get("madde"),
        "buyuksehir_ilce_belediyesi + ilce_belediyesi": belediye_turu_counts.get(
            "buyuksehir_ilce_belediyesi", 0
        )
        + belediye_turu_counts.get("ilce_belediyesi", 0),
    }

    return {
        "version": ontology.get("version"),
        "scope": ontology.get("scope", {}),
        "node_count": len(data.nodes),
        "edge_count": len(data.edges),
        "nodes_by_type": dict(sorted(nodes_by_type.items())),
        "edges_by_type": dict(sorted(edges_by_type.items())),
        "belediye_by_turu": dict(sorted(belediye_turu_counts.items())),
        "belediye_turu_beklenen": {
            k: v.get("beklenen") for k, v in sorted(expected_belediye.items())
        },
        "atif": dict(sorted(atif_stats.items())),
        "connectivity": {
            "weak_components": len(components),
            "largest_component": largest,
            "isolated_nodes": isolated,
        },
        "invariants": dict(sorted(invariant_checks.items())),
    }


# ── Yazma ───────────────────────────────────────────────────────────────────


def _jsonl_line(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write_graphml(
    nodes: Iterable[dict[str, Any]],
    edges: Iterable[dict[str, Any]],
    path: str | Path,
) -> Path:
    """Deterministik GraphML yazar (tüm öznitelikler string)."""
    nodes = list(nodes)
    edges = list(edges)
    node_keys = sorted({k for n in nodes for k in n if k != "id"})
    edge_keys = sorted({k for e in edges for k in e if k not in ("source", "target")})

    root = ET.Element(
        "graphml",
        {
            "xmlns": "http://graphml.graphdrawing.org/xmlns",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsi:schemaLocation": (
                "http://graphml.graphdrawing.org/xmlns "
                "http://graphml.graphdrawing.org/xmlns/1.0/graphml.xsd"
            ),
        },
    )
    for i, key in enumerate(node_keys):
        ET.SubElement(
            root,
            "key",
            {"id": f"dn{i}", "for": "node", "attr.name": key, "attr.type": "string"},
        )
    for i, key in enumerate(edge_keys):
        ET.SubElement(
            root,
            "key",
            {"id": f"de{i}", "for": "edge", "attr.name": key, "attr.type": "string"},
        )

    graph = ET.SubElement(root, "graph", {"id": "G", "edgedefault": "directed"})
    for node in nodes:
        node_el = ET.SubElement(graph, "node", {"id": node["id"]})
        for i, key in enumerate(node_keys):
            if key in node and node[key] is not None:
                data_el = ET.SubElement(node_el, "data", {"key": f"dn{i}"})
                data_el.text = _stringify(node[key])

    for idx, edge in enumerate(edges):
        edge_el = ET.SubElement(
            graph,
            "edge",
            {"id": f"e{idx}", "source": edge["source"], "target": edge["target"]},
        )
        for i, key in enumerate(edge_keys):
            if key in edge and edge[key] is not None:
                data_el = ET.SubElement(edge_el, "data", {"key": f"de{i}"})
                data_el.text = _stringify(edge[key])

    out = resolve_path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Platformdan bağımsız LF: ET.tostring bayt üretir; CRLF varsa normalize edilir.
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    payload = payload.replace(b"\r\n", b"\n")
    out.write_bytes(payload)
    return out


def write_graph_outputs(
    data: GraphData,
    out_dir: str | Path = "data/graph",
) -> dict[str, Path]:
    """nodes.jsonl, edges.jsonl, graph.graphml ve graph_stats.json yazar."""
    out = resolve_path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    nodes_path = out / "nodes.jsonl"
    with nodes_path.open("w", encoding="utf-8", newline="\n") as fh:
        for node in sorted(data.nodes, key=lambda n: n["id"]):
            fh.write(_jsonl_line(node) + "\n")

    edges_path = out / "edges.jsonl"
    with edges_path.open("w", encoding="utf-8", newline="\n") as fh:
        for edge in sorted(data.edges, key=_edge_key):
            fh.write(_jsonl_line(edge) + "\n")

    graphml_path = write_graphml(data.nodes, data.edges, out / "graph.graphml")
    stats_path = write_json(out / "graph_stats.json", data.stats)

    return {
        "nodes": nodes_path,
        "edges": edges_path,
        "graphml": graphml_path,
        "stats": stats_path,
    }
