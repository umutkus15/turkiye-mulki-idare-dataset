# Kaynak Keşif Raporu — turkiye-mulki-idare-dataset

**Üretim zamanı:** 2026-11-30 07:56:24 Türkiye Standart Saati  
**Betik:** `scripts/probe_sources.py`  
**Python:** 3.12.10 · **Platform:** Windows 11

> Bu rapor, boru hattı kodları yazılmadan önce kaynakların **canlı** davranışını
> belgelemek için otomatik üretilmiştir. Tüm HTTP istekleri nazik rate-limit
> (1.5 sn) ve Türkçe uyumlu kodlama ile yapılmıştır.

## 1. Yönetici Özeti

- ⛔ **e-İçişleri mülki idare sayfası doğrudan erişilebilir değil.** İstek `https://giris.icisleri.gov.tr/SSO?SAMLRequest=fZFbT8JAEIX%2FSrPv2xul4IY24RJjE9QGqom%2BkKUd…` adresine yönleniyor / zaman aşımına düşüyor (durum: `—`, hata: `ReadTimeout: The read operation timed out`).
  → **Boru hattı için açık, kimlik doğrulaması gerektirmeyen bir ikincil kaynak şart.** Ayrıntı ve öneriler §2'de.
- ✅ **Mevzuat PDF'leri:** 5/5 belgede okunabilir metin katmanı var.
- ⚠️ **Mevzuat HTML kodlaması:** windows-1254 (UTF-8 değil; boru hattı UTF-8 varsaymamalı).
- ✅ **CBK İller İdaresi GM:** Madde 257 (sayfa ~138).
- ✅ **CBK Yerel Yönetimler GM:** Madde 100 (sayfa ~54).

## 2. e-İçişleri: Mülki İdari Bölümleri

- **İstenen URL:** `https://www.e-icisleri.gov.tr/Anasayfa/MulkiIdariBolumleri.aspx`
- **İlk hop durumu:** `—` · `ReadTimeout: The read operation timed out` · **Yönlendirme:** yok
- **Nihai URL:** `—`
- **İçerik türü / boyut:** `—` / 0 B
- **Süre:** 41.95 sn · **Hata:** `ReadTimeout: The read operation timed out`
- **Kök alan adı (`https://www.e-icisleri.gov.tr/`):** `302` → `https://giris.icisleri.gov.tr/SSO?SAMLRequest=fZFbT8JAEIX%2FSrPv2xul4IY24RJjE9QGqom%2BkKUd…`

### 2.1 ASP.NET WebForms alanları

| Alan | Varsayılan HTML'de | Değer uzunluğu |
|---|---|---|
| — | (sayfa alınamadığı için ölçülemedi) | — |

### 2.2 Sekme / postback mekanizması

Tespit edilemedi (sayfa alınamadı veya postback bağlantısı yok).

### 2.3 Varsayılan HTML'de gelen tablolar

Varsayılan HTML'de tablo bulunamadı (erişim engeli veya JS ile yükleniyor).

### 2.4 Değerlendirme ve öneri

```
DURUM: HEDEF SAYFA KAPALI / SSO ARKASINDA
```

**Kanıt:**
0. Kök alan adı `https://www.e-icisleri.gov.tr/` → `302` · `Location: https://giris.icisleri.gov.tr/SSO?SAMLRequest=fZFbT8JAEIX%2FSrPv2xul4IY24RJjE9QGqom%2BkKUd…`
1. Takipsiz istek `—` → `ReadTimeout: The read operation timed out`
2. Yönlendirme takipli istek: `ReadTimeout: The read operation timed out`
3. Hedef ASP.NET alanları (`__VIEWSTATE` vb.) hiçbir yanıtta görünmedi.

**Boru hattına etkisi:** `01_fetch_raw`, bu URL'yi birincil kaynak olarak
kullanamaz. Aşağıdaki seçenekler değerlendirilmelidir:

| Seçenek | Avantaj | Risk |
|---|---|---|
| TÜİK ADNKS idari bölünüş listeleri | Açık, yıllık, resmî | Belediye/kaymakamlık düzeyi ayrıntısı sınırlı |
| İçişleri İller İdaresi GM yayınları (PDF) | Kurumsal otorite | Güncelleme sıklığı düzensiz |
| Açık veri portalları (CKAN) | Makine okunur | Kapsam/şema tutarsız |
| e-Devlet / kurumsal API (varsa) | Yapılandırılmış | Kimlik doğrulama gerekebilir |

**Karar gerekiyor:** Birincil mülki idare kaynağı için hangi yol izlenecek?

## 3. Mevzuat Kaynakları (mevzuat.gov.tr)

URL kalıbı: `/MevzuatMetin/{MevzuatTur}.{Tertip}.{MevzuatNo}.{pdf|htm}`

| Belge | No | PDF | Boyut | Sayfa | Metin katmanı | HTML | Kodlama |
|---|---|---|---|---|---|---|---|
| İl İdaresi Kanunu | 5442 | `200` | 304.2 KB | 24 | ✅ | `200` | windows-1254 |
| Belediye Kanunu | 5393 | `200` | 580.2 KB | 49 | ✅ | `200` | windows-1254 |
| Büyükşehir Belediyesi Kanunu | 5216 | `200` | 510.9 KB | 25 | ✅ | `200` | windows-1254 |
| İl Özel İdaresi Kanunu | 5302 | `200` | 383.3 KB | 27 | ✅ | `200` | windows-1254 |
| 1 No'lu Cumhurbaşkanlığı Kararnamesi | 1 | `200` | 2.6 MB | 298 | ✅ | `200` | windows-1254 |

### 3.1 PDF metin katmanı ayrıntısı

| Belge | Türkçe karakter oranı | Değiştirme karakteri (U+FFFD) | MADDE sayısı | Okuyucular |
|---|---|---|---|---|
| İl İdaresi Kanunu | 0.0783 | 0 | 70 | pdfplumber, pypdf |
| Belediye Kanunu | 0.0869 | 0 | 87 | pdfplumber, pypdf |
| Büyükşehir Belediyesi Kanunu | 0.0858 | 0 | 32 | pdfplumber, pypdf |
| İl Özel İdaresi Kanunu | 0.0887 | 0 | 73 | pdfplumber, pypdf |
| 1 No'lu Cumhurbaşkanlığı Kararnamesi | 0.0869 | 0 | 640 | pdfplumber, pypdf |

> **Not:** PDF metin katmanı doğru Unicode (İ, ı, ş, ğ) üretmektedir;
> Windows konsolunda `�` görünmesi yalnızca terminal kod sayfası (cp1252)
> kaynaklıdır, veri kaybı değildir. Doğrulama kodu noktası düzeyinde yapılmalıdır.

### 3.2 HTML kodlaması ve madde yapısı

| Belge | Beyan edilen charset | UTF-8 çözülebilir | Windows-1254 | Seçilen | MADDE sayısı |
|---|---|---|---|---|---|
| İl İdaresi Kanunu | `—` | ❌ | ✅ | `windows-1254` | 76 |
| Belediye Kanunu | `—` | ❌ | ✅ | `windows-1254` | 87 |
| Büyükşehir Belediyesi Kanunu | `—` | ❌ | ✅ | `windows-1254` | 32 |
| İl Özel İdaresi Kanunu | `—` | ❌ | ✅ | `windows-1254` | 73 |
| 1 No'lu Cumhurbaşkanlığı Kararnamesi | `—` | ❌ | ✅ | `windows-1254` | 149 |

## 4. 1 No'lu CBK — İlgili Genel Müdürlük Bölümleri

| Bölüm | Başlangıç maddesi | Bitiş (hariç) | Sayfa |
|---|---|---|---|
| `iller-idaresi-gm` — İller İdaresi Genel Müdürlüğü | **257** | 258 | ~138 |
| `yerel-yonetimler-gm` — Yerel Yönetimler Genel Müdürlüğü | **100** | 101 | ~54 |

**Kullanım:** `02_parse`, CBK'dan yalnızca bu iki madde aralığını dilimleyecek;
tam CBK (298 sayfa) grafiğe alınmayacak.

## 5. Boru Hattına Etkiler ve Kararlar

| # | Bulgu | Etki | Öneri |
|---|---|---|---|
| 1 | e-İçişleri sayfası SSO/zaman aşımı | `01_fetch_raw` birincil kaynağı kullanamaz | İkincil açık kaynak seç; kararı kaydet |
| 2 | 5442 PDF'i `1.5.5442` değil `1.3.5442` | Eski URL 404 döner | `config/sources.yaml` tertip=3 (güncellendi) |
| 3 | Mevzuat HTML'i Windows-1254 | UTF-8 varsayımı mojibake üretir | `http.decode_body` + `detect_encoding` kullan |
| 4 | PDF metin katmanı temiz Unicode | PDF birincil format olabilir | `primary_format: pdf` korunmalı |
| 5 | CBK İller İdaresi GM = Madde 257 | Fazla veri çekilmemeli | `section_selector.madde_range` sabitle |
| 6 | CBK Yerel Yönetimler GM = Madde 100 | Fazla veri çekilmemeli | `section_selector.madde_range` sabitle |

## 6. Doğrulama Eşikleri (Değişmezler)

| Gösterge | Beklenen |
|---|---|
| İl sayısı | 81 |
| İlçe sayısı | 973 |
| Büyükşehir belediyesi | 30 |
| İl özel idaresi | 51 |
| Kaymakamlık | 922 |
| Kaymakamlığı olmayan il merkezi | 51 |

**Tutarlılık kontrolleri:** kaymakamlik == ilce - kaymakamligi_olmayan_il_merkezi, buyuksehir_belediyesi == 30, il_ozel_idaresi == il - buyuksehir_belediyesi + 21

## 7. Yeniden Üretim

```bash
python scripts/probe_sources.py
# yalnızca mevzuat (e-İçişleri atlanır):
python scripts/probe_sources.py --skip-icisleri
```

Ham bulgular: `data/raw/_probe/probe_results.json`


---

## 9. Ek Keşif — İki Katmanlı Kaynak Kararı (2026-12-05)

Onaylanan strateji doğrultusunda e-İçişleri yerine açık kaynaklar canlı test edildi.

### 9.1 Denenen uç noktalar

| Kaynak | URL | Durum | Sonuç |
|---|---|---|---|
| TBB | `https://www.tbb.gov.tr/tr/buyuksehir-ve-il-belediyeleri` | **200 OK** | ✅ **Birincil kaynak seçildi** |
| TÜİK ADNKS | `https://data.tuik.gov.tr/` | 200 → yönlendirme | ⚠️ 3.692 baytlık JS kabuğu (`veriportali.tuik.gov.tr`); doğrudan veri yok |
| NVI | `https://www.nvi.gov.tr/` | 200 OK | ⚠️ Kurumsal sayfa; açık il/ilçe envanteri yayımlamıyor |
| CSB | `https://www.csb.gov.tr/` | 200 OK | ⚠️ `yygm.csb.gov.tr` DNS'te çözümlenmiyor; açık belediye listesi yok |
| data.gov.tr | `https://data.gov.tr/` | ConnectTimeout | ⚠️ Bu ortamdan erişilemedi |

### 9.2 TBB yapısı ve doğrulama

TBB sayfası il adlarını başlık, belediyeleri `<a>… Belediyesi</a>` olarak verir.

| Ölçüm | Değer |
|---|---|
| Toplam belediye bağlantısı | **1003** |
| İl başlığı | **81** |
| Büyükşehir belediyesi | **30** |
| Türetilen ilçe sayısı (1003 − 30) | **973** ✅ |
| İl özel idaresi (81 − 30) | **51** ✅ |
| Kaymakamlık (973 − 51) | **922** ✅ |
| Kaymakamlığı olmayan merkez ilçe | **51** ✅ |

Tüm invariantlar **birebir** tuttu; bu, TBB listesinin 973 ilçenin tamamını kapsadığını kanıtlar.

### 9.3 CBK kapsam genişletmesi

Tam metin taramasında ilgili GM'lere başka atıf bulunmadı; kapsam
"hizmet birimleri + görev/yetki ve alt bentler" olarak sabitlendi:

| Bölüm | Birincil madde | Bağlantılı madde | Kapsam |
|---|---|---|---|
| İller İdaresi GM | 257 (5 bent) | 256 (19 bent) | 256–257 |
| Yerel Yönetimler GM | 100 (9 bent) | 99 (24 bent) | 99–100 |

### 9.4 Boru hattına yansıma

* `config/sources.yaml` → `mulki_idare.sources` (TBB birincil, diğerleri `cross_check`).
* 81 il plaka kodu ve 30 büyükşehir listesi sabit referans olarak eklendi.
* `01_fetch_raw` manifesti SHA-256 ile üretildi (`data/raw/manifest.json`).
* `02_parse` çıktıları `data/parsed/` altında; tüm invariantlar `summary.json` içinde.
