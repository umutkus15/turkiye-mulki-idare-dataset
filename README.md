---
language:
  - tr
license: cc-by-4.0
license_name: cc-by-4.0
license_link: https://creativecommons.org/licenses/by/4.0/
task_categories:
  - question-answering
  - text-generation
tags:
  - turkiye
  - mulki-idare
  - kamu-yonetimi
  - idare-hukuku
  - mevzuat
  - knowledge-graph
  - turkish
pretty_name: Türkiye Mülki İdare Veri Seti
size_categories:
  - 1K<n<10K
configs:
  - config_name: default
    data_files:
      - split: train
        path: data/qa/train.jsonl
      - split: validation
        path: data/qa/validation.jsonl
      - split: test
        path: data/qa/test.jsonl
---

# Türkiye Mülki İdare Veri Seti

Türkiye'nin **mülki idare** (il, ilçe, valilik, kaymakamlık) ve **mahalli idare**
(büyükşehir, il, ilçe belediyeleri, il özel idaresi) yapısını, dayandığı
mevzuatla birlikte bilgi grafiğine ve soru-cevap veri setine dönüştüren
deterministik bir boru hattının çıktısıdır.

Her kayıt izlenebilirdir: grafik düğümlerine (`source_nodes`), kullanılan
kenar tiplerine (`source_edges`) ve hukuki dayanağa (`legal_citations`) bağlanır.

## Durum

| Aşama | Durum |
|---|---|
| FAZ 1 — İskelet, Türkçe metin/ID yardımcıları, kaynak keşfi | ✅ tamam |
| `01_fetch_raw` — ham indirme + SHA-256 manifest | ✅ tamam |
| `02_parse` — mülki idare + mevzuat ayrıştırma | ✅ tamam |
| `03_graphify` — bilgi grafiği (ontoloji + değişmezler) | ✅ tamam |
| `04_graph_to_qa` — graf tabanlı 5 kategorili QA üretimi | ✅ tamam |
| `05_build_master_qa` — tekilleştirme, split, HF veri kartı | ✅ tamam |

Keşif bulguları: [`docs/SOURCE_DISCOVERY.md`](docs/SOURCE_DISCOVERY.md).

## Boru Hattı Mimarisi

```
01_fetch_raw → 02_parse → 03_graphify → 04_graph_to_qa → 05_build_master_qa
```

| Aşama | Sorumluluk | Çıktı | Deterministik |
|---|---|---|---|
| `01_fetch_raw` | Nazik rate-limit ile indirir, SHA-256 manifest yazar | `data/raw/` | ✅ |
| `02_parse` | TBB → il/ilçe/belediye; PDF → madde/fıkra/bent | `data/parsed/` | ✅ |
| `03_graphify` | Varlık ve ilişkilerden bilgi grafiği | `data/graph/` | ✅ |
| `04_graph_to_qa` | Grafikten 5 kategorili QA çiftleri | `data/qa/qa.jsonl` | ✅ |
| `05_build_master_qa` | Tekilleştirme, stratified split, master | `data/qa/` | ✅ |

Her aşama değişmezleri (invariants) **zorunlu** doğrular; tek bir sayı
kayarsa süreç hata koduyla biter. Zaman damgası hiçbir çıktıya yazılmaz.

## Kurulum ve Çalıştırma

```bash
make setup            # .venv + bağımlılıklar
make test             # tüm test paketi
make all              # 01 → 05 uçtan uca
make verify-all       # uçtan uca + SHA-256 determinizm doğrulaması
make probe            # kaynak keşfi → docs/SOURCE_DISCOVERY.md
```

`make` yoksa aynı davranış:

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"
.venv/Scripts/python scripts/run_pipeline.py --verify-determinism
```

## Kaynaklar

| Kaynak | Kullanım |
|---|---|
| [Türkiye Belediyeler Birliği](https://www.tbb.gov.tr/tr/buyuksehir-ve-il-belediyeleri) | İl / ilçe / belediye envanteri (1003 belediye) |
| [mevzuat.gov.tr](https://www.mevzuat.gov.tr/) | Kanun ve kararname PDF'leri (madde/fıkra/bent) |

`e-icisleri.gov.tr` SAML SSO arkasında olduğu için birincil kaynak olarak
kullanılamamıştır; TÜİK ADNKS JS-SPA, NVI ve YYGM açık envanter sunmadığından
TBB birincil kaynak seçilmiştir. Ayrıntı: `docs/SOURCE_DISCOVERY.md`.

## Graf Ontolojisi

Ontoloji tanımı: [`config/ontology.yaml`](config/ontology.yaml).

### Düğümler (3.383)

| Düğüm | Sayı | Açıklama |
|---|---:|---|
| `ulke` | 1 | Türkiye |
| `il` | 81 | `plaka_kodu`, `is_buyuksehir` |
| `ilce` | 973 | `is_merkez_ilce`, `is_buyuksehir_ilcesi`, `has_kaymakamlik` |
| `valilik` | 81 | İl mülki amirliği |
| `kaymakamlik` | 922 | İlçe mülki amirliği |
| `belediye` | 1003 | 4 sınıflı taksonomi (aşağıda) |
| `il_ozel_idaresi` | 51 | Yalnızca büyükşehir olmayan illerde |
| `mevzuat` | 5 | 5442, 5393, 5216, 5302, CBK-1 |
| `madde` | 266 | Bentler `bent` alanında yapılandırılmış |

**Belediye taksonomisi:** `buyuksehir_belediyesi` 30 · `il_belediyesi` 51 ·
`buyuksehir_ilce_belediyesi` 519 · `ilce_belediyesi` 403 · **Toplam 1003**,
`519 + 403 = 922` ✅

### Kenarlar (7.542)

| Kenar | Sayı | Semantik |
|---|---:|---|
| `ICERIR` | 1.320 | `ulke→il`, `il→ilce`, `mevzuat→madde` |
| `YONETIR` | 1.054 | `valilik→il` (81), `valilik→merkez ilçe` (51), `kaymakamlik→ilçe` (922) |
| `HIYERARSIK_BAGLI` | 922 | `kaymakamlik→valilik` (5442 taşra hiyerarşisi) |
| `BELEDIYESI` | 1.003 | Belediye → bağlı il/ilçe |
| `BAGLI_BSB` | 519 | Büyükşehir ilçe bld. → büyükşehir bld. (5216) |
| `IL_OZEL_IDARESI_VAR` | 51 | İl özel idaresi → il |
| `DAYANAK` | 2.657 | Statü/kurum → temel kanun |
| `ATIF_YAPAR` | 16 | Madde → kanun/madde atıfları |

Grafik tek zayıf bağlı bileşendir; yetim kenar 0, kopuk ada düğüm 0.

## Soru-Cevap Veri Seti

Toplam **6.574** kayıt, 5 kategori:

| Kategori | Hop | Kayıt |
|---|---:|---:|
| `hop_1_factual` | 1 | 4.196 |
| `hop_2_comparative_status` | 2 | 35 |
| `hop_2_legislation` | 2 | 728 |
| `hop_3_multihop_synthesis` | 3 | 1.532 |
| `negative_premise_control` | 2 | 83 |

### Şema

| Alan | Tip | Açıklama |
|---|---|---|
| `id` | string | İçerik özetinden türetilmiş deterministik kimlik (`qa:` + SHA-256/16) |
| `question` | string | Türkçe soru (ek uyumlu) |
| `answer` | string | Kaynak düğümlere dayanan cevap |
| `category` | enum | 5 kategori |
| `hop_count` | int | 1, 2 veya 3 |
| `is_negative_premise` | bool | Yanlış öncüllü kontrol sorusu mu |
| `source_nodes` | string[] | Grafik düğüm kimlikleri |
| `source_edges` | string[] | Kullanılan kenar tipleri |
| `legal_citations` | object[] | `{mevzuat_no, madde_no, ad}` |
| `split` | enum | `train` / `validation` / `test` (yalnızca master) |

### Bölünmeler

Sabit seed (`20261210`), kategori bazında stratified, hash tabanlı:

| Split | Kayıt | Oran |
|---|---:|---:|
| `train` | 5.258 | %79.98 |
| `validation` | 658 | %10.01 |
| `test` | 658 | %10.01 |

## Mevzuat Kaynakları

| Mevzuat | No | Kapsam |
|---|---|---|
| İl İdaresi Kanunu | 5442 | Tam metin (70 madde) |
| Belediye Kanunu | 5393 | Tam metin (87 madde) |
| Büyükşehir Belediyesi Kanunu | 5216 | Tam metin (32 madde) |
| İl Özel İdaresi Kanunu | 5302 | Tam metin (73 madde) |
| 1 No'lu Cumhurbaşkanlığı Kararnamesi | 1 | Yalnızca m. 99–100 ve m. 256–257 (İller İdaresi GM ve Yerel Yönetimler GM) |

## Klasör Yapısı

```
config/sources.yaml         kaynaklar, HTTP politikası, invariants
config/ontology.yaml        düğüm/kenar tipleri, taksonomi, kurallar
data/{raw,parsed,graph,qa}  boru hattı çıktıları
docs/SOURCE_DISCOVERY.md    keşif raporu
scripts/probe_sources.py    kaynak keşfi
scripts/run_pipeline.py     01 → 05 uçtan uca çalıştırıcı
src/utils/                  tr_text (ek motoru dahil), hashing, http
src/pipeline/               01..05 aşamaları + builder'lar
src/validators/             invariants, graph_invariants, qa_invariants
tests/                      birim + uçtan uca testler
```

## Doğrulama Eşikleri

81 il · 973 ilçe · 30 büyükşehir · 51 il özel idaresi · 922 kaymakamlık ·
51 kaymakamsız merkez ilçe · 266 madde · 6.574 QA kaydı.

Boru hattı ayrıca şunları doğrular: yetim kenar = 0, yetim düğüm referansı = 0,
tek zayıf bileşen, `519 + 403 = 922`, iki çalıştırmada SHA-256 birebir aynı.

## Lisans

| Kapsam | Lisans | Dosya |
|---|---|---|
| Veri seti, grafik ve QA metinleri | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | [`LICENSE-DATA`](LICENSE-DATA) |
| Kaynak kod (`src/`, `scripts/`, `tests/`) | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) | [`LICENSE`](LICENSE) |
| Kaynak mevzuat metinleri | İlgili kamu kurumlarına aittir; CC BY 4.0 kapsamı dışındadır | — |

## Yayınlama

| Platform | Bağlantı |
|---|---|
| GitHub | https://github.com/umutkus15/turkiye-mulki-idare-dataset |
| Hugging Face | https://huggingface.co/datasets/umutkus15/turkiye-mulki-idare-dataset |

### Hugging Face

```bash
pip install -e ".[publish]"
hf auth login                      # veya: export HF_TOKEN=hf_...

# neyin yükleneceğini gör
python scripts/publish_hf.py --repo-id KULLANICI/turkiye-mulki-idare --dry-run

# yükle
python scripts/publish_hf.py --repo-id KULLANICI/turkiye-mulki-idare
```

Yüklenen dosyalar: `README.md`, `LICENSE-DATA`,
`data/qa/{train,validation,test,master_qa}.jsonl`, `data/qa/qa_stats.json`,
`data/graph/{nodes,edges}.jsonl`, `data/graph/graph.graphml`,
`data/graph/graph_stats.json`.

### GitHub

`.gitignore`, `data/graph/` ve `data/qa/` çıktılarını **izler**; ham indirmeler
(`data/raw/`), ara ayrıştırma (`data/parsed/`) ve keşif önbelleği
(`data/raw/_probe/`) izlenmez.

## Atıf

```bibtex
@dataset{turkiye_mulki_idare_2026,
  title  = {Türkiye Mülki İdare Veri Seti},
  year   = {2026},
  note   = {Grafik tabanlı deterministik QA; 6574 kayıt},
  url    = {https://github.com/umutkus15/turkiye-mulki-idare-dataset}
}
```
