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
        path: train.jsonl
      - split: validation
        path: validation.jsonl
      - split: test
        path: test.jsonl
---

# Türkiye Mülki İdare Veri Seti

Türkiye'nin **mülki idare** (il, ilçe, valilik, kaymakamlık) ve **mahalli idare**
(büyükşehir, il, ilçe belediyeleri, il özel idaresi) yapısını, dayandığı
mevzuatla birlikte bilgi grafiğine ve soru-cevap veri setine dönüştüren
deterministik bir boru hattının çıktısıdır.

Veri seti, **kanunla sabitlenmiş idari statüleri** kaynaklardan türetir ve
bağımsız doğrulama eşikleriyle (invariants) kontrol eder; böylece her kayıt
izlenebilir bir hukuki dayanağa ve grafik düğümlerine bağlanır.

## İçerik

| Bileşen | Adet |
|---|---:|
| İl | 81 |
| İlçe | 973 |
| Valilik | 81 |
| Kaymakamlık | 922 |
| Belediye | 1003 |
| — Büyükşehir belediyesi | 30 |
| — İl belediyesi | 51 |
| — Büyükşehir ilçe belediyesi | 519 |
| — İlçe belediyesi | 403 |
| İl özel idaresi | 51 |
| Mevzuat | 5 |
| Madde | 266 |

Grafik: **3.383 düğüm**, **7.542 kenar**, tek zayıf bağlı bileşen.

## Soru-Cevap Kategorileri

| Kategori | Hop | Kayıt |
|---|---:|---:|
| `hop_1_factual` | 1 | 4.196 |
| `hop_2_comparative_status` | 2 | 35 |
| `hop_2_legislation` | 2 | 728 |
| `hop_3_multihop_synthesis` | 3 | 1.532 |
| `negative_premise_control` | 2 | 83 |
| **Toplam** | | **6.574** |

## Şema

```json
{
  "id": "qa:0a7ca7eacfb26b7d",
  "question": "Susuz (Kars) hangi ilde yer alır?",
  "answer": "Susuz, Kars'ta yer alan bir ilçedir (Kars iline bağlıdır).",
  "category": "hop_1_factual",
  "hop_count": 1,
  "is_negative_premise": false,
  "source_nodes": ["tr:il:36", "tr:ilce:36:susuz"],
  "source_edges": ["ICERIR"],
  "legal_citations": [
    {"mevzuat_no": 5442, "madde_no": null, "ad": "İl İdaresi Kanunu"}
  ],
  "split": "train"
}
```

| Alan | Tip | Açıklama |
|---|---|---|
| `id` | string | İçerik özetinden türetilmiş deterministik kimlik (`qa:` + SHA-256/16) |
| `question` | string | Türkçe soru (özel isim ekleri ünlü uyumuna göre üretilir) |
| `answer` | string | Kaynak düğümlere dayanan cevap |
| `category` | enum | 5 kategori (yukarıdaki tablo) |
| `hop_count` | int | Gerekli akıl yürütme adımı: 1, 2 veya 3 |
| `is_negative_premise` | bool | Yanlış öncüllü kontrol sorusu mu |
| `source_nodes` | string[] | Grafik düğüm kimlikleri (`nodes.jsonl` içinde mevcut) |
| `source_edges` | string[] | Kullanılan kenar tipleri (`ICERIR`, `YONETIR`, ...) |
| `legal_citations` | object[] | `{mevzuat_no, madde_no, ad}` hukuki dayanak |
| `split` | enum | `train` / `validation` / `test` |

## Bölünmeler

Sabit seed (`20261210`) ve **kategori-dengeli** hash tabanlı atama:

| Split | Kayıt | Oran |
|---|---:|---:|
| `train` | 5.258 | %79.98 |
| `validation` | 658 | %10.01 |
| `test` | 658 | %10.01 |

Her kategoriye üç bölümde de yer verilir.

## Kaynaklar ve Mevzuat

| Kaynak | Kullanım |
|---|---|
| [Türkiye Belediyeler Birliği](https://www.tbb.gov.tr/tr/buyuksehir-ve-il-belediyeleri) | İl / ilçe / belediye envanteri (1003 belediye) |
| [mevzuat.gov.tr](https://www.mevzuat.gov.tr/) | Kanun ve kararname PDF'leri (madde/fıkra/bent) |

| Mevzuat | No | Kapsam |
|---|---|---|
| İl İdaresi Kanunu | 5442 | Tam metin (70 madde) |
| Belediye Kanunu | 5393 | Tam metin (87 madde) |
| Büyükşehir Belediyesi Kanunu | 5216 | Tam metin (32 madde) |
| İl Özel İdaresi Kanunu | 5302 | Tam metin (73 madde) |
| 1 No'lu Cumhurbaşkanlığı Kararnamesi | 1 | Yalnızca m. 99–100 ve m. 256–257 |

`e-icisleri.gov.tr` SAML SSO arkasında olduğu için kullanılmamıştır;
bkz. `docs/SOURCE_DISCOVERY.md`.

## Kapsam ve Sınırlar

* **Kapsam:** İl ve ilçe düzeyi mülki ve mahalli idareler (1003 belediye).
* **Kapsam dışı:** Belde belediyeleri, köy ve mahalle düzeyi birimler.
* Büyükşehir ilçe belediyeleri 5216 ve 5393 sayılı Kanunlara birlikte dayanır.
* Soru-cevaplar kaynak metne bağlıdır; hukuki yorum içermez.

## Doğrulama

Boru hattı her aşamada değişmezleri zorunlu doğrular:

* 81 il · 973 ilçe · 30 büyükşehir · 51 il özel idaresi · 922 kaymakamlık · 51 kaymakamsız merkez ilçe
* `519 + 403 = 922`
* Yetim kenar = 0, kopuk ada düğüm = 0
* Yetim düğüm referansı = 0
* İki çalıştırmada SHA-256 birebir aynı (deterministik)

## Kullanım

```python
from datasets import load_dataset

ds = load_dataset("turkiye-mulki-idare-dataset", split="train")
print(ds[0]["question"])
print(ds[0]["legal_citations"])
```

## Lisans

* **Veri seti derlemesi ve soru-cevap metinleri:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
* **Kaynak mevzuat metinleri:** İlgili kamu kurumlarına aittir; 5846 sayılı
  Kanun kapsamında resmî metinler olarak kullanılmıştır. Yeniden dağıtımda
  kaynak gösterilmelidir.
* **Kod (bu depo):** Apache-2.0

## Atıf

```bibtex
@dataset{turkiye_mulki_idare_2026,
  title  = {Türkiye Mülki İdare Veri Seti},
  year   = {2026},
  note   = {Grafik tabanlı deterministik QA; 6574 kayıt},
  url    = {https://github.com/umutkus15/turkiye-mulki-idare-dataset}
}
```

## Sürüm

`0.1.0` — ontoloji, grafik ve QA üretimi deterministik; içerik özeti
`b7ee151480e43a1d` ile sabitlenmiştir (kapsam: `id|split|question|answer`).
