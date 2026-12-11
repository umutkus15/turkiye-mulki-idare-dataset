"""Graf tabanlı deterministik soru-cevap üretimi.

`04_graph_to_qa.py` bu modülü çağırır. Üretim tamamen deterministiktir:
düğümler plaka koduna/ID'ye göre sıralı işlenir, her kaydın kimliği içerik
özetinden (SHA-256) türetilir ve çıktı `(kategori, id)` sırasına göre yazılır.

Kategoriler
-----------
* ``hop_1_factual``              : tek kenarlı olgusal sorular
* ``hop_2_comparative_status``   : büyükşehir / büyükşehir olmayan karşılaştırma
* ``hop_2_legislation``          : madde/fıkra/bent içerik soruları
* ``hop_3_multihop_synthesis``   : DAYANAK ve ATIF_YAPAR zincirleri
* ``negative_premise_control``   : yanlış öncüllü, gerekçeli düzeltme soruları

Kayıt şeması
------------
``id, question, answer, category, hop_count, is_negative_premise,
source_nodes, source_edges, legal_citations``
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from src.pipeline.common import read_json, resolve_path
from src.utils.tr_text import genitive_suffix, with_case

__all__ = [
    "CATEGORY_ORDER",
    "CATEGORY_HOP",
    "LAW_NAMES",
    "GraphIndex",
    "QAData",
    "build_qa",
    "load_graph",
    "make_record",
]

CATEGORY_ORDER: tuple[str, ...] = (
    "hop_1_factual",
    "hop_2_comparative_status",
    "hop_2_legislation",
    "hop_3_multihop_synthesis",
    "negative_premise_control",
)

CATEGORY_HOP: dict[str, int] = {
    "hop_1_factual": 1,
    "hop_2_comparative_status": 2,
    "hop_2_legislation": 2,
    "hop_3_multihop_synthesis": 3,
    "negative_premise_control": 2,
}

LAW_NAMES: dict[int, str] = {
    5442: "İl İdaresi Kanunu",
    5393: "Belediye Kanunu",
    5216: "Büyükşehir Belediyesi Kanunu",
    5302: "İl Özel İdaresi Kanunu",
    1: "1 No'lu Cumhurbaşkanlığı Kararnamesi",
}

BELEDIYE_TURU_ADI: dict[str, str] = {
    "buyuksehir_belediyesi": "büyükşehir belediyesi",
    "il_belediyesi": "il belediyesi",
    "buyuksehir_ilce_belediyesi": "büyükşehir ilçe belediyesi",
    "ilce_belediyesi": "ilçe belediyesi",
}

BELEDIYE_TURU_DAYANAK: dict[str, list[int]] = {
    "buyuksehir_belediyesi": [5216],
    "il_belediyesi": [5393],
    "buyuksehir_ilce_belediyesi": [5216, 5393],
    "ilce_belediyesi": [5393],
}

_ORDINALS = (
    "birinci", "ikinci", "üçüncü", "dördüncü", "beşinci",
    "altıncı", "yedinci", "sekizinci", "dokuzuncu", "onuncu",
)


def _ordinal(n: int) -> str:
    return _ORDINALS[n - 1] if 1 <= n <= len(_ORDINALS) else f"{n}."


def _kurum_dative(name: str) -> str:
    """Üçüncü tekil iyelik ekiyle biten kurum adlarına yönelme hâli ekler.

    ``Valiliği`` → ``Valiliğine``, ``Belediyesi`` → ``Belediyesine``,
    ``İdaresi`` → ``İdaresine``. Bu adlar iyelik eki taşıdığı için
    kaynaştırma harfi ``y`` değil ``n``'dir.
    """
    return f"{name}ne"

VALID_EDGE_TYPES = frozenset(
    {
        "ICERIR",
        "YONETIR",
        "HIYERARSIK_BAGLI",
        "BELEDIYESI",
        "BAGLI_BSB",
        "IL_OZEL_IDARESI_VAR",
        "DAYANAK",
        "ATIF_YAPAR",
    }
)

_WS_RE = re.compile(r"\s+")


# ── Yardımcılar ─────────────────────────────────────────────────────────────


def _clean(text: str) -> str:
    """Boşlukları tek boşluğa indirger; satır sonlarını kaldırır."""
    return _WS_RE.sub(" ", text).strip()


def cite(mevzuat_no: int, madde_no: str | None = None) -> dict[str, Any]:
    return {
        "mevzuat_no": int(mevzuat_no),
        "madde_no": madde_no,
        "ad": LAW_NAMES.get(int(mevzuat_no), f"{mevzuat_no} sayılı mevzuat"),
    }


def merge_citations(*groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tekrarları ayıklayıp deterministik sıralar."""
    seen: dict[tuple[int, str | None], dict[str, Any]] = {}
    for group in groups:
        for c in group:
            key = (int(c["mevzuat_no"]), c.get("madde_no"))
            seen.setdefault(key, c)
    return [seen[k] for k in sorted(seen, key=lambda x: (x[0], x[1] or ""))]


def make_record(
    *,
    category: str,
    question: str,
    answer: str,
    source_nodes: Iterable[str],
    source_edges: Iterable[str],
    legal_citations: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Şemaya uygun, deterministik kimlikli tek QA kaydı üretir."""
    question = _clean(question)
    answer = _clean(answer)
    nodes = sorted({n for n in source_nodes if n})
    edges = sorted({e for e in source_edges if e})
    hop = CATEGORY_HOP[category]
    payload = "|".join([category, question, answer, ",".join(nodes)])
    rid = "qa:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return {
        "id": rid,
        "question": question,
        "answer": answer,
        "category": category,
        "hop_count": hop,
        "is_negative_premise": category == "negative_premise_control",
        "source_nodes": nodes,
        "source_edges": edges,
        "legal_citations": list(legal_citations),
    }


def load_graph(
    nodes_path: str | Path = "data/graph/nodes.jsonl",
    edges_path: str | Path = "data/graph/edges.jsonl",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nodes: list[dict[str, Any]] = []
    with resolve_path(nodes_path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                nodes.append(json.loads(line))
    edges: list[dict[str, Any]] = []
    with resolve_path(edges_path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                edges.append(json.loads(line))
    return nodes, edges


# ── Grafik indeksi ──────────────────────────────────────────────────────────


@dataclass(slots=True)
class GraphIndex:
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    node_by_id: dict[str, dict[str, Any]] = field(init=False)
    out_edges: dict[str, list[dict[str, Any]]] = field(init=False)
    in_edges: dict[str, list[dict[str, Any]]] = field(init=False)
    by_type: dict[str, list[dict[str, Any]]] = field(init=False)

    def __post_init__(self) -> None:
        self.node_by_id = {n["id"]: n for n in self.nodes}
        self.out_edges = defaultdict(list)
        self.in_edges = defaultdict(list)
        for e in self.edges:
            self.out_edges[e["source"]].append(e)
            self.in_edges[e["target"]].append(e)
        self.by_type = defaultdict(list)
        for n in self.nodes:
            self.by_type[n["type"]].append(n)
        for key in self.by_type:
            self.by_type[key].sort(key=lambda n: n["id"])

    # ── temel erişimciler ──
    def node(self, node_id: str) -> dict[str, Any]:
        return self.node_by_id[node_id]

    def out(self, node_id: str, edge_type: str | None = None) -> list[dict[str, Any]]:
        items = self.out_edges.get(node_id, [])
        return [e for e in items if edge_type is None or e["type"] == edge_type]

    def inc(self, node_id: str, edge_type: str | None = None) -> list[dict[str, Any]]:
        items = self.in_edges.get(node_id, [])
        return [e for e in items if edge_type is None or e["type"] == edge_type]

    def children(self, node_id: str, edge_type: str) -> list[dict[str, Any]]:
        return [self.node(e["target"]) for e in self.out(node_id, edge_type)]

    def parent(self, node_id: str, edge_type: str) -> dict[str, Any] | None:
        edges = self.inc(node_id, edge_type)
        return self.node(edges[0]["source"]) if edges else None

    def of_type(self, node_type: str) -> list[dict[str, Any]]:
        return list(self.by_type.get(node_type, []))

    # ── alan indeksleri ──
    @property
    def iller(self) -> list[dict[str, Any]]:
        return sorted(self.of_type("il"), key=lambda n: n["plaka_kodu"])

    def bsb_iller(self) -> list[dict[str, Any]]:
        return [i for i in self.iller if i["is_buyuksehir"]]

    def diger_iller(self) -> list[dict[str, Any]]:
        return [i for i in self.iller if not i["is_buyuksehir"]]

    def ilceler_of(self, il_id: str) -> list[dict[str, Any]]:
        return sorted(self.children(il_id, "ICERIR"), key=lambda n: n["ad"])

    def belediyeler(self) -> list[dict[str, Any]]:
        return self.of_type("belediye")

    def belediye_by_tur(self, tur: str) -> list[dict[str, Any]]:
        return [b for b in self.belediyeler() if b["belediye_turu"] == tur]

    def mulki_amir(self, ilce: dict[str, Any]) -> dict[str, Any] | None:
        managers = [
            self.node(e["source"])
            for e in self.inc(ilce["id"], "YONETIR")
            if self.node(e["source"])["type"] in {"valilik", "kaymakamlik"}
        ]
        return managers[0] if managers else None

    def madde_of(self, mevzuat_no: int) -> list[dict[str, Any]]:
        maddeler = [n for n in self.of_type("madde") if n["mevzuat_no"] == mevzuat_no]
        return sorted(maddeler, key=lambda n: _madde_sort_key(n["madde_no"]))


def _madde_sort_key(madde_no: str) -> tuple[int, str]:
    base = madde_no.split("/")[0]
    try:
        return (int(base), madde_no)
    except ValueError:  # pragma: no cover - savunma
        return (9999, madde_no)


@dataclass(slots=True)
class QAData:
    records: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


# ═══════════════════════════════════════════════════════════════════════════
# hop_1_factual
# ═══════════════════════════════════════════════════════════════════════════


def _hop1(g: GraphIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # 0) Ülke -> il listesi
    iller = g.iller
    out.append(
        make_record(
            category="hop_1_factual",
            question="Türkiye'de kaç il bulunmaktadır ve iller hangileridir?",
            answer=(
                f"Türkiye'de {len(iller)} il bulunmaktadır: "
                + ", ".join(i["ad"] for i in iller)
                + "."
            ),
            source_nodes=["tr:ulke:tr", *[i["id"] for i in iller]],
            source_edges=["ICERIR"],
            legal_citations=[cite(5442)],
        )
    )

    # 1) İl -> ilçe listesi
    for il in g.iller:
        ilceler = g.ilceler_of(il["id"])
        adlar = ", ".join(i["ad"] for i in ilceler)
        out.append(
            make_record(
                category="hop_1_factual",
                question=f"{with_case(il['ad'], 'genitive')} ilçeleri hangileridir?",
                answer=f"{il['ad']} iline bağlı {len(ilceler)} ilçe bulunmaktadır: {adlar}.",
                source_nodes=[il["id"], *[i["id"] for i in ilceler]],
                source_edges=["ICERIR"],
                legal_citations=[cite(5442)],
            )
        )

    for ilce in g.of_type("ilce"):
        il = g.node(ilce["il_id"])

        # 2) İlçe -> bağlı olduğu il (bulunma hâli ile)
        out.append(
            make_record(
                category="hop_1_factual",
                question=f"{ilce['ad']} ({il['ad']}) hangi ilde yer alır?",
                answer=(
                    f"{ilce['ad']}, {with_case(il['ad'], 'locative')} yer alan bir ilçedir "
                    f"({il['ad']} iline bağlıdır)."
                ),
                source_nodes=[ilce["id"], il["id"]],
                source_edges=["ICERIR"],
                legal_citations=[cite(5442)],
            )
        )

        # 3) İlçe -> mülki amir
        amir = g.mulki_amir(ilce)
        if amir is None:
            continue
        if amir["type"] == "kaymakamlik":
            answer = (
                f"{ilce['ad']} ilçesinde kaymakamlık bulunur; ilçenin mülki amiri kaymakamdır "
                f"ve kaymakamlık {il['ad']} Valiliğine bağlıdır."
            )
        else:
            answer = (
                f"{ilce['ad']}, {il['ad']} ilinin merkez ilçesidir; burada kaymakamlık bulunmaz "
                f"ve ilçe doğrudan {il['ad']} Valiliği tarafından yönetilir."
            )
        out.append(
            make_record(
                category="hop_1_factual",
                question=f"{ilce['ad']} ({il['ad']}) ilçesinde mülki idarenin başı kimdir?",
                answer=answer,
                source_nodes=[ilce["id"], amir["id"]],
                source_edges=["YONETIR"],
                legal_citations=[cite(5442)],
            )
        )

    # 4-5) Belediye -> tür ve bağlı birim
    for bel in g.belediyeler():
        tur = bel["belediye_turu"]
        il = g.node(bel["il_id"])
        dayanak = [cite(no) for no in BELEDIYE_TURU_DAYANAK[tur]]
        out.append(
            make_record(
                category="hop_1_factual",
                question=(
                    f"{with_case(bel['ad'], 'genitive')} ({il['ad']}) türü nedir?"
                ),
                answer=(
                    f"{bel['ad']}, {BELEDIYE_TURU_ADI[tur]} statüsündedir."
                ),
                source_nodes=[bel["id"], bel["il_id"]],
                source_edges=["BELEDIYESI"],
                legal_citations=dayanak,
            )
        )

        target_edges = g.out(bel["id"], "BELEDIYESI")
        if target_edges:
            target = g.node(target_edges[0]["target"])
            if target["type"] == "il":
                answer = f"{bel['ad']}, {target['ad']} iline bağlı bir {BELEDIYE_TURU_ADI[tur]}dir."
                soru = f"{bel['ad']} ({il['ad']}) hangi ile bağlıdır?"
            else:
                answer = (
                    f"{bel['ad']}, {il['ad']} ilinin {target['ad']} ilçesine bağlı bir "
                    f"{BELEDIYE_TURU_ADI[tur]}dir."
                )
                soru = f"{bel['ad']} ({il['ad']}) hangi ilçeye bağlıdır?"
            out.append(
                make_record(
                    category="hop_1_factual",
                    question=soru,
                    answer=answer,
                    source_nodes=[bel["id"], target["id"]],
                    source_edges=["BELEDIYESI"],
                    legal_citations=dayanak,
                )
            )

    # 6-7) İl -> büyükşehir statüsü ve il özel idaresi varlığı
    for il in g.iller:
        if il["is_buyuksehir"]:
            bsb_answer = (
                f"Evet. {il['ad']}, 5216 sayılı Büyükşehir Belediyesi Kanunu kapsamında "
                f"büyükşehir statüsündedir ve ilde büyükşehir belediyesi bulunur."
            )
        else:
            bsb_answer = (
                f"Hayır. {il['ad']} büyükşehir değildir; ildeki belediye 5393 sayılı "
                f"Belediye Kanunu kapsamında il belediyesi statüsündedir."
            )
        out.append(
            make_record(
                category="hop_1_factual",
                question=f"{il['ad']} büyükşehir belediyesi statüsünde midir?",
                answer=bsb_answer,
                source_nodes=[il["id"]],
                source_edges=[],
                legal_citations=[cite(5216)] if il["is_buyuksehir"] else [cite(5393)],
            )
        )

        ozel_edges = [
            e
            for e in g.inc(il["id"], "IL_OZEL_IDARESI_VAR")
            if g.node(e["source"])["type"] == "il_ozel_idaresi"
        ]
        if ozel_edges:
            ozel = g.node(ozel_edges[0]["source"])
            ozel_answer = (
                f"Evet. {with_case(il['ad'], 'locative')} il özel idaresi bulunur; "
                f"{ozel['ad']}, 5302 sayılı İl Özel İdaresi Kanunu kapsamındadır."
            )
            ozel_cites = [cite(5302)]
        else:
            ozel_answer = (
                f"Hayır. {with_case(il['ad'], 'locative')} il özel idaresi bulunmaz; "
                f"büyükşehir statüsündeki illerde il özel idaresi kurulmaz (5216 sayılı Kanun)."
            )
            ozel_cites = [cite(5216), cite(5302)]
        out.append(
            make_record(
                category="hop_1_factual",
                question=f"{with_case(il['ad'], 'locative')} il özel idaresi bulunmakta mıdır?",
                answer=ozel_answer,
                source_nodes=[il["id"], *[e["source"] for e in ozel_edges]],
                source_edges=["IL_OZEL_IDARESI_VAR"],
                legal_citations=ozel_cites,
            )
        )

    return out


# ═══════════════════════════════════════════════════════════════════════════
# hop_2_comparative_status
# ═══════════════════════════════════════════════════════════════════════════


def _hop2_comparative(g: GraphIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    c = {tur: len(g.belediye_by_tur(tur)) for tur in BELEDIYE_TURU_ADI}
    bsb_iller = g.bsb_iller()
    diger_iller = g.diger_iller()

    out.append(
        make_record(
            category="hop_2_comparative_status",
            question="1003 belediyenin türlere göre dağılımı nasıldır?",
            answer=(
                f"Toplam 1003 belediye; {c['buyuksehir_belediyesi']} büyükşehir belediyesi, "
                f"{c['il_belediyesi']} il belediyesi, {c['buyuksehir_ilce_belediyesi']} "
                f"büyükşehir ilçe belediyesi ve {c['ilce_belediyesi']} ilçe belediyesinden oluşur."
            ),
            source_nodes=[b["id"] for b in g.belediyeler()],
            source_edges=["BELEDIYESI"],
            legal_citations=[cite(5216), cite(5393)],
        )
    )

    out.append(
        make_record(
            category="hop_2_comparative_status",
            question=(
                "Büyükşehir ilçe belediyeleri ile büyükşehir dışındaki ilçe belediyelerinin "
                "sayıları arasındaki fark nedir?"
            ),
            answer=(
                f"{c['buyuksehir_ilce_belediyesi']} büyükşehir ilçe belediyesi ile "
                f"{c['ilce_belediyesi']} ilçe belediyesi vardır; ikisinin toplamı 922'dir ve "
                "bu sayı kaymakamlık sayısıyla birebir örtüşür."
            ),
            source_nodes=[b["id"] for b in g.belediyeler()],
            source_edges=["BELEDIYESI", "BAGLI_BSB"],
            legal_citations=[cite(5216), cite(5393)],
        )
    )

    merkez_valilik = [
        i for i in g.of_type("ilce") if i["is_merkez_ilce"] and not i["has_kaymakamlik"]
    ]
    out.append(
        make_record(
            category="hop_2_comparative_status",
            question="973 ilçe ile 922 kaymakamlık arasındaki 51 farkın nedeni nedir?",
            answer=(
                f"Fark, kaymakamlığı bulunmayan {len(merkez_valilik)} il merkezi ilçesinden "
                "kaynaklanır. Büyükşehir olmayan illerde merkez ilçe doğrudan valilik "
                "tarafından yönetilir; bu ilçelerde kaymakamlık bulunmaz."
            ),
            source_nodes=[i["id"] for i in merkez_valilik]
            + [g.parent(i["id"], "ICERIR")["id"] for i in merkez_valilik],
            source_edges=["YONETIR", "ICERIR"],
            legal_citations=[cite(5442)],
        )
    )

    out.append(
        make_record(
            category="hop_2_comparative_status",
            question="İl özel idaresi hangi illerde bulunur, hangi illerde bulunmaz?",
            answer=(
                f"İl özel idaresi yalnızca büyükşehir olmayan {len(diger_iller)} ilde bulunur "
                f"(5302 sayılı Kanun). Büyükşehir statüsündeki {len(bsb_iller)} ilde ise il özel "
                "idaresi bulunmaz; bu illerde büyükşehir belediyesi ve ilçe belediyeleri görev yapar."
            ),
            source_nodes=[i["id"] for i in bsb_iller + diger_iller],
            source_edges=["IL_OZEL_IDARESI_VAR"],
            legal_citations=[cite(5302), cite(5216)],
        )
    )

    out.append(
        make_record(
            category="hop_2_comparative_status",
            question=(
                "Büyükşehir olan bir ilin merkez ilçesi ile büyükşehir olmayan bir ilin "
                "merkez ilçesi arasında yönetim farkı var mıdır?"
            ),
            answer=(
                "Evet. Büyükşehir statüsündeki illerde merkez ilçe dahil tüm ilçelerde "
                "kaymakamlık bulunur. Büyükşehir olmayan illerde ise merkez ilçede kaymakamlık "
                "bulunmaz ve ilçe doğrudan valilik tarafından yönetilir."
            ),
            source_nodes=[
                g.iller[0]["id"],
                g.of_type("ilce")[0]["id"],
            ],
            source_edges=["YONETIR"],
            legal_citations=[cite(5442), cite(5216)],
        )
    )

    # Deterministik il çiftleri: her büyükşehir ili bir büyükşehir olmayan ille eşlenir.
    for idx, bsb in enumerate(bsb_iller):
        diger = diger_iller[idx % len(diger_iller)]
        out.append(
            make_record(
                category="hop_2_comparative_status",
                question=(
                    f"{bsb['ad']} ile {with_case(diger['ad'], 'genitive')} yerel yönetim yapısı "
                    "bakımından temel farkı nedir?"
                ),
                answer=(
                    f"{bsb['ad']} büyükşehir statüsündedir: 5216 sayılı Kanun kapsamında "
                    "büyükşehir belediyesi bulunur, il özel idaresi yoktur ve tüm ilçelerinde "
                    f"kaymakamlık vardır. {diger['ad']} büyükşehir değildir: 5393 sayılı Kanun "
                    "kapsamında il belediyesi, 5302 sayılı Kanun kapsamında il özel idaresi "
                    "bulunur ve merkez ilçesi valilik tarafından yönetilir."
                ),
                source_nodes=[bsb["id"], diger["id"]],
                source_edges=["IL_OZEL_IDARESI_VAR", "YONETIR"],
                legal_citations=[cite(5216), cite(5393), cite(5302), cite(5442)],
            )
        )

    return out


# ═══════════════════════════════════════════════════════════════════════════
# hop_2_legislation
# ═══════════════════════════════════════════════════════════════════════════

_KEY_QUESTIONS: tuple[tuple[int, str, str, str], ...] = (
    (
        5393,
        "3",
        "5393 sayılı Belediye Kanunu'na göre belediyenin organları hangileridir?",
        "Belediyenin organları; belediye meclisi, belediye encümeni ve belediye başkanıdır.",
    ),
    (
        5216,
        "3",
        "5216 sayılı Kanun'a göre büyükşehir belediyesi nasıl tanımlanmıştır?",
        "Büyükşehir belediyesi; sınırları il mülki sınırı olan ve sınırları içindeki ilçe "
        "belediyeleri arasında koordinasyonu sağlayan, idari ve mali özerkliğe sahip kamu "
        "tüzel kişisidir.",
    ),
    (
        5302,
        "4",
        "5302 sayılı Kanun'a göre il özel idaresi nasıl kurulur?",
        "İl özel idaresi, ilin kurulmasına dair kanunla kurulur ve ilin kaldırılmasıyla "
        "tüzel kişiliği sona erer.",
    ),
)


def _hop2_legislation(g: GraphIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    mevzuat_by_no = {m["mevzuat_no"]: m for m in g.of_type("mevzuat")}

    for no, mevzuat in sorted(mevzuat_by_no.items()):
        law_name = mevzuat["ad"]
        for madde in g.madde_of(no):
            metin = _clean(madde["metin"])
            out.append(
                make_record(
                    category="hop_2_legislation",
                    question=(
                        f"{with_case(law_name, 'genitive')} {madde['madde_no']}. maddesi "
                        "hangi hükümleri içerir?"
                    ),
                    answer=metin,
                    source_nodes=[madde["id"], mevzuat["id"]],
                    source_edges=["ICERIR"],
                    legal_citations=[cite(no, madde["madde_no"])],
                )
            )

            # Bent düzeyi sorular
            bents = [b for b in madde.get("bent", []) if (b.get("metin") or "").strip()]
            key_counts: dict[tuple[Any, str], int] = {}
            for b in bents:
                key = (b.get("fikra"), (b.get("harf") or "?").lower())
                key_counts[key] = key_counts.get(key, 0) + 1
            seen: dict[tuple[Any, str], int] = {}
            for bent in bents:
                harf = bent.get("harf") or "?"
                fikra = bent.get("fikra")
                bent_metin = _clean(bent.get("metin") or "")
                key = (fikra, harf.lower())
                seen[key] = seen.get(key, 0) + 1
                duplicate = key_counts[key] > 1
                harf_label = (
                    f"{_ordinal(seen[key])} ({harf})" if duplicate else f"({harf})"
                )
                if fikra:
                    konum = (
                        f"{madde['madde_no']}. maddesinin ({fikra}) fıkrasının {harf_label} bendi"
                    )
                else:
                    konum = f"{madde['madde_no']}. maddesinin {harf_label} bendi"
                out.append(
                    make_record(
                        category="hop_2_legislation",
                        question=(
                            f"{with_case(law_name, 'genitive')} {konum} neyi hükme bağlar?"
                        ),
                        answer=bent_metin,
                        source_nodes=[madde["id"], mevzuat["id"]],
                        source_edges=["ICERIR"],
                        legal_citations=[cite(no, madde["madde_no"])],
                    )
                )

    # Elle doğrulanmış kilit sorular
    for no, madde_no, question, answer in _KEY_QUESTIONS:
        mevzuat = mevzuat_by_no[no]
        madde = next((m for m in g.madde_of(no) if m["madde_no"] == madde_no), None)
        if madde is None:
            continue
        out.append(
            make_record(
                category="hop_2_legislation",
                question=question,
                answer=answer,
                source_nodes=[madde["id"], mevzuat["id"]],
                source_edges=["ICERIR"],
                legal_citations=[cite(no, madde_no)],
            )
        )

    # CBK: iki genel müdürlüğün görev ve yetkileri (bent listesiyle)
    cbk = mevzuat_by_no.get(1)
    if cbk is not None:
        for madde_no, kurum in (
            ("257", "İller İdaresi Genel Müdürlüğü"),
            ("100", "Yerel Yönetimler Genel Müdürlüğü"),
        ):
            madde = next((m for m in g.madde_of(1) if m["madde_no"] == madde_no), None)
            if madde is None:
                continue
            bents = [b for b in madde.get("bent", []) if (b.get("metin") or "").strip()]
            liste = "; ".join(
                f"{b['harf']}) {_clean(b['metin'])}" for b in bents
            )
            out.append(
                make_record(
                    category="hop_2_legislation",
                    question=(
                        f"1 No'lu Cumhurbaşkanlığı Kararnamesi'nin {madde_no}. maddesine göre "
                        f"{kurum}{genitive_suffix(kurum)} görev ve yetkileri nelerdir?"
                    ),
                    answer=f"{kurum}{genitive_suffix(kurum)} görev ve yetkileri: {liste}",
                    source_nodes=[madde["id"], cbk["id"]],
                    source_edges=["ICERIR"],
                    legal_citations=[cite(1, madde_no)],
                )
            )

    return out


# ═══════════════════════════════════════════════════════════════════════════
# hop_3_multihop_synthesis
# ═══════════════════════════════════════════════════════════════════════════


def _hop3(g: GraphIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # 1) BŞB ilçe belediyesi -> BŞB -> DAYANAK
    for bel in g.belediye_by_tur("buyuksehir_ilce_belediyesi"):
        links = g.out(bel["id"], "BAGLI_BSB")
        if not links:
            continue
        bsb = g.node(links[0]["target"])
        il = g.node(bel["il_id"])
        dayanak = [g.node(e["target"]) for e in g.out(bsb["id"], "DAYANAK")]
        kanunlar = ", ".join(
            f"{d['mevzuat_no']} sayılı {d['ad']}" for d in dayanak
        )
        out.append(
            make_record(
                category="hop_3_multihop_synthesis",
                question=(
                    f"{bel['ad']} ({il['ad']}) hangi büyükşehir belediyesine bağlıdır ve o "
                    "belediyenin hukuki dayanağı hangi kanundur?"
                ),
                answer=(
                    f"{bel['ad']}, {_kurum_dative(bsb['ad'])} bağlıdır. {bsb['ad']}, "
                    f"{kanunlar} kapsamında kurulmuştur. Büyükşehir ilçe belediyeleri ise 5216 "
                    "ve 5393 sayılı Kanun hükümlerine tabidir."
                ),
                source_nodes=[bel["id"], bsb["id"], *[d["id"] for d in dayanak]],
                source_edges=["BAGLI_BSB", "DAYANAK"],
                legal_citations=[cite(5216), cite(5393)],
            )
        )

    # 2) Kaymakamlık -> valilik -> 5442
    for kay in g.of_type("kaymakamlik"):
        ilce = g.node(kay["ilce_id"])
        il = g.node(kay["il_id"])
        valilik = g.node(kay["valilik_id"])
        out.append(
            make_record(
                category="hop_3_multihop_synthesis",
                question=(
                    f"{kay['ad']} ({il['ad']}) hangi valiliğe bağlıdır ve bu hiyerarşinin "
                    "hukuki dayanağı nedir?"
                ),
                answer=(
                    f"{kay['ad']}, {_kurum_dative(valilik['ad'])} bağlıdır. {ilce['ad']} "
                    "ilçesinin mülki amiri kaymakamdır; kaymakamlık-valilik hiyerarşisi 5442 "
                    "sayılı İl İdaresi Kanunu'nda düzenlenmiştir."
                ),
                source_nodes=[kay["id"], valilik["id"], ilce["id"], il["id"]],
                source_edges=["HIYERARSIK_BAGLI", "YONETIR", "DAYANAK"],
                legal_citations=[cite(5442)],
            )
        )

    # 3) İl belediyesi + aynı ildeki il özel idaresi (5393 + 5302)
    for bel in g.belediye_by_tur("il_belediyesi"):
        il = g.node(bel["il_id"])
        ozel_edges = [
            e
            for e in g.inc(il["id"], "IL_OZEL_IDARESI_VAR")
            if g.node(e["source"])["type"] == "il_ozel_idaresi"
        ]
        if not ozel_edges:
            continue
        ozel = g.node(ozel_edges[0]["source"])
        out.append(
            make_record(
                category="hop_3_multihop_synthesis",
                question=(
                    f"{bel['ad']} ile {ozel['ad']} hangi kanunlara dayanır ve görev alanları "
                    "nasıl ayrışır?"
                ),
                answer=(
                    f"{bel['ad']} 5393 sayılı Belediye Kanunu'na, {ozel['ad']} ise 5302 sayılı "
                    "İl Özel İdaresi Kanunu'na dayanır. Belediye mahalli müşterek ihtiyaçlara "
                    "yönelik hizmetleri yürütürken il özel idaresi il düzeyinde görev yapar."
                ),
                source_nodes=[bel["id"], ozel["id"], il["id"]],
                source_edges=["BELEDIYESI", "IL_OZEL_IDARESI_VAR", "DAYANAK"],
                legal_citations=[cite(5393), cite(5302)],
            )
        )

    # 4) Büyükşehir ili: BŞB dayanağı + il özel idaresinin yokluğu
    for bsb in g.belediye_by_tur("buyuksehir_belediyesi"):
        il = g.node(bsb["il_id"])
        out.append(
            make_record(
                category="hop_3_multihop_synthesis",
                question=(
                    f"{bsb['ad']} hangi kanuna dayanır ve aynı ilde il özel idaresi bulunur mu?"
                ),
                answer=(
                    f"{bsb['ad']}, 5216 sayılı Büyükşehir Belediyesi Kanunu'na dayanır. "
                    f"{il['ad']} büyükşehir statüsünde olduğu için bu ilde il özel idaresi "
                    "bulunmaz (5302 sayılı Kanun kapsamı dışındadır)."
                ),
                source_nodes=[bsb["id"], il["id"]],
                source_edges=["DAYANAK", "IL_OZEL_IDARESI_VAR"],
                legal_citations=[cite(5216), cite(5302)],
            )
        )

    # 5) ATIF_YAPAR zincirleri (kaynak madde başına tek kayıt)
    atif_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in g.edges:
        if edge["type"] == "ATIF_YAPAR":
            atif_by_source[edge["source"]].append(edge)

    for src_id in sorted(atif_by_source):
        src = g.node(src_id)
        src_law = g.node(src["mevzuat_id"])
        targets = sorted(atif_by_source[src_id], key=lambda e: e["target"])
        phrases: list[str] = []
        nodes: list[str] = [src["id"], src_law["id"]]
        cites: list[dict[str, Any]] = [cite(src_law["mevzuat_no"], src["madde_no"])]
        for edge in targets:
            tgt = g.node(edge["target"])
            nodes.append(tgt["id"])
            if tgt["type"] == "madde":
                tgt_law = g.node(tgt["mevzuat_id"])
                phrases.append(f"{tgt_law['ad']} m.{tgt['madde_no']}")
                cites.append(cite(tgt_law["mevzuat_no"], tgt["madde_no"]))
            else:
                phrases.append(f"{tgt['mevzuat_no']} sayılı {tgt['ad']}")
                cites.append(cite(tgt["mevzuat_no"]))
        out.append(
            make_record(
                category="hop_3_multihop_synthesis",
                question=(
                    f"{with_case(src_law['ad'], 'genitive')} {src['madde_no']}. maddesi hangi "
                    "hükümlere atıf yapar?"
                ),
                answer=(
                    f"{src_law['ad']} m.{src['madde_no']}, şu hükümlere atıf yapar: "
                    + "; ".join(phrases)
                    + "."
                ),
                source_nodes=nodes,
                source_edges=["ATIF_YAPAR"],
                legal_citations=merge_citations(cites),
            )
        )

    return out


# ═══════════════════════════════════════════════════════════════════════════
# negative_premise_control
# ═══════════════════════════════════════════════════════════════════════════


def _negative(g: GraphIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # Büyükşehir ilde il özel idaresi var mı? (30)
    for il in g.bsb_iller():
        out.append(
            make_record(
                category="negative_premise_control",
                question=(
                    f"{with_case(il['ad'], 'locative')} il özel idaresi bulunduğu söylenebilir mi?"
                ),
                answer=(
                    f"Hayır. {il['ad']} büyükşehir statüsündedir; büyükşehir bulunan illerde "
                    "il özel idaresi kurulmaz (5216 sayılı Kanun). Bu illerde yerel hizmetler "
                    "büyükşehir ve ilçe belediyeleri eliyle yürütülür."
                ),
                source_nodes=[il["id"]],
                source_edges=["IL_OZEL_IDARESI_VAR"],
                legal_citations=[cite(5216), cite(5302)],
            )
        )

    # Büyükşehir olmayan ilin merkez ilçesinde kaymakamlık var mı? (51)
    for il in g.diger_iller():
        merkez = next(
            (i for i in g.ilceler_of(il["id"]) if i["is_merkez_ilce"]), None
        )
        if merkez is None:
            continue
        out.append(
            make_record(
                category="negative_premise_control",
                question=(
                    f"{with_case(il['ad'], 'genitive')} merkez ilçesinde kaymakamlık bulunduğu "
                    "söylenebilir mi?"
                ),
                answer=(
                    f"Hayır. {il['ad']} büyükşehir değildir; {merkez['ad']} merkez ilçesi "
                    f"doğrudan {il['ad']} Valiliği tarafından yönetilir ve bu ilçede kaymakamlık "
                    "bulunmaz (5442 sayılı İl İdaresi Kanunu)."
                ),
                source_nodes=[il["id"], merkez["id"]],
                source_edges=["YONETIR"],
                legal_citations=[cite(5442)],
            )
        )

    # Belde belediyesi yanılgısı (büyükşehir örneği)
    ilk_bsb = g.bsb_iller()[0]
    out.append(
        make_record(
            category="negative_premise_control",
            question=f"{with_case(ilk_bsb['ad'], 'locative')} belde belediyesi bulunur mu?",
            answer=(
                f"Hayır. {ilk_bsb['ad']} büyükşehir statüsündedir; büyükşehirlerde belde "
                "belediyesi bulunmaz (5216 sayılı Kanun). Ayrıca bu veri setinin v0.1.0 kapsamı "
                "il ve ilçe düzeyi belediyelerle sınırlıdır."
            ),
            source_nodes=[ilk_bsb["id"]],
            source_edges=[],
            legal_citations=[cite(5216)],
        )
    )

    # Büyükşehir olmayan ilde büyükşehir ilçe belediyesi yanılgısı
    ilk_diger = g.diger_iller()[0]
    out.append(
        make_record(
            category="negative_premise_control",
            question=(
                f"{with_case(ilk_diger['ad'], 'locative')} büyükşehir ilçe belediyesi bulunduğu "
                "söylenebilir mi?"
            ),
            answer=(
                f"Hayır. {ilk_diger['ad']} büyükşehir değildir; büyükşehir ilçe belediyesi "
                "yalnızca büyükşehir statüsündeki illerde bulunur ve 5216 sayılı Kanun "
                "kapsamındadır. Bu ildeki belediyeler 5393 sayılı Kanun'a tabidir."
            ),
            source_nodes=[ilk_diger["id"]],
            source_edges=[],
            legal_citations=[cite(5216), cite(5393)],
        )
    )

    return out


# ═══════════════════════════════════════════════════════════════════════════
# Ana akış
# ═══════════════════════════════════════════════════════════════════════════


def _dedupe(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """ID ve normalize edilmiş soru bazında tekilleştirir (deterministik)."""
    by_id: dict[str, dict[str, Any]] = {}
    seen_questions: dict[str, str] = {}
    dup_id = 0
    dup_question = 0
    for rec in records:
        if rec["id"] in by_id:
            dup_id += 1
            continue
        qkey = _WS_RE.sub(" ", rec["question"]).strip().lower()
        if qkey in seen_questions:
            dup_question += 1
            continue
        seen_questions[qkey] = rec["id"]
        by_id[rec["id"]] = rec
    return list(by_id.values()), {
        "duplicate_id": dup_id,
        "duplicate_question": dup_question,
    }


def build_qa(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> QAData:
    g = GraphIndex(nodes, edges)
    raw: list[dict[str, Any]] = []
    raw.extend(_hop1(g))
    raw.extend(_hop2_comparative(g))
    raw.extend(_hop2_legislation(g))
    raw.extend(_hop3(g))
    raw.extend(_negative(g))

    records, dup = _dedupe(raw)
    records.sort(key=lambda r: (CATEGORY_ORDER.index(r["category"]), r["id"]))

    by_cat = defaultdict(int)
    by_hop = defaultdict(int)
    for r in records:
        by_cat[r["category"]] += 1
        by_hop[r["hop_count"]] += 1

    q_lens = [len(r["question"]) for r in records]
    a_lens = [len(r["answer"]) for r in records]
    used_nodes = {n for r in records for n in r["source_nodes"]}
    cited_laws = {c["mevzuat_no"] for r in records for c in r["legal_citations"]}

    stats = {
        "stage": "04_graph_to_qa",
        "total": len(records),
        "by_category": {k: by_cat.get(k, 0) for k in CATEGORY_ORDER},
        "by_hop_count": {str(k): by_hop.get(k, 0) for k in (1, 2, 3)},
        "negative_premise": sum(1 for r in records if r["is_negative_premise"]),
        "duplicates_removed": dup,
        "source_graph": {
            "nodes": len(nodes),
            "edges": len(edges),
            "nodes_referenced": len(used_nodes),
            "node_coverage_ratio": round(len(used_nodes) / len(nodes), 4),
        },
        "legal_citations": {
            "distinct_laws": sorted(cited_laws),
            "records_with_citation": sum(1 for r in records if r["legal_citations"]),
        },
        "lengths": {
            "question_avg": round(sum(q_lens) / len(q_lens), 1) if q_lens else 0,
            "answer_avg": round(sum(a_lens) / len(a_lens), 1) if a_lens else 0,
            "answer_max": max(a_lens) if a_lens else 0,
        },
    }
    return QAData(records=records, stats=stats)
