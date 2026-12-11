"""config/sources.yaml — yapılandırma bütünlüğü testleri.

Boru hattının tamamı bu dosyaya dayanır; sayısal bir tutarsızlık veya
şablon kayması sessizce yanlış veri üretir. Bu testler dosyayı
**kod ile** karşılaştırır.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.utils.hashing import ID_TEMPLATES, normalize_il_kodu

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "sources.yaml"


@pytest.fixture(scope="module")
def config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


class TestStructure:
    def test_required_sections(self, config: dict) -> None:
        for key in ("project", "http", "mulki_idare", "mevzuat", "invariants", "id_templates", "paths"):
            assert key in config, f"Eksik bölüm: {key}"

    def test_http_policy(self, config: dict) -> None:
        http = config["http"]
        assert http["polite_delay_seconds"] >= 1.0, "Nazik rate-limit en az 1 sn olmalı"
        assert http["encoding"] == "utf-8"
        assert "windows-1254" in http["fallback_encodings"]

    def test_paths(self, config: dict) -> None:
        assert config["paths"]["raw"] == "data/raw"
        assert config["paths"]["parsed"] == "data/parsed"
        assert config["paths"]["graph"] == "data/graph"
        assert config["paths"]["qa"] == "data/qa"


class TestInvariants:
    def test_fixed_thresholds(self, config: dict) -> None:
        inv = config["invariants"]
        assert inv["il"] == 81
        assert inv["ilce"] == 973
        assert inv["buyuksehir_belediyesi"] == 30
        assert inv["il_ozel_idaresi"] == 51
        assert inv["kaymakamlik"] == 922
        assert inv["kaymakamligi_olmayan_il_merkezi"] == 51

    def test_kaymakamlik_arithmetic(self, config: dict) -> None:
        inv = config["invariants"]
        assert inv["ilce"] - inv["kaymakamligi_olmayan_il_merkezi"] == inv["kaymakamlik"]

    def test_il_ozel_idaresi_arithmetic(self, config: dict) -> None:
        inv = config["invariants"]
        assert inv["il"] - inv["buyuksehir_belediyesi"] == inv["il_ozel_idaresi"]

    def test_all_relations_hold(self, config: dict) -> None:
        """YAML'deki relations dizgileri gerçekten sağlanmalı."""
        inv = config["invariants"]
        scope = {
            "il": inv["il"],
            "ilce": inv["ilce"],
            "buyuksehir_belediyesi": inv["buyuksehir_belediyesi"],
            "il_ozel_idaresi": inv["il_ozel_idaresi"],
            "kaymakamlik": inv["kaymakamlik"],
            "kaymakamligi_olmayan_il_merkezi": inv["kaymakamligi_olmayan_il_merkezi"],
        }

        def evaluate(expr: str) -> int:
            """Yalnızca ``ad``, ``+``, ``-`` ve tamsayı içeren ifadeleri çözer."""
            total, sign, current = 0, 1, ""
            for ch in expr.replace(" ", "") + "+":
                if ch in "+-":
                    if not current:
                        raise ValueError(f"Geçersiz ifade: {expr!r}")
                    total += sign * (int(current) if current.isdigit() else scope[current])
                    sign = 1 if ch == "+" else -1
                    current = ""
                else:
                    current += ch
            return total

        for relation in inv["relations"]:
            lhs, rhs = relation.split("==")
            assert evaluate(lhs) == evaluate(rhs), relation


class TestIdTemplates:
    def test_templates_match_code(self, config: dict) -> None:
        assert set(config["id_templates"].values()) == set(ID_TEMPLATES.values())

    def test_il_kodu_range(self, config: dict) -> None:
        assert normalize_il_kodu(config["invariants"]["il"]) == "81"


class TestMulkiIdareConfig:
    def test_sources_have_primary(self, config: dict) -> None:
        mulki = config["mulki_idare"]
        primaries = [s for s in mulki["sources"] if s.get("role") == "primary"]
        assert len(primaries) == 1
        assert primaries[0]["key"] == "tbb-belediyeler"
        assert primaries[0]["required"] is True

    def test_il_kodlari(self, config: dict) -> None:
        rows = config["mulki_idare"]["il_kodlari"]
        assert len(rows) == 81
        kodlar = [r["kod"] for r in rows]
        adlar = [r["ad"] for r in rows]
        assert kodlar == list(range(1, 82))
        assert len(set(adlar)) == 81
        assert rows[0] == {"kod": 1, "ad": "Adana"}
        assert rows[-1] == {"kod": 81, "ad": "Düzce"}

    def test_buyuksehir_iller(self, config: dict) -> None:
        bsb = config["mulki_idare"]["buyuksehir_iller"]
        assert len(bsb) == 30
        assert len(set(bsb)) == 30
        for expected in ("İstanbul", "Ankara", "İzmir", "Şanlıurfa", "Van"):
            assert expected in bsb

    def test_derivation_rules_present(self, config: dict) -> None:
        rules = config["mulki_idare"]["derivation_rules"]
        joined = " ".join(rules)
        assert "il_ozel_idaresi" in joined
        assert "kaymakamlik" in joined
        assert "belde_belediyesi" in joined


class TestMevzuat:
    def test_five_documents(self, config: dict) -> None:
        assert len(config["mevzuat"]) == 5

    def test_mevzuat_numbers(self, config: dict) -> None:
        numbers = {d["mevzuat_no"] for d in config["mevzuat"]}
        assert numbers == {5442, 5393, 5216, 5302, 1}

    def test_unique_keys(self, config: dict) -> None:
        keys = [d["key"] for d in config["mevzuat"]]
        assert len(keys) == len(set(keys))

    def test_url_pattern(self, config: dict) -> None:
        """Keşifle doğrulanan URL kalıbı: tur.tertip.no.{pdf|htm}"""
        for doc in config["mevzuat"]:
            prefix = f"/{doc['mevzuat_tur']}.{doc['tertip']}.{doc['mevzuat_no']}."
            assert doc["pdf"].endswith(prefix + "pdf"), doc["pdf"]
            assert doc["html"].endswith(prefix + "htm"), doc["html"]

    def test_5442_tertip_is_3(self, config: dict) -> None:
        doc = next(d for d in config["mevzuat"] if d["mevzuat_no"] == 5442)
        assert doc["tertip"] == 3, "1949 tarihli 5442 → 3. Tertip (keşif bulgusu)"

    def test_cbk_sections_fixed(self, config: dict) -> None:
        cbk = next(d for d in config["mevzuat"] if d["mevzuat_no"] == 1)
        assert cbk["scope"] == "sections"
        ranges = {s["section_key"]: s["madde_range"] for s in cbk["section_selector"]}
        assert ranges == {"iller-idaresi-gm": "256-257", "yerel-yonetimler-gm": "99-100"}
        # Bağlantılı maddeler ve birincil madde açıkça tanımlı olmalı.
        for sel in cbk["section_selector"]:
            assert sel["primary_madde"] not in sel["related_maddeler"]
            assert sel["related_maddeler"]
            assert sel["madde_range"].endswith(str(sel["primary_madde"]))

    def test_all_documents_pdf_primary(self, config: dict) -> None:
        for doc in config["mevzuat"]:
            assert doc["primary_format"] == "pdf"
            assert doc["pdf"].endswith(".pdf")
