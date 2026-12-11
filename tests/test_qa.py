"""QA üretimi ve master paketleme testleri (04 + 05).

Ağa çıkmaz; `data/graph` ve `data/qa` çıktıları üzerinden doğrular.
Grafik yoksa testler atlanır.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GRAPH_DIR = ROOT / "data" / "graph"
QA_DIR = ROOT / "data" / "qa"

sys.path.insert(0, str(ROOT))

from src.pipeline.master_builder import (  # noqa: E402
    MASTER_FIELDS,
    SPLIT_SEED,
    assign_splits,
    build_master,
    dedupe_records,
    load_qa_records,
)
from src.pipeline.qa_builder import (  # noqa: E402
    CATEGORY_HOP,
    CATEGORY_ORDER,
    GraphIndex,
    build_qa,
    make_record,
)
from src.validators.qa_invariants import (  # noqa: E402
    ALLOWED_SPLITS,
    REQUIRED_FIELDS,
    validate_master,
    validate_qa,
)

pytestmark = pytest.mark.skipif(
    not (GRAPH_DIR / "nodes.jsonl").exists(),
    reason="data/graph yok — 03_graphify çalıştırılmalı",
)


# ── Fixture'lar ─────────────────────────────────────────────────────────────


def _read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@pytest.fixture(scope="module")
def nodes() -> list[dict]:
    return _read_jsonl(GRAPH_DIR / "nodes.jsonl")


@pytest.fixture(scope="module")
def edges() -> list[dict]:
    return _read_jsonl(GRAPH_DIR / "edges.jsonl")


@pytest.fixture(scope="module")
def node_ids(nodes: list[dict]) -> set[str]:
    return {n["id"] for n in nodes}


@pytest.fixture(scope="module")
def qa() -> list[dict]:
    return _read_jsonl(QA_DIR / "qa.jsonl")


@pytest.fixture(scope="module")
def master() -> list[dict]:
    return _read_jsonl(QA_DIR / "master_qa.jsonl")


@pytest.fixture(scope="module")
def qa_stats() -> dict:
    return json.loads((QA_DIR / "qa_stats.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def gen_stats() -> dict:
    return json.loads((QA_DIR / "qa_generation_stats.json").read_text(encoding="utf-8"))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


# ═══════════════════════════════════════════════════════════════════════════
# 04 — QA üretimi
# ═══════════════════════════════════════════════════════════════════════════


class TestRecordSchema:
    def test_required_fields(self, qa: list[dict]) -> None:
        for rec in qa:
            assert set(REQUIRED_FIELDS) <= set(rec), rec["id"]

    def test_field_types(self, qa: list[dict]) -> None:
        for rec in qa:
            assert isinstance(rec["id"], str) and rec["id"].startswith("qa:")
            assert isinstance(rec["question"], str) and rec["question"].strip()
            assert isinstance(rec["answer"], str) and rec["answer"].strip()
            assert rec["category"] in CATEGORY_HOP
            assert isinstance(rec["hop_count"], int)
            assert isinstance(rec["is_negative_premise"], bool)
            assert isinstance(rec["source_nodes"], list)
            assert isinstance(rec["source_edges"], list)
            assert isinstance(rec["legal_citations"], list)

    def test_question_mark(self, qa: list[dict]) -> None:
        bad = [r["id"] for r in qa if not r["question"].rstrip().endswith("?")]
        assert bad == []

    def test_no_double_spaces(self, qa: list[dict]) -> None:
        bad = [r["id"] for r in qa if "  " in r["question"] or "  " in r["answer"]]
        assert bad == []

    def test_hop_matches_category(self, qa: list[dict]) -> None:
        for rec in qa:
            assert rec["hop_count"] == CATEGORY_HOP[rec["category"]], rec["id"]

    def test_negative_flag(self, qa: list[dict]) -> None:
        for rec in qa:
            assert rec["is_negative_premise"] == (
                rec["category"] == "negative_premise_control"
            )


class TestRecordIntegrity:
    def test_ids_unique(self, qa: list[dict]) -> None:
        ids = [r["id"] for r in qa]
        assert len(ids) == len(set(ids))

    def test_questions_unique(self, qa: list[dict]) -> None:
        qs = [_norm(r["question"]) for r in qa]
        dups = [q for q, c in Counter(qs).items() if c > 1]
        assert dups == []

    def test_no_orphan_nodes(self, qa: list[dict], node_ids: set[str]) -> None:
        orphans = [(r["id"], n) for r in qa for n in r["source_nodes"] if n not in node_ids]
        assert orphans == []

    def test_source_nodes_non_empty_and_unique(self, qa: list[dict]) -> None:
        for rec in qa:
            assert rec["source_nodes"]
            assert len(rec["source_nodes"]) == len(set(rec["source_nodes"]))

    def test_edge_types_valid(self, qa: list[dict]) -> None:
        valid = {
            "ICERIR", "YONETIR", "HIYERARSIK_BAGLI", "BELEDIYESI",
            "BAGLI_BSB", "IL_OZEL_IDARESI_VAR", "DAYANAK", "ATIF_YAPAR",
        }
        bad = [(r["id"], e) for r in qa for e in r["source_edges"] if e not in valid]
        assert bad == []

    def test_every_record_has_citation(self, qa: list[dict]) -> None:
        missing = [r["id"] for r in qa if not r["legal_citations"]]
        assert missing == []

    def test_citations_are_known_laws(self, qa: list[dict]) -> None:
        for rec in qa:
            for c in rec["legal_citations"]:
                assert c["mevzuat_no"] in {5442, 5393, 5216, 5302, 1}, rec["id"]
                assert "ad" in c

    def test_validator_ok(self, qa: list[dict], node_ids: set[str]) -> None:
        report = validate_qa(qa, node_ids=node_ids)
        assert report.ok, [c.to_dict() for c in report.failures]


class TestCoverage:
    def test_all_categories_present(self, qa: list[dict]) -> None:
        counts = Counter(r["category"] for r in qa)
        for cat in CATEGORY_ORDER:
            assert counts[cat] > 0, cat

    def test_node_coverage_complete(self, qa: list[dict], node_ids: set[str]) -> None:
        referenced = {n for r in qa for n in r["source_nodes"]}
        assert node_ids - referenced == set()

    def test_hops_present(self, qa: list[dict]) -> None:
        hops = Counter(r["hop_count"] for r in qa)
        assert set(hops) == {1, 2, 3}

    def test_negative_premise_count(self, qa: list[dict]) -> None:
        neg = [r for r in qa if r["is_negative_premise"]]
        # 30 büyükşehir + 51 merkez ilçe + 2 kontrol = 83
        assert len(neg) == 83

    def test_comparative_mentions_counts(self, qa: list[dict]) -> None:
        comparative = [r for r in qa if r["category"] == "hop_2_comparative_status"]
        joined = " ".join(r["answer"] for r in comparative)
        assert "519" in joined and "403" in joined and "922" in joined

    def test_legislation_all_laws(self, qa: list[dict]) -> None:
        laws = {
            c["mevzuat_no"]
            for r in qa
            if r["category"] == "hop_2_legislation"
            for c in r["legal_citations"]
        }
        assert laws == {5442, 5393, 5216, 5302, 1}

    def test_cbk_gm_questions(self, qa: list[dict]) -> None:
        cbk = [
            r for r in qa
            if r["category"] == "hop_2_legislation"
            and any(c["mevzuat_no"] == 1 for c in r["legal_citations"])
        ]
        assert any("İller İdaresi Genel Müdürlüğü" in r["question"] for r in cbk)
        assert any("Yerel Yönetimler Genel Müdürlüğü" in r["question"] for r in cbk)

    def test_multihop_uses_atif_and_dayanak(self, qa: list[dict]) -> None:
        edges_used = {e for r in qa for e in r["source_edges"]}
        assert {"ATIF_YAPAR", "DAYANAK"} <= edges_used

    def test_generation_stats_consistent(self, gen_stats: dict, qa: list[dict]) -> None:
        assert gen_stats["total"] == len(qa)
        assert gen_stats["duplicates_removed"]["duplicate_question"] == 0
        assert sum(gen_stats["by_category"].values()) == len(qa)


# ═══════════════════════════════════════════════════════════════════════════
# Soru/cevap içerik kalitesi
# ═══════════════════════════════════════════════════════════════════════════


class TestLanguageQuality:
    def test_no_known_suffix_errors(self, qa: list[dict]) -> None:
        """'Kars'da', 'Ürgüp'da' gibi yaygın hatalar üretilmemeli."""
        bad_patterns = [
            r"\bKars'da\b", r"\bÜrgüp'da\b", r"\bMuş'da\b",
            r"\bUşak'da\b", r"\bSinop'da\b", r"\bTunceli'da\b",
        ]
        joined = "\n".join(r["question"] + "\n" + r["answer"] for r in qa)
        for pattern in bad_patterns:
            assert not re.search(pattern, joined), pattern

    def test_no_double_suffix_artifacts(self, qa: list[dict]) -> None:
        """'Valiliği'ye' gibi hatalı kaynaştırma olmamalı."""
        bad = re.findall(r"(?:Valiliği|Belediyesi|İdaresi)'[yn]", "\n".join(
            r["answer"] for r in qa
        ))
        assert bad == []

    def test_no_broken_word_glue(self, qa: list[dict]) -> None:
        """'Belediyesinene', 'Valiliğinene' gibi tekrarlar olmamalı."""
        assert not re.search(r"ne(?:ne|ye|ya)\b", "\n".join(r["answer"] for r in qa))

    def test_locative_before_yer_alir(self, qa: list[dict]) -> None:
        for rec in qa:
            if "yer alan bir ilçedir" in rec["answer"]:
                assert re.search(r"'[dt][ae] yer alan", rec["answer"]), rec["id"]


# ═══════════════════════════════════════════════════════════════════════════
# Deterministik üretim
# ═══════════════════════════════════════════════════════════════════════════


class TestDeterminism:
    def test_build_reproducible(self, nodes: list[dict], edges: list[dict]) -> None:
        first = build_qa(nodes, edges)
        second = build_qa(nodes, edges)
        assert first.records == second.records
        assert first.stats == second.stats

    def test_disk_matches_memory(self, nodes: list[dict], edges: list[dict], qa: list[dict]) -> None:
        built = build_qa(nodes, edges)
        assert built.records == qa

    def test_no_timestamp(self) -> None:
        gen = (QA_DIR / "qa_generation_stats.json").read_text(encoding="utf-8")
        stats = (QA_DIR / "qa_stats.json").read_text(encoding="utf-8")
        for text in (gen, stats):
            assert "generated_at" not in text
            assert "timestamp" not in text.lower()


class TestMakeRecord:
    def test_id_is_content_hash(self) -> None:
        rec = make_record(
            category="hop_1_factual",
            question="Soru?",
            answer="Cevap.",
            source_nodes=["tr:il:06"],
            source_edges=["ICERIR"],
            legal_citations=[{"mevzuat_no": 5442, "madde_no": None, "ad": "İl İdaresi Kanunu"}],
        )
        assert len(rec["id"]) == len("qa:") + 16

    def test_same_content_same_id(self) -> None:
        kwargs = dict(
            category="hop_1_factual",
            question="Soru?",
            answer="Cevap.",
            source_nodes=["tr:il:06"],
            source_edges=[],
            legal_citations=[],
        )
        assert make_record(**kwargs)["id"] == make_record(**kwargs)["id"]

    def test_different_content_different_id(self) -> None:
        base = dict(
            category="hop_1_factual", answer="Cevap.", source_nodes=["tr:il:06"],
            source_edges=[], legal_citations=[],
        )
        a = make_record(question="Soru A?", **base)
        b = make_record(question="Soru B?", **base)
        assert a["id"] != b["id"]

    def test_nodes_and_edges_deduped_sorted(self) -> None:
        rec = make_record(
            category="hop_1_factual",
            question="S?",
            answer="C.",
            source_nodes=["tr:il:39", "tr:il:06", "tr:il:06"],
            source_edges=["YONETIR", "ICERIR", "ICERIR"],
            legal_citations=[],
        )
        assert rec["source_nodes"] == ["tr:il:06", "tr:il:39"]
        assert rec["source_edges"] == ["ICERIR", "YONETIR"]

    def test_whitespace_normalized(self) -> None:
        rec = make_record(
            category="hop_1_factual",
            question="Çok   boşluklu \n soru?",
            answer="Cevap  metni\nvar.",
            source_nodes=["tr:il:06"],
            source_edges=[],
            legal_citations=[],
        )
        assert rec["question"] == "Çok boşluklu soru?"
        assert rec["answer"] == "Cevap metni var."


# ═══════════════════════════════════════════════════════════════════════════
# 05 — Master paketleme
# ═══════════════════════════════════════════════════════════════════════════


class TestDedupe:
    def test_removes_duplicate_ids(self) -> None:
        rec = {"id": "qa:x", "question": "S?", "answer": "C.", "category": "hop_1_factual"}
        kept, stats = dedupe_records([rec, dict(rec)])
        assert len(kept) == 1
        assert stats["duplicate_id"] == 1

    def test_removes_duplicate_questions(self) -> None:
        a = {"id": "qa:a", "question": "Aynı  soru?", "answer": "C1.", "category": "hop_1_factual"}
        b = {"id": "qa:b", "question": "aynı soru?", "answer": "C2.", "category": "hop_1_factual"}
        kept, stats = dedupe_records([a, b])
        assert len(kept) == 1
        assert stats["duplicate_question"] == 1

    def test_removes_duplicate_qa_pairs(self) -> None:
        """Aynı cevap farklı sorularda meşrudur; yalnızca raporlanır."""
        a = {"id": "qa:a", "question": "S1?", "answer": "Aynı cevap.", "category": "hop_1_factual"}
        b = {"id": "qa:b", "question": "S2?", "answer": "aynı cevap.", "category": "hop_1_factual"}
        kept, stats = dedupe_records([a, b])
        assert len(kept) == 2
        assert stats["shared_answer_records"] == 2

    def test_keeps_distinct(self) -> None:
        recs = [
            {"id": f"qa:{i}", "question": f"Soru {i}?", "answer": f"Cevap {i}.", "category": "hop_1_factual"}
            for i in range(5)
        ]
        kept, stats = dedupe_records(recs)
        assert len(kept) == 5
        assert stats["kept"] == 5

    def test_idempotent(self, qa: list[dict]) -> None:
        once, _ = dedupe_records(qa)
        twice, stats = dedupe_records(once)
        assert len(twice) == len(once)
        assert stats["duplicate_id"] == 0
        assert stats["duplicate_question"] == 0


class TestSplit:
    def _recs(self, n: int, category: str) -> list[dict]:
        return [
            {"id": f"qa:{category}:{i}", "question": f"S{i}?", "answer": f"C{i}.",
             "category": category, "hop_count": CATEGORY_HOP[category],
             "is_negative_premise": False, "source_nodes": [], "source_edges": [],
             "legal_citations": []}
            for i in range(n)
        ]

    def test_ratio(self) -> None:
        recs = self._recs(1000, "hop_1_factual")
        out = assign_splits(recs)
        counts = Counter(r["split"] for r in out)
        assert abs(counts["train"] / 1000 - 0.8) < 0.02
        assert abs(counts["validation"] / 1000 - 0.1) < 0.02
        assert abs(counts["test"] / 1000 - 0.1) < 0.02

    def test_deterministic(self) -> None:
        recs = self._recs(100, "hop_1_factual")
        a = assign_splits(recs, seed=SPLIT_SEED)
        b = assign_splits(list(reversed(recs)), seed=SPLIT_SEED)
        assert {r["id"]: r["split"] for r in a} == {r["id"]: r["split"] for r in b}

    def test_seed_changes_assignment(self) -> None:
        recs = self._recs(100, "hop_1_factual")
        a = {r["id"]: r["split"] for r in assign_splits(recs, seed=1)}
        b = {r["id"]: r["split"] for r in assign_splits(recs, seed=2)}
        assert a != b

    def test_small_category_has_all_splits(self) -> None:
        out = assign_splits(self._recs(3, "negative_premise_control"))
        assert {r["split"] for r in out} == {"train", "validation", "test"}

    def test_all_assigned(self) -> None:
        recs = self._recs(50, "hop_1_factual")
        out = assign_splits(recs)
        assert len(out) == 50
        assert all(r["split"] in ALLOWED_SPLITS for r in out)

    def test_stratified_by_category(self) -> None:
        recs = self._recs(200, "hop_1_factual") + self._recs(100, "hop_2_legislation")
        out = assign_splits(recs)
        for cat in ("hop_1_factual", "hop_2_legislation"):
            cat_recs = [r for r in out if r["category"] == cat]
            splits = {r["split"] for r in cat_recs}
            assert splits == ALLOWED_SPLITS, cat

    def test_invalid_ratios(self) -> None:
        with pytest.raises(ValueError):
            assign_splits(self._recs(10, "hop_1_factual"), ratios={"train": 0.5})


class TestMasterOutput:
    def test_schema(self, master: list[dict]) -> None:
        for rec in master:
            assert set(MASTER_FIELDS) <= set(rec)

    def test_split_values(self, master: list[dict]) -> None:
        assert {r["split"] for r in master} == ALLOWED_SPLITS

    def test_split_ratio(self, master: list[dict]) -> None:
        total = len(master)
        counts = Counter(r["split"] for r in master)
        assert abs(counts["train"] / total - 0.8) < 0.02
        assert abs(counts["validation"] / total - 0.1) < 0.02
        assert abs(counts["test"] / total - 0.1) < 0.02

    def test_master_covers_all_qa(self, master: list[dict], qa: list[dict]) -> None:
        assert {r["id"] for r in master} == {r["id"] for r in qa}

    def test_no_orphan_references(self, master: list[dict], node_ids: set[str]) -> None:
        orphans = [(r["id"], n) for r in master for n in r["source_nodes"] if n not in node_ids]
        assert orphans == []

    def test_split_files_consistent(self, master: list[dict]) -> None:
        for split in ALLOWED_SPLITS:
            subset = _read_jsonl(QA_DIR / f"{split}.jsonl")
            expected = [r for r in master if r["split"] == split]
            assert {r["id"] for r in subset} == {r["id"] for r in expected}
            assert all(r["split"] == split for r in subset)

    def test_validator_ok(self, master: list[dict], node_ids: set[str]) -> None:
        report = validate_master(master, node_ids=node_ids)
        assert report.ok, [c.to_dict() for c in report.failures]

    def test_stats_consistent(self, qa_stats: dict, master: list[dict]) -> None:
        assert qa_stats["splits"]["total"] == len(master)
        assert qa_stats["integrity"]["orphan_node_references"] == 0
        assert qa_stats["seed"] == SPLIT_SEED
        assert sum(qa_stats["splits"]["by_split"].values()) == len(master)

    def test_deterministic_build(self, qa: list[dict], node_ids: set[str]) -> None:
        a = build_master(qa, node_ids=node_ids)
        b = build_master(list(reversed(qa)), node_ids=node_ids)
        assert a["stats"]["content_hash"] == b["stats"]["content_hash"]
        assert {r["id"]: r["split"] for r in a["records"]} == {
            r["id"]: r["split"] for r in b["records"]
        }

    def test_no_timestamp_in_stats(self) -> None:
        text = (QA_DIR / "qa_stats.json").read_text(encoding="utf-8")
        assert "generated_at" not in text
        assert "timestamp" not in text.lower()


class TestContentHash:
    """content_hash metin duyarlı olmalı: id|split|question|answer."""

    BASE = {"id": "qa:1", "split": "train", "question": "Soru?", "answer": "Cevap."}

    def test_same_content_same_hash(self) -> None:
        from src.pipeline.master_builder import master_hash

        assert master_hash([self.BASE]) == master_hash([dict(self.BASE)])

    def test_answer_change_detected(self) -> None:
        from src.pipeline.master_builder import master_hash

        assert master_hash([self.BASE]) != master_hash([{**self.BASE, "answer": "Farklı."}])

    def test_question_change_detected(self) -> None:
        from src.pipeline.master_builder import master_hash

        assert master_hash([self.BASE]) != master_hash([{**self.BASE, "question": "Başka?"}])

    def test_split_change_detected(self) -> None:
        from src.pipeline.master_builder import master_hash

        assert master_hash([self.BASE]) != master_hash([{**self.BASE, "split": "test"}])

    def test_whitespace_normalized(self) -> None:
        from src.pipeline.master_builder import master_hash

        assert master_hash([self.BASE]) == master_hash([{**self.BASE, "answer": "Cevap.   "}])

    def test_order_independent(self) -> None:
        from src.pipeline.master_builder import master_hash

        a = {**self.BASE, "id": "qa:0"}
        assert master_hash([self.BASE, a]) == master_hash([a, self.BASE])

    def test_stats_declares_scope(self, qa_stats: dict) -> None:
        assert "question" in qa_stats["content_hash_scope"]
        assert "answer" in qa_stats["content_hash_scope"]

    def test_stats_hash_matches_recompute(self, master: list[dict], qa_stats: dict) -> None:
        from src.pipeline.master_builder import master_hash

        assert qa_stats["content_hash"] == master_hash(master)


class TestGraphIndexHelpers:
    def test_mulki_amir(self, nodes: list[dict], edges: list[dict]) -> None:
        g = GraphIndex(nodes, edges)
        ilce = g.node("tr:ilce:39:luleburgaz")
        amir = g.mulki_amir(ilce)
        assert amir is not None and amir["type"] == "kaymakamlik"

    def test_mulki_amir_merkez(self, nodes: list[dict], edges: list[dict]) -> None:
        g = GraphIndex(nodes, edges)
        ilce = g.node("tr:ilce:39:kirklareli")
        amir = g.mulki_amir(ilce)
        assert amir is not None and amir["type"] == "valilik"

    def test_bsb_il_count(self, nodes: list[dict], edges: list[dict]) -> None:
        g = GraphIndex(nodes, edges)
        assert len(g.bsb_iller()) == 30
        assert len(g.diger_iller()) == 51

    def test_belediye_counts(self, nodes: list[dict], edges: list[dict]) -> None:
        g = GraphIndex(nodes, edges)
        assert len(g.belediye_by_tur("buyuksehir_ilce_belediyesi")) == 519
        assert len(g.belediye_by_tur("ilce_belediyesi")) == 403
