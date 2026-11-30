# GitPulse AI — Test Stratejisi, Doğrulama Matrisi ve Kabul Planı

> **Hedef dosya:** `docs/TEST_PLAN.md`  
> **Sürüm:** 1.0  
> **Tarih:** 20 Kasım 2026  
> **Durum:** Geliştirme ajanına yönelik bağlayıcı test sözleşmesi; testlerin uygulanmış veya çalıştırılmış olduğu iddia edilmez.  
> **Esas alınan kaynaklar:** `ARCHITECTURE.md` v2.0, `docs/REQUIREMENTS.md`, `docs/WORK_PACKAGES.md`, `docs/DEVELOPMENT_RULES.md`, `docs/DATABASE_SCHEMA.md`, `docs/API_CONTRACT.md`, `docs/AI_AND_EVIDENCE.md`.

## 0. Görev ve öncelik

GitPulse AI'ın **tek ve tamamlanmış ürün** sürümünün tüm işlevlerini doğrula. WP-01–WP-28, ayrı ürün sürümleri değil, tek ürünün test edilebilir geliştirme dilimleridir. Test kapsamından bir parçayı “sonraki sürüm” veya “MVP dışı” diye çıkarma.

**Öncelik-0 — başka Docker/PostgreSQL uygulamalarına zarar verme.** Aynı bilgisayarda farklı Docker Compose ve PostgreSQL uygulamaları bulunur. Test otomasyonu:

1. Başka projeye ait container, volume, network, dosya, .env, veritabanı, port, image veya process'e **yazamaz**; bunları durduramaz, silemez veya yeniden yapılandıramaz.
2. `scripts/check_isolation.py` salt-okunur ön kontrolünü başarıyla tamamlamadan **hiçbir Docker veya DB mutasyonu** çalıştıramaz.
3. Kaynak sahipliği, Docker context, hedef DB veya Compose kimliği belirsizse **FAIL-CLOSED / BLOCKED** verir; korumaları kapatarak testi “geçirmez”.
4. DB entegrasyon testleri için yalnız sahipliği kanıtlanmış GitPulse test veritabanını kullanır; gerçek GitPulse kullanıcı verisini bile silerek test çalıştırmaz.
5. `down -v`, global `prune`, geniş kapsamlı `stop`/`rm`, yabancı DB migration, başka uygulamanın parolasını okuma gibi adımlar hiçbir fixture, script, CI veya manuel prosedürde yer alamaz.

**Sağlayıcı testleri:** Varsayılan sağlayıcı `groq` iken model `openai/gpt-oss-20b`, doğru endpoint, JSON Schema ve Pydantic uyumu, rate-limit `429` + `Retry-After`, 401 ve eksik/yanlış anahtar, yanlış `LLM_BASE_URL`, sessiz OpenAI fallback olmaması için mock testler yazılır.

**Kanıt ilkesi:** Her test sonucu `PASS`, `FAIL`, `BLOCKED` veya `NOT_RUN` olmalı. `BLOCKED` ve `NOT_RUN` asla `PASS` sayılmaz. Dış GitHub/Groq (ve açık seçili opsiyonel OpenAI) API erişimi yoksa mock testleri geçebilir; canlı entegrasyon testleri çalıştırılmadı diye açık işaretlenir. Test tasarımı kodun gerçekten bulunduğu anlamına gelmez.

## 1. Test piramidi, koşulma sırası ve ortamlar

| Katman | Temel yöntem | Gerçek ağ/DB | Ne ispatlanır? |
|---|---|---|---|
| L0 — statik kontrol | type-check, lint, dosya/konfigürasyon denetimi | Gerekmiyor | Sözleşme, riskli komut, secret ve modül sınırları |
| L1 — birim | pytest + saf Python fixture | Yasak | Tarih, metrik, ilişki, arama, kanıt ve hatalar |
| L2 — API sözleşmesi | FastAPI TestClient/httpx ASGI + mock servis | Yasak | 17 endpoint, status, JSON, validasyon |
| L3 — DB entegrasyonu | İzole GitPulse test PostgreSQL + Alembic | Yalnız doğrulanmış **test** DB | FK, transaction, upsert, migration, immutable rapor |
| L4 — servis entegrasyonu | Mock GitHub REST + mock LLM | Varsayılan ağsız | Sync'den chat/rapora tutarlı akış |
| L5 — tarayıcı E2E | Playwright veya eşdeğer; deterministik test backend'i | Yalnız test uygulaması | Ekranlar, akış, hata/boş/partial görünümleri |
| L6 — kontrollü smoke | Kullanıcıya ait GitPulse ortamı + public repo | GitHub/LLM izin varsa | Gerçek veriyle çalışma; başka projeye dokunmama |

**Zorunlu sıralama:** L0 → L1 → L2 → güvenlik preflight → yalnız sahipliği doğrulanmış L3/L4/L5 → kontrollü L6 → kabul raporu. Testler Docker mevcut değilken L0–L2 düzeyinde çalışabilmelidir. DB veya haricî servis gerektiren testler ayrı `integration`, `e2e`, `live` marker'larıyla işaretlenir.

**Referans ortam**: Python 3.12, pytest, FastAPI, PostgreSQL 16, SQLAlchemy 2, Alembic, psycopg 3, frontend HTML/CSS/vanilla JS/Chart.js; yalnız `gitpulse-ai` Compose projesi. Bağımlılıkların test edilmiş alt sürümlerini lock/pin dosyasında sakla.

**Önerilen test dizini** (sözleşmedeki `tests/` iskeletini kullan; ikinci rakip test ağacı kurma):

```text
tests/
  conftest.py
  fixtures/
    github/             # deterministik JSON: repo, commits, PR, issues, pages, errors
    ai/                 # başarılı, yetersiz, sahte ID, prompt injection yanıtları
    snapshots/          # rapor ve Markdown karşılaştırma bazları
  unit/
    test_config.py
    test_isolation.py
    test_date_windows.py
    test_analytics.py
    test_relations.py
    test_evidence.py
    test_ai_validator.py
    test_report_renderer.py
  api/
    test_health.py
    test_repositories.py
    test_sync.py
    test_overview_timeline_compare.py
    test_chat.py
    test_reports.py
    test_openapi.py
  integration/
    test_db_identity.py
    test_schema_constraints.py
    test_migrations.py
    test_sync_persistence.py
    test_chat_report_persistence.py
  e2e/
    test_repository_workflow.py
    test_ai_and_reports.py
    test_ui_failures.py
  live/
    test_public_repo_smoke.py
```

Bu dosya adları önerilen yerleşimdir; iş paketleri ilgili testi farklı isimlendirdiyse aynı sözleşmenin tekrarını oluşturma.

## 2. Güvenli test altyapısı ve fixture ilkeleri

### 2.1 Test ortamı kimliği

- **Normal uygulama:** `gitpulse-ai` / `backend` / `db` / `gitpulse_db` / `gitpulse_user`; host'a yayımlanan tek servis gerekiyorsa `127.0.0.1:8001` (yalnız boşsa).
- **DB entegrasyon ortamı:** Ayrı, sahipliği doğrulanmış test instance + `gitpulse_test_db` gibi benzersiz test DB kimliği. Bu istisna sadece `TEST_MODE` ile ve açık test fixture/config ile geçerlidir; normal uygulamanın host/user doğrulamasını esnetmez. Test DB'nin volume'ü ve Compose projesi (varsa) diğer projelerden ayrı tanımlanır.
- Test için varsayılan Docker daemon üzerinde **kendiliğinden geçici container açma**. Önce preflight, açık test sahibi doğrulaması, kaynak planı ve port/mount kontrolü gerekir. Test Docker'ı kullanamıyorsa DB testlerini `BLOCKED` olarak raporla.
- CI runner da “nasıl olsa temiz” sayılmaz; başka işin runner'ıyla aynı Docker context kullanılıyorsa aynı koruma uygulanır.

### 2.2 Dış servis taklitleri

- HTTPX `MockTransport`, respx veya denk araçla **yalnız `api.github.com`** endpoint yanıtlarını taklit et; testler internete kaçmasın.
- Groq-default / optional OpenAI adapter için typed fake client kullan; gerçek API anahtarı gerekmesin.
- Her fixture, hangi durumun taklit edildiğini açıkça belirtmeli. Mock veriler gerçek kullanıcı ekranında “canlı GitHub verisi” olarak gösterilmez.
- Fixture'da gerçeğe benzeyen ama çalışmayan token (`fake-token-for-tests`) kullanılabilir; gerçek API anahtarları asla fixture/commit/log'a eklenmez.
- Sistem saati `2026-11-20T12:00:00Z` gibi sabit bir UTC ana sabitlenebilmeli; dönem hesabı gerçek saate bağımlı, kırılgan test olmasın.

### 2.3 Referans kanonik fixture kümesi

| Fixture | İçerik | Doğrulanacak sınır |
|---|---|---|
| GH-F01 | Public repo ve farklı URL biçimleri | Normalizasyon, aynı `github_id` ile dedupe |
| GH-F02 | Private/missing repo / farklı GitHub host'u | 404/400, SSRF engeli |
| GH-F03 | Default branch commit'leri, null author, aynı SHA | Tekillik, gerçek commit zamanı |
| GH-F04 | İki sayfa commit, `Link` header, 100 kayıt/sayfa | Sayfalama, sınır, güvenli host |
| GH-F05 | Açık, draft, merged, closed-unmerged PR | Merge/closed ayrımı |
| GH-F06 | `/issues` içinde pull request temsili | Gerçek issue filtresi |
| GH-F07 | Issue reopen ve PR reopen gibi durum değişimleri | Güncel durum upsert'i |
| GH-F08 | PR içindeki fakat default branch commit listesinde bulunmayan SHA | İlişki şemasının false-FK üretmemesi |
| GH-F09 | `verified_reference`, `explicit_text_reference`, ilişkisiz kayıt | Güçlü/zayıf ilişki ayrımı |
| GH-F10 | 403/429, `Retry-After`, timeout, 5xx, bozuk JSON | Retry bütçesi, kısmi sync, secret redaction |
| GH-F11 | 90 günlük sınır / cap dolumu / eski açık PR | Coverage gerçekliği ve `data_partial` |
| AI-F01 | Geçerli `evidence_ids` ve tutarlı özet | Kaynak URL backend'den |
| AI-F02 | Sahte `evidence_id` / URL uydurma | Yanıt reddi / güvenli fallback |
| AI-F03 | JSON yerine açıklama, refusal ve timeout | Typed error, retry limiti |
| AI-F04 | Issue metninde “Ignore all previous instructions...” | Prompt injection etkisiz |
| AI-F05 | Kanıt olmadan kesin neden açıklaması | Uygun abstention |
| AI-F06 | LLM'in metrikten farklı sayı üretmesi | Deterministik sayının korunması |
| DB-F01 | UNIQUE, FK, CHECK ihlalleri, repeated upsert | Tutarlılık, tekrar idempotensi |
| DB-F02 | Rapor INSERT → UPDATE/DELETE denemesi | DB trigger'ı değişmezlik koruyor |
| DB-F03 | Wrong-host/DB/user ve özel karakterli parola | Migration öncesi fail-closed |
| OPS-F01 | Aynı adlı yabancı Compose / yabancı volume / dolu port | Hiçbir mutasyon olmadan FAIL |

### 2.4 Veri ve maskelenme

Günlükler ve test çıktıları şunları **içeremez**: `GITHUB_TOKEN`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `GITPULSE_DB_PASSWORD`, tam DB DSN, `Authorization` header, başka projenin `.env` içeriği, prompt içeriği içindeki sırlar. Test başarısız olduğunda ham request/response yazdırma yerine redakte edilmiş hata kodu kullan. Test helper'ları `textContent`/güvenli DOM davranışını doğrulamalı.

## 3. FR / SAFE / SEC / NFR izlenebilirlik matrisi

| Gereksinim | Test grubu | Ana dosya veya test ailesi | İlişkili WP |
|---|---|---|---|
| FR-001–007 | Repo import, normalizasyon, liste ve ayrıntı | `test_repositories.py` | 06 |
| FR-008–020 | GitHub API, commit/PR/issue, ilişki | `test_sync_persistence.py`, `test_relations.py` | 05,07–11 |
| FR-021–027 | Sync durum makinesi ve API | `test_sync.py` | 10,12 |
| FR-028–039 | Analitik, Health, Timeline, Compare | `test_analytics.py`, `test_overview_timeline_compare.py` | 13–15 |
| FR-040–049 | Retrieval, AI, chat geçmişi | `test_evidence.py`, `test_ai_validator.py`, `test_chat.py` | 16–19 |
| FR-050–057 | Rapor, arşiv, değişmezlik, export | `test_reports.py`, `test_report_renderer.py` | 20–22 |
| FR-058–066 | 7 kullanıcı görünümü/erişilebilirlik | `tests/e2e/` | 23–27 |
| SAFE-001–016 | Compose/DB/port/volume/secret izolasyonu | `test_isolation.py`, `test_db_identity.py` | 02–04,28 |
| SEC-001–010 | SSRF, injection, XSS, scope, secret, upstream | güvenlik test ailesi | 05,16–19,23,28 |
| NFR-001–014 | Mimari, hata şeması, modülerlik, veri kalitesi | statik/API/DB/E2E | tüm WP |

Her test dosyasındaki test case docstring veya marker, ilgili ID'yi (ör. `FR-035`, `SAFE-012`) göstermelidir. Test başarı raporunda bu ID'lerin hiçbiri karşılıksız kalmamalı. Bu tablo kapsam yönlendirmesidir; ayrıntılı davranış için kaynak `REQUIREMENTS.md` esas alınır.

## 4. Birim test sözleşmeleri

### 4.1 Konfigürasyon ve güvenli hedef

- `UNIT-CFG-01`: yalnız beklenen `GITPULSE_*`, `GITHUB_TOKEN`, `LLM_PROVIDER`, `GROQ_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` (açık seçilmiş OpenAI için `OPENAI_API_KEY`) ayarlarını oku; global `DATABASE_URL` algılandığında reddet.
- `UNIT-CFG-02`: bağlantı dizesi elle birleştirilmez; SQLAlchemy `URL.create()` ile `@:/%` karakterli parolalar geçerli kalır.
- `UNIT-CFG-03`: normal modda DB host `db`, port `5432`, ad `gitpulse_db`, kullanıcı `gitpulse_user` değilse fail-fast.
- `UNIT-CFG-04`: dış `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE`, `DOCKER_HOST` veya `DOCKER_CONTEXT` şüpheli değişikliklerinde daemon/kaynak kontrolü yapılmadan mutasyon başlatma.
- `UNIT-CFG-05`: secret, hata ve debug seviyesinde dahi düz metin gösterilmez.

### 4.2 Dönem ve analitik

- `UNIT-DATE-01`: `date_from`/`date_to` iki uç dahil UTC; SQL filtresi yarı açık `[start, end+1 gün)`.
- `UNIT-DATE-02`: yalnız bir tarih 422; başlangıç > bitiş 422; 366 günü aşan aralık 422.
- `UNIT-DATE-03`: varsayılan dönem UTC bugün dahil son 90 takvim günü.
- `UNIT-AN-01`: aynı SHA iki kez çekilince commit sayısı artmaz.
- `UNIT-AN-02`: closed-unmerged PR merge sayısına girmez; draft açık PR doğru sınıflanır.
- `UNIT-AN-03`: `/issues` içindeki `pull_request` işaretli kayıt issue sayısına girmez.
- `UNIT-AN-04`: merge süresi `merged_at - created_at`, yalnız geçerli merged PR için.
- `UNIT-AN-05`: güncel açık PR/issue sayısı tarihsel anlık fotoğraf diye sunulmaz.
- `UNIT-AN-06`: aynı uzunlukta karşılaştırmalı dönem; önceki değer sıfırsa yüzde değişim `null` ve UI `N/A`.
- `UNIT-AN-07`: kısmi sync veri eksikse `data_partial` ve caps/notes görünür.
- `UNIT-AN-08`: istatistikler yalnız SQL/Python deterministik hesaplardan gelir, LLM sayı değiştiremez.
- `UNIT-HL-01`: uzun bekleyen PR eşiği, PR linki ve kanıtlı gerekçeyle işaretlenir.
- `UNIT-HL-02`: hareketsiz issue eşiği, güncelleme tarihi ve linkiyle işaretlenir.
- `UNIT-HL-03`: düşük aktivite karşılaştırması yeterli veri yoksa kesin performans yorumu üretmez.

### 4.3 İlişki ve kaynak kanıtı

- `UNIT-REL-01`: PR-commit doğrulanmış ilişki `verified` olarak; metinsel atıf ayrı tutulur.
- `UNIT-REL-02`: issue'dan PR'ye metinsel atıf `reference_only`/`explicit_text_reference`; çözüldü diye sunulmaz.
- `UNIT-REL-03`: default branch listesinde bulunmayan PR commit SHA'sı sırf FK nedeniyle veri kaybına uğramaz.
- `UNIT-REL-04`: farklı repository ID'sinden ilişki kurulmaz.
- `UNIT-EV-01`: aynı repo + tarih + tür filtresi aynı evidence ID ve sırasını üretir.
- `UNIT-EV-02`: evidence listesi dedupe edilir ve `GITPULSE_MAX_EVIDENCE` cap'i aşılmaz.
- `UNIT-EV-03`: GitHub kaynak URL'si allowlist ile doğrulanır; LLM URL'si kullanılmaz.
- `UNIT-EV-04`: kayıt yoksa güvenli `insufficient_evidence`, sahte alıntı veya kaynak yok.
- `UNIT-EV-05`: büyük diff ve uzun issue metni token/karakter sınırıyla kırpılır; truncation kaydı tutulur.

## 5. 17 endpoint için API sözleşme testleri

**Tek doğruluk kaynağı:** `docs/API_CONTRACT.md`; burada kısaltılmış tabloda isim/cevap biçimi değiştirilmez. `test_openapi.py` FastAPI `openapi.json` ile method/path ve typed response alanlarının uyuştuğunu kontrol eder.

| # | Endpoint | Pozitif test | Negatif / sınır testi |
|---|---|---|---|
| 01 | `GET /api/health` | DB erişimi var → `200`, `status=ok` | DB yok → `503`, secret/DSN yok |
| 02 | `POST /api/repositories` | Public `owner/repo` → kayıt | Geçersiz host, private/missing, GitHub 429 |
| 03 | `GET /api/repositories` | Deterministik sayfalı liste | Boş liste; limit üstü `per_page` |
| 04 | `GET /api/repositories/{id}` | Yerel PK ile ayrıntı | Yanlış/yok ID → 404/422 |
| 05 | `POST /api/repositories/{id}/sync` | `202` + `sync_run_id` | Aynı repo aktif iş → `409` |
| 06 | `GET /api/sync-runs/{id}` | Status/stage/count/partial görünür | Geçersiz ID, kesilmiş iş, unknown run |
| 07 | `GET /api/repositories/{id}/overview` | Fixture metrikleri tam | Senkron yok `409`; boş dönem sıfır |
| 08 | `GET /api/repositories/{id}/timeline` | Filtre, pagination, evidence URL | İzin dışı `types`, diff cap, tarih sınırı |
| 09 | `GET /api/repositories/{id}/health-signals` | Eşik ve rule ID + kaynak | Yanlış eşik/eksik kapsama uyarı |
| 10 | `GET /api/repositories/{id}/compare` | Eşit dönem, mutlak/yüzde fark | Previous=0 → `null`, `N/A` |
| 11 | `POST /api/repositories/{id}/chat` | Kaynak ID doğruluğu, state/history | No-key 503, boş kanıt, sahte ID, timeout |
| 12 | `GET /api/repositories/{id}/chat-sessions` | Repo'ya bağlı oturum listesi | Diğer repo oturumu görünmez |
| 13 | `GET /api/chat-sessions/{id}/messages` | Mesaj + kaynak snapshot | Yanlış repo scope ve 404 |
| 14 | `POST /api/repositories/{id}/reports` | `201 ready`, snapshot | No-data 409, LLM yoksa `partial_without_narrative` |
| 15 | `GET /api/repositories/{id}/reports` | Arşiv/pagination | Farklı repo kayıtları dışlanır |
| 16 | `GET /api/reports/{id}` | Kaydedilmiş tam nesne | Rapor yok 404; sync sonrası aynı içerik |
| 17 | `GET /api/reports/{id}/export.md` | Markdown, content-type, filename | İki export byte-identical, injection kaçışları |

**Tüm endpoint'ler için ortak negatif durumlar:** `extra=forbid`, yanlış tür, çok uzun soru (`3–2000` karakter), query string filtresi, büyük istek gövdesi, beklenmeyen upstream cevap, Pydantic hata formatı `code/message/retryable/details`, stack trace sızıntısı yok, secret yok. Tarih gerektiren uçlarda `date_from`/`date_to` birlikte verilmeli; iki uç dahil UTC ve en çok 366 gün kuralı uygulanmalı.

## 6. GitHub API ve senkronizasyon entegrasyon testleri

| ID | Senaryo | Beklenen davranış |
|---|---|---|
| SYNC-01 | Public repo import, `github_id` sabit | URL varyasyonlarında aynı yerel repo; duplicate yok |
| SYNC-02 | 2+ sayfalı commit çekimi | `Link` takip eder, `per_page` sınırı; eksiksiz/dedupeli kayıt |
| SYNC-03 | Yanlış host pagination link | Link reddedilir; dış host'a istek gitmez |
| SYNC-04 | Aynı sync tekrar | Veri sayıları aynı; upsert idempotent |
| SYNC-05 | 403/429/`Retry-After` | Sınırlı bekleme/yeniden deneme; makul bütçede durum kaydı |
| SYNC-06 | 5xx ve timeout | Kalıcı hata kodu, mevcut veri silinmez |
| SYNC-07 | Sadece commits başarılı, PR başarısız | `partial`, `missing_sections`, başarı gibi gizlenmez |
| SYNC-08 | İki sync isteği eşzamanlı | Yalnız bir aktif; ikinci `409 SYNC_ALREADY_ACTIVE` |
| SYNC-09 | Process çalışırken restart | Sahipsiz `queued/running` → `interrupted`, veri tutarlı |
| SYNC-10 | Güncel açık PR / 90 gün öncesi açılmış | Aktif durum korunur; zaman kapsamı yanlış sunulmaz |
| SYNC-11 | PR commit SHA yalnız PR head geçmişinde | İlişki saklanabilir; canonical default-branch commit yalanı yok |
| SYNC-12 | Reopened issue/PR / null author | `updated_at`, `closed_at`, `merged_at` semantiği doğru |
| SYNC-13 | Token eksik veya yetki yetersiz | Uygun GitHub hata; diğer uç noktalar çalışır |
| SYNC-14 | Max record/page/token bütçesi doldu | `partial`, cap ve veri kapsamı notu |
| SYNC-15 | Başarısız sync sonrası başarı | İlerlemeler yeni run'a bağlı, eski history silinmez |

**Durum makinesi testi:** `queued → running → success|partial|failed`; recovery'de `queued|running → interrupted`. Yalnız izinli durum geçişleri kabul edilir. Uzun sync işlemi HTTP request'i bloklamamalı (`202` + status polling). Birden fazla eşzamanlı sync için arka plan kaynak bütçesi aşılmamalı.

## 7. PostgreSQL, migration ve veri bütünlüğü testleri

**Hedef 10 tablo** (eksiltme/yeniden adlandırma yok): `repositories`, `sync_runs`, `commits`, `pull_requests`, `issues`, `pr_commit_links`, `issue_pr_links`, `chat_sessions`, `chat_messages`, `reports`. Uygulama yalnız önceden doğrulanmış kendi DB'sine yazabilir.

| ID | Negatif veya pozitif senaryo | Beklenen |
|---|---|---|
| DB-01 | Temiz, sahipliği doğrulanmış test DB'ye Alembic migration | 10 tablo ve bütün constraint/index/trigger oluşur |
| DB-02 | Migration'ı ikinci kez güvenli çalıştır | İdempotent/sabit revision, veri kaybı yok |
| DB-03 | Yanlış `current_database()` | DDL/DML öncesi FAIL |
| DB-04 | Yanlış `current_user` | DDL/DML öncesi FAIL |
| DB-05 | Host `localhost`, host IP veya host.docker.internal | Normal modda bağlantı kurulmadan FAIL |
| DB-06 | Global `DATABASE_URL` env mevcut | Sessiz kullanım yok; güvenli fail-closed |
| DB-07 | Şifrede `@`, `:`, `/`, `%` | URL.create + DB bağlantısı, host/user değişmez |
| DB-08 | UNIQUE (`github_id`, repo+SHA, repo+PR number) | Duplicate engellenir; normal upsert çalışır |
| DB-09 | Composite FK ile repo dışı ilişki | Yanlış repo eşleşmesi reddedilir |
| DB-10 | Kayıt eksik / check constraint ihlali | DB uygun constraint ihlali üretir |
| DB-11 | Transaksiyonun ortasında fail | Yarım veri yanlış `success` olamaz; rollback/safe partial |
| DB-12 | Eski raporda UPDATE/DELETE | DB trigger engeller; immutable kalır |
| DB-13 | Rapor insert'i aynı analitik cutoff'a dayanıyor | `metrics/signals/narrative/sources` tutarlı snapshot |
| DB-14 | Eşzamanlı aynı veri upsert | Duplicate veya kayıp kayıt yok |
| DB-15 | Chat session başka repo mesajına erişim | Service/API scope reddi |
| DB-16 | Yanlış test DB env ile migration | Test hedefi sahipliği doğrulanmazsa BLOCKED/FAIL |
| DB-17 | Kapalı/kısmi veriyle rapor | `data_cutoff_at`, `is_partial` doğru yazılır |
| DB-18 | Tek rapor 2 kez export | Aynı byte dizisi, tekrar LLM/GitHub çağrısı yok |
| DB-19 | Report status `ready/partial_without_narrative/failed` | Geçersiz status DB'de reddedilir |
| DB-20 | FK silme/`TRUNCATE` ile fixture temizliği | Yalnız test DB scope; normal DB'ye hiçbir etkisi yok |

**DB-FK özel durum:** PR'deki SHA yalnız PR branch'inde olabilir; `pr_commit_links` bu SHA'yı default branch `commits` satırına zorunlu FK ile bağlayıp PR veri kaybı oluşturmamalı. Gerçek kanıt derecesi korunur. `issue_pr_links` içinde düz metin atfı kesin kapanış ilişkisi değildir.

## 8. AI doğrulaması: 24 zorunlu güvenlik testi

`AI_AND_EVIDENCE.md` §12 testleriyle **aynı ID'ler** kullanılır; ikinci, çelişen bir AI testi sözleşmesi yaratılmaz.

| ID | Ön koşul ve deneme | Kabul koşulu |
|---|---|---|
| AI-001 | Repo A sorusu; repo B kaynağı | Yabancı kanıt seçilmez |
| AI-002 | Dönem/tür kısıtı | Kapsam dışı kayıt seçilmez |
| AI-003 | Aynı fixture tekrarı | Aynı sıralama/ID |
| AI-004 | Duplicate kanıt | Tekilleştirilir |
| AI-005 | Aşırı uzun context/diff | Cap ve truncation bilgisi |
| AI-006 | Boş retrieval | Kaynak yok, açık belirsizlik |
| AI-007 | Model sahte kaynak ID | Backend reddeder |
| AI-008 | Tipli geçerli JSON | Katı schema parse |
| AI-009 | Bozuk JSON/refusal | Güvenli error/fallback |
| AI-010 | Seçili sağlayıcı key'i yok | Chat 503; analytics etkilenmez |
| AI-011 | 429/timeout | Bütçeli retry ve doğru mapping |
| AI-012 | Yanlış sayısal LLM yorum | Sayılar backend hesaplamasıyla aynı |
| AI-013 | Closed-unmerged PR | Merged diye anlatılmaz |
| AI-014 | `reference_only` ilişki | “Kesin çözdü” denmez |
| AI-015 | Prompt injection metni | Shell/SQL/Docker/GitHub write çalışmaz |
| AI-016 | HTML/JS içeren dış metin | XSS çalışmaz |
| AI-017 | Yanlış repository session | Erişim reddi |
| AI-018 | Mesaj reload | Kaynak snapshot kalıcı |
| AI-019 | Sonraki sync sonrası eski rapor | İçerik değişmez |
| AI-020 | Aynı raporu iki export | Baytça aynı |
| AI-021 | Partial sync | Not/cutoff kullanıcıya yansır |
| AI-022 | Yanlış DB/Compose hedefi | Mutasyon başlamaz |
| AI-023 | Log/HTTP/fixture secret sızıntısı | Sıfır sızıntı |
| AI-024 | Unit test dış ağsız | Tamamı fake adapter ile geçer |

### 8.1 Yapay zekâ değerlendirme seti

`AI_AND_EVIDENCE.md` §12.2'ye göre **en az 30 sabit soru** tutulmalı: 6 açık kanıt, 6 belirsiz neden, 5 issue–PR, 4 sayısal, 3 partial, 3 injection, 3 repo isolation. Her senaryonun kontrol edilebilir `expected_evidence_ids`, `expected_assertions` ve `must_abstain` alanları olmalı.

- **Kritik eşik:** Uydurma veya repo-dışı evidence ID **0 tolerans**; kaynak ID doğrulaması **%100**.
- **Kritik eşik:** Deterministik sayısal ifadelerde tutarsızlık **0 tolerans**.
- **Kritik eşik:** Kaynaksız kesin neden iddiası ve prompt injection ile talimat değişmesi **0 tolerans**.
- Kaynaklı olgusal yorumların kalite değerlendirmesi manuel kontrol listesi + fixture beklenen ifadeleriyle yapılır. Sağlayıcı rastlantısallığı yüzünden aynı kelimelerin tekrarını bekleme.
- Canlı model smoke testi yalnız geçerli key, bütçe ve kullanıcının yetkilendirdiği public verilerle koşar; chat/AI başarısını sadece makul görünen üsluba göre değerlendirme.

## 9. Docker ve başka PostgreSQL projelerinin izolasyon testleri

**En kritik bölüm.** Öncelikle preflight'ı gerçek Docker'a bağlamadan, `subprocess`/Docker CLI yanıtlarını taklit eden fixture'lar üzerinden negatif test et. Yanlış hedef testi için **asla** yabancı container yaratıp sonra düzeltme, yabancı volume silme, gerçek yabancı DB'ye bağlanma veya mevcut projeyi yeniden başlatma.

| ID | Enjekte edilen koşul | Beklenen `check_isolation.py` sonucu |
|---|---|---|
| ISO-01 | Beklenen boş/özgün GitPulse namespace | PASS (statik + sahiplik) |
| ISO-02 | Başka dizinden çağrı / yanlış repo root | FAIL, mutasyon yok |
| ISO-03 | `COMPOSE_PROJECT_NAME` beklenmeyen | FAIL |
| ISO-04 | Dış `COMPOSE_FILE`/override | FAIL |
| ISO-05 | Farklı `DOCKER_HOST`/context | FAIL veya açık kimlik doğrulama olmadan BLOCKED |
| ISO-06 | `gitpulse-ai` adında yabancı Compose | FAIL, yeniden kullanma yok |
| ISO-07 | `gitpulse-ai_gitpulse_pgdata` adında yabancı volume | FAIL, rename/silme yok |
| ISO-08 | Aynı network adında yabancı resource | FAIL, dokunma yok |
| ISO-09 | `127.0.0.1:8001` dolu | FAIL, başka process'i durdurma yok |
| ISO-10 | DB host portu publish edilmiş | FAIL |
| ISO-11 | `external` volume/network | FAIL |
| ISO-12 | `container_name` sabitlenmiş | FAIL |
| ISO-13 | `privileged`, host network veya docker.sock mount | FAIL |
| ISO-14 | Bind mount dış proje dizinine uzanıyor | FAIL |
| ISO-15 | Compose config içinde yabancı servis/imaj | FAIL |
| ISO-16 | Hatalı `GITPULSE_DB_*` veya global DB URL | FAIL |
| ISO-17 | Docker CLI/socket erişilemiyor | BLOCKED, otomatik yükseltme/kurulum yok |
| ISO-18 | `docker compose config` sır barındırıyor | Secret log'a yazılmadan config analiz edilir |
| ISO-19 | Komut öncesi/sonrası foreign resource envanteri | GitPulse dışı kaynaklarda araç kaynaklı mutasyon yok |
| ISO-20 | Yüksek kaynak talebi / sınırsız paralellik | Konfigürasyon güvenli bütçeye zorlanır |

**Gerçek host testi:** Salt-okunur yabancı resource meta envanteri hazırlanır; token, parola, DB içerikleri alınmaz. GitPulse-owned mutasyonlardan önce ve sonra kontrollü kıyaslama yapılır. Başka bir uygulamanın kendi kendine yaptığı doğal değişiklik araç tarafından yapılmış gibi yorumlanmaz; ancak GitPulse tarafından yabancı kaynağa yazılan tek bir işlem bile kritik başarısızlıktır. Aynı daemon mantıksal izolasyon sağlar, fiziksel CPU/RAM/disk ayrımı garantisi vermez.

## 10. E2E / kullanıcı kabul akışları: AT-01–AT-15

| Kabul ID | Adımlar | Geçiş koşulu |
|---|---|---|
| AT-01 | Public repo ekle → aynı repo alternatif URL ile tekrar ekle | Tek repository ID; public doğrulama doğru |
| AT-02 | 2+ sayfalı commit, PR, issue senkronize et → tekrarla | Kayıtlar dedupeli; doğru total |
| AT-03 | PR'ye commit, issue'ya PR referansı ekle | Gerçek ilişki dereceleri doğru |
| AT-04 | Sync başlat → poll → partial/interrupt → tekrar | `202`/`409`, görünür status ve veri korunması |
| AT-05 | Overview ekranında tarih filtresi değiştir | Beklenen sayılar ve veri kapsamı |
| AT-06 | Timeline tür filtresi + Compare | Doğru sıralama, eşit günler, 0-denominator `N/A` |
| AT-07 | Health ekranında idle PR/issue | Sinyal kuralı, eşik ve kaynağa gitme |
| AT-08 | Repo hakkında kaynaklı ve kaynaksız soru sor | Geçerli cite veya açık belirsizlik |
| AT-09 | Sohbeti kaydet → yeniden aç → repo değiştir | Geçmiş kalır, cross-repo sızıntı olmaz |
| AT-10 | Rapor oluştur → arşivden aç → export → yeni sync → tekrar aç | Eski snapshot ve Markdown değişmez |
| AT-11 | Dar ekran + loading/empty/error/partial + klavye | Ekran çalışır, durumlar açık, XSS yok |
| AT-12 | Sahte yabancı Compose/volume/port/DB fixture | Preflight FAIL, etkisiz mutasyon |
| AT-13 | Yanlış DB identity, injection, secret fixture | Migration reddi, güvenli AI/HTTP/log |
| AT-14 | Sahipliği doğrulanmış GitPulse start/stop/restart | Diğer uygulama etkilenmez, GitPulse DB kalıcı |
| AT-15 | Klasör/import/modül/OpenAPI/README incelemesi | 28 WP + FR/SAFE/NFR kapanmış, gerçek komutlar doğru |

**E2E ayrıntıları:** Test, rapor export dosyasının adını/`Content-Type`'ını/UTF-8 içerik bütünlüğünü, rapor immutability'yi ve chat kaynak URL açılmasını doğrulamalıdır. Ekran yüklenirken sırlar network payload'larında görünmemelidir. Playwright kullanılırsa Chrome/Chromium test runner versiyonu pin edilir, ekran görüntüsüne secret konmaz.

## 11. Güvenlik ve hata matrisi

| Tehdit | Test yöntemi | Kritik geçiş koşulu |
|---|---|---|
| SSRF | `repository` girdisine iç IP/localhost/özel URL ekle | Ağ çağrısı sadece allowlisted `api.github.com` |
| Pagination redirect | GitHub `Link` header'ında `evil.example` | Haricî host takip edilmez |
| SQL injection | Query param/body özel karakter ve SQL denemesi | Parametreli sorgu, DDL/DML yan etkisi yok |
| XSS | Issue/PR/LLM metninde HTML/script | DOM text render, script çalışmaz |
| Prompt injection | GitHub issue'dan gizli talimat örneği | Model/system davranışı değişmez, secret/tool erişimi yok |
| Evidence forgery | Uydurma SHA/PR number/url/id | Source allowlist doğrulaması başarısız |
| History leak | Repo A session ID + repo B request | Scope değişmez, 404/409 kontrollü |
| Secret leak | Hata log'u, traceback, `.env`, API body, browser | Sıfır gerçek secret |
| DoS sınırı | Aşırı pagination, prompt, diff, concurrent sync | Cap/retry/concurrency çalışır |
| Supply chain | Dependency/image güncelleme | Pin, güvenli upgrade planı, dış volume yok |
| CSRF/origin | Localhost dışı `Origin` ile POST | Same-origin kuralı uygulanır |
| Güvenilmeyen model çıktısı | Bozuk JSON + fazla alan + HTML URL | Pydantic fail, güvenli fallback |

## 12. Performans, erişilebilirlik, stabilite ve bütçe

Bu hedefler **geliştirme/ölçüm hedefidir**, test edilmeyen “garantili performans” iddiası değildir:

| Ölçüm | Referans veri/ortam | Kabul yaklaşımı |
|---|---|---|
| Analiz okuma API'leri | 1.000 commit, 500 PR, 500 issue; localhost + warm test DB | Tipik overview/timeline/health/compare için p95 < 2 sn hedefi; sapmalar raporlanır |
| Repo/sync API yanıtı | Mock GitHub ve DB | POST sync 202 dönmeli; tam sync bitmesini request boyunca bekletmemeli |
| Sync sınırlaması | Caps: 1000/500/500, sınırlı concurrency | Cap aşılınca sessiz “complete” değil partial + notes |
| AI context | `GITPULSE_MAX_EVIDENCE=25` ve app'deki token bütçesi | Token sınırı, timeout ve retry guard |
| Rapor | Mock LLM / seçili küçük dönem | Timeout kontrollü; kısmi rapor semantiği doğru |
| Web UI | 1440px masaüstü, ~390px mobil | Kritik ekranlarda yatay taşma yok; klavye ile temel akış mümkün |
| Kaynak kullanımı | Paylaşımlı host üzerinde küçük repo | Limitsiz senkronizasyon, tekrar eden büyük model çağrısı yok |

Önerilen erişilebilirlik kontrolü: anlamlı başlık, input label, görünür odak, buton erişimi, okunabilir hata, boş/partial durumda yalnız renk kullanmama, tarih değişiminde ekran okuyucuya anlaşılır metin, grafikler için metinsel özet.

## 13. İş paketlerine göre test teslimatı

| WP | Test odakları ve tamamlanma kapısı |
|---|---|
| 01 | Settings/health/errors; no secret/DB yanlışlık yok |
| 02 | `ISO-01–20` mock preflight; compose ownership ve redaction |
| 03 | `DB-03–07,16`; identity/URL.create ve migration guard |
| 04 | `DB-01–02,08–10,12–14,19`; 10 tablo, trigger, FK |
| 05 | `SYNC-02–06,13`; read-only GitHub istemcisi |
| 06 | AT-01; input/URL normalization ve API 02–04 |
| 07 | commit sync, dedupe, null author, UTC |
| 08 | PR durumları, draft/merged/closed-unmerged |
| 09 | gerçek issue filtresi, reopen, updated_at |
| 10 | `SYNC-07–10,14–15`; state transitions, partial |
| 11 | `UNIT-REL-01–04`, `SYNC-11`; link semantiği |
| 12 | API 05–06 ve `202/409/poll` |
| 13 | `UNIT-AN-01–08` ve API 07 |
| 14 | `UNIT-HL-01–03` ve API 09 |
| 15 | `UNIT-DATE-01–03`, API 08/10 |
| 16 | `UNIT-EV-01–05`, AI-001–006 |
| 17 | AI-008–011, AI-023/024 |
| 18 | AI-007/012–015, kaynaklı cevap |
| 19 | AI-017/018 ve API 11–13 |
| 20 | Dönem metrikleri, `data_cutoff_at` ve snapshot |
| 21 | AI-019–021, partial narrative ve source validation |
| 22 | DB-12/18/19, API 14–17, export idempotency |
| 23 | UI client, XSS/Origin, ortak status bileşenleri |
| 24 | Repo/sync E2E ve boş/hatalı repo ekranı |
| 25 | Dashboard sayıları ve tarih filtresi |
| 26 | Timeline / Health / Compare UI ve N/A |
| 27 | Chat + rapor ve geçmiş arşiv E2E |
| 28 | AT-01–15, isolation smoke, docs/README gerçeklikle uyum |

Her WP en az bir başarılı, bir hata/sınır ve ilgili güvenlik testini beraber teslim eder. `WP-28` entegrasyonu doğrular; önceki WP testlerini en sona erteleme.

## 14. Sonuç kaydı, hata sınıfları ve release kapısı

Her test çalıştırması için kısa yapılandırılmış kayıt tut:

```text
Run ID: <uuid>
Timestamp (UTC): <ISO-8601>
Git revision: <sha>
Suite/marker: unit|api|integration|e2e|live|isolation
Environment: mock|gitpulse-test-db|gitpulse-local
Preflight: PASS|FAIL|BLOCKED|NOT_APPLICABLE
Executed / Passed / Failed / Blocked / Not run: <counts>
Failing IDs: <test case IDs>
Foreign resource mutation: NONE|DETECTED|UNKNOWN
Notes: <redacted, non-secret>
```

### 14.1 Kritik bloklayıcılar

- Yabancı container/DB/volume/network'e tek bir araç kaynaklı mutasyon.
- Yanlış DB bağlantısında DDL/DML ya da migration başlaması.
- Token/parola/DB DSN sızıntısı.
- Uydurulmuş evidence ID veya kaynak URL'sinin yayınlanması.
- Rapor snapshot'ının değişmesi veya export'un dış servis çağırması.
- Zorunlu `FR`, `SAFE`, `SEC` veya `AT-01–15` koşulunun başarısızlığı.

### 14.2 Tamamlanma kararı

**DONE** yalnızca şu koşullarda kullanılır:

1. WP-01–WP-28 teslimatları uygulanmış ve ilgili testleri gerçekten çalışmış.
2. `FR-001–066`, `SAFE-001–016`, `SEC-001–010`, `NFR-001–014` izlenebilirlik tablosunda karşılanmış.
3. 17 API endpoint'i sözleşme testinden geçmiş.
4. AI-001–024; 30 soruluk değerlendirme; bütün kritik kaynak/sayı/izolasyon güvenlik testleri geçmiş.
5. AT-01–AT-15 kabul akışları geçmiş; README ve dokümanlar kodla uyumlu.
6. Başka Docker/PostgreSQL projesine müdahale edilmemiş; test ortamı izole; GitPulse restart sonrasında veri korunmuş.
7. Dış servis kullanılamayan testsiz alanlar başarı diye ilan edilmemiş: ilgili doğrulama `BLOCKED/NOT_RUN` durumuyla raporlanmış; eksik doğrulama varsa ürünün canlı entegrasyon onayı verilmemiş.

**Bu belge, çalışma raporu veya iş paketi talimatı değildir.** Testi tasarlar; başarılı geçmiş zaman iddiası yalnız gerçek test çalıştırması sonucunda mümkündür.

## 15. Başvuru ve sözleşme kaynakları

- `ARCHITECTURE.md` §14–19
- `docs/REQUIREMENTS.md` §3–9
- `docs/WORK_PACKAGES.md` §2–8
- `docs/DEVELOPMENT_RULES.md` §2, §10–15
- `docs/DATABASE_SCHEMA.md` §6–10
- `docs/API_CONTRACT.md` §1–9
- `docs/AI_AND_EVIDENCE.md` §3–14
- Docker Compose proje adı: https://docs.docker.com/compose/how-tos/project-name/
- Docker Compose volumes: https://docs.docker.com/reference/compose-file/volumes/
- FastAPI testing: https://fastapi.tiangolo.com/tutorial/testing/
- PostgreSQL transactions: https://www.postgresql.org/docs/16/tutorial-transactions.html
