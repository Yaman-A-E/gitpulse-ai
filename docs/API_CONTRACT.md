# GitPulse AI — REST API Sözleşmesi

> **Hedef yol:** `docs/API_CONTRACT.md`  
> **Sürüm:** 1.0 — Tam ürün v1  
> **Tarih:** 20 Kasım 2026  
> **Durum:** Geliştirme için bağlayıcı arayüz tasarımı; endpoint'lerin hâlihazırda uygulanmış olduğu iddia edilmez.  
> **Dayanak:** `ARCHITECTURE.md` v2.0, `docs/REQUIREMENTS.md`, `docs/WORK_PACKAGES.md`, `docs/DATABASE_SCHEMA.md`, `docs/DEVELOPMENT_RULES.md`.  
> **İlgili paketler:** WP-01, WP-06, WP-10–15, WP-18–19, WP-20–22, WP-23–28.

## 0. Ajan için değişmez uygulama kuralları

1. Bu belge yalnız GitPulse AI'ın **tek ve eksiksiz v1 ürününü** tanımlar; kısmi sürüm/MVP gerekçesiyle endpoint çıkarma.
2. API'nin önünde FastAPI + Pydantic, arkasında yalnız GitPulse'ın SQLAlchemy/Alembic ile yönetilen **PostgreSQL 16** veritabanı bulunur. `GET`/`POST` route'ları SQL, GitHub API isteği veya model prompt'u içermez; servis katmanlarını çağırır.
3. **ÖNCELİK-0: Diğer Docker/PostgreSQL projelerine dokunma.** Bütün çalıştırma, migration, test DB ve Docker işlemlerinde `ARCHITECTURE.md` §14, `DEVELOPMENT_RULES.md` §2, `DATABASE_SCHEMA.md` §0 geçerlidir. `scripts/check_isolation.py` fail-closed preflight olmadan mutasyon yok. Bu belge **başka DB üzerinde komut çalıştırmaya izin vermez**.
4. Host erişimi yalnız `http://127.0.0.1:8001` (port boş değilse, açıkça seçilmiş başka localhost portu); veritabanı host portu yayınlanmaz. Aynı-origin frontend `/api/*` çağırır, `CORS` keyfî açılmaz.
5. GitHub entegrasyonu public/salt-okunur; **browser GitHub/Groq/OpenAI token'ını, DB parolasını veya upstream Authorization header'ını asla görmez**.
6. AI cevaplarında **modelin döndürdüğü URL'ler asla yetkili kaynak değildir**. Kaynak ID eşlemesi backend tarafından yapılır. AI güvenilirliği ayrıntılı olarak `AI_AND_EVIDENCE.md` içinde tanımlıdır.
7. Bu dokümanda tanımlı JSON alan adları frontend, backend, test fixture ve rapor snapshot'larında tutarlı kullanılır. Uygulama öncesi sözleşme değişirse hem bu dosya hem ilişkili belgeler birlikte güncellenir.

## 1. Servis ve genel protokol

| Başlık | Norm |
|---|---|
| API öneki | `/api` |
| Sürüm | İlk ürün için path sürümlemesi yok; sözleşme sürümü dosya başlığında |
| Format | `application/json; charset=utf-8` (Markdown export hariç) |
| Frontend | FastAPI'den **aynı origin**: HTML/CSS/vanilla JS/Chart.js |
| Çalışma biçimi | Localhost odaklı, tek uygulama kullanıcısı; kullanıcı hesabı ve OAuth yok |
| Kimlikler | Yerel DB PK `id` = pozitif tamsayı; GitHub `github_id` veya PR `number` ile karıştırma |
| Tarih | `YYYY-MM-DD`, UTC takvim günü, kullanıcıya gösterilen `date_from` ve `date_to` **iki uç dahil** |
| Zaman damgası | Timezone-aware ISO-8601 UTC, ör. `2026-11-20T17:00:00Z`; bilinmiyorsa `null` |
| Tarih SQL sınırı | `[date_from 00:00 UTC, date_to + 1 gün 00:00 UTC)` |
| Varsayılan dönem | Son 90 UTC takvim günü: `date_to = bugün UTC`, `date_from = date_to - 89 gün` |
| Sayfalama | `page` 1'den başlar, `per_page` varsayılan 20, maksimum 100 |
| Metin | UTF-8; dış metinler HTML/Markdown komutu olarak yorumlanmaz |
| JSON güvenliği | `NaN`, `Infinity`, gizli anahtar, ham HTTP header veya HTML stack trace yok |

**Uygulama varsayımları:** Localhost odaklı tasarım **internet üzerinden güvenli çok kullanıcılı servis** anlamına gelmez. İleride başka kullanıcıların erişimine açmak kapsam dışıdır; authentication/authorization olmadan host bind genişletme, reverse proxy veya public deployment yapmak yasaktır. Mutasyon `POST` istekleri için browser'dan gelen `Origin` güvenli biçimde aynı-origin olarak doğrulanmalı; CORS varsayılan kapalı tutulmalıdır. API route'ları PostgreSQL dışındaki hiçbir projenin yapılandırmasını okumaz.

### 1.1 Kanonik tarih ve kapsam davranışı

- Filtre gerektiren `overview`, `timeline`, `health-signals`, `compare`, `chat` ve rapor oluşturma isteklerinde `date_from` ve `date_to` adları kullanılır. İkisi de verilmediyse varsayılan 90 günlük dönem atanır; yalnız biri verilirse `422 DATE_RANGE_INCOMPLETE` döner.
- Başlangıç bitişten büyükse ya da tarih 1970-01-01 – 2999-12-31 aralığı dışındaysa `422 INVALID_DATE_RANGE`; raporlama için çok geniş dönemler uygulama güvenli bütçesine göre `422 DATE_RANGE_TOO_LARGE` (varsayılan en fazla 366 gün). Sınır `.env`/konfigürasyonla yalnız GitPulse için değiştirilebilir; UI da aynı sınırı gösterir.
- Snapshot'a dayalı metriklerde dönemin dışındaki bir olay o dönemde olmuş gibi anlatılmaz. Güncel açık PR/issue sayısı **son senkronizasyon anındaki** durumdur, geçmiş tarihin anlık fotoğrafı değildir.
- Raporların `data_cutoff_at` alanı `NULL` olamaz; bu timestamp yoksa rapor üretilmez ve `409 NO_SYNC_DATA` döner. Sadece son başarılı sync değil, son kullanılabilir ve açıkça nitelendirilmiş partial sync de kapsama kaynak olabilir; `data_partial` durumuna yansır.
- Zaman damgası sorgularda UTC, frontend görüntüleme yerel saat dilimi kullanabilir; backend veri yorumunu buna göre değiştirmez.

### 1.2 Ortak `DataCoverage` nesnesi

Bütün repo verisi döndüren analiz, timeline, compare, chat ve rapor cevapları kapsam bilgisini görünür tutar:

```json
{
  "data_partial": false,
  "data_cutoff_at": "2026-11-20T16:30:00Z",
  "last_successful_sync_at": "2026-11-20T16:30:00Z",
  "sync_status": "success",
  "window_from": "2026-08-22T00:00:00Z",
  "window_to": "2026-11-20T16:30:00Z",
  "default_branch_only": true,
  "missing_sections": [],
  "caps": {"commits": 1000, "pull_requests": 500, "issues": 500},
  "notes": []
}
```

- `window_*`, `data_cutoff_at` ve `last_successful_sync_at`: hiç sync yoksa `null` olabilir; `sync_status`: `never_synced`, `queued`, `running`, `success`, `partial`, `failed`, `interrupted`.
- `missing_sections` kanonik değerleri: `commits`, `pull_requests`, `issues`, `relations`, `commit_details`. Eksik veri uyarısı gizlenmez.
- `caps` uygulama çekim limitleridir; GitHub'ın genel API limiti diye sunulmaz.
- Ürün veri kapsamının başlangıcından daha eski bir tarih sorulduğunda `data_partial=true`, `notes` içinde `requested_period_outside_sync_window` bulunur; kesin rapor sunulmaz.
- Gerekli temel veri hiç yoksa başarılı/boş analiz yerine `409 NO_SYNC_DATA` dönmek uygundur. Gerçekten senkronize edilmiş ancak olay içermeyen dönem için `200` ve sıfır sayım döner; bu iki durum ayrıştırılır.

### 1.3 Ortak hata nesnesi

Hata gövdeleri **tam olarak** şu üst düzey alanları taşır:

```json
{
  "code": "INVALID_REPOSITORY_INPUT",
  "message": "GitHub repository adresi geçerli değil.",
  "retryable": false,
  "details": {"field": "repository"}
}
```

| HTTP | Amaç | Örnek kodlar |
|---|---|---|
| 400 | Sözdizimsel/anlamsal hatalı istek | `INVALID_REPOSITORY_INPUT`, `INVALID_QUERY` |
| 403 | Başka siteden gelen değişiklik isteği (aynı-origin kuralı) | `ORIGIN_NOT_ALLOWED` |
| 404 | Yerel kaynak yok / public repo bulunamadı | `REPOSITORY_NOT_FOUND`, `SYNC_RUN_NOT_FOUND`, `SESSION_NOT_FOUND`, `REPORT_NOT_FOUND`, `GITHUB_REPOSITORY_UNAVAILABLE` |
| 409 | Geçerli ama iş kuralı engeli | `SYNC_ALREADY_ACTIVE`, `NO_SYNC_DATA`, `STALE_SESSION_CONTEXT` |
| 422 | Pydantic alan/tarih doğrulama | `VALIDATION_ERROR`, `INVALID_DATE_RANGE`, `DATE_RANGE_INCOMPLETE`, `DATE_RANGE_TOO_LARGE` |
| 429 | Uygulama/GitHub hız limiti | `RATE_LIMITED`, `GITHUB_RATE_LIMITED` |
| 502 | Haricî servis geçersiz/başarısız yanıtı | `GITHUB_UPSTREAM_ERROR`, `GITHUB_AUTH_FAILED` (sunucudaki GitHub token'ı reddedildi), `LLM_BAD_OUTPUT`, `LLM_UPSTREAM_ERROR` |
| 503 | Gerekli AI/veritabanı yapılandırması yok veya geçici kullanılamaz | `DATABASE_UNAVAILABLE`, `SYNC_UNAVAILABLE` (uygulama kapanırken yeni sync), `LLM_NOT_CONFIGURED`, `LLM_UNAVAILABLE` |
| 504 | Haricî servis zaman aşımı | `UPSTREAM_TIMEOUT` |
| 500 | Uygulama içi beklenmedik hata | `INTERNAL_ERROR` |

`details` asla token, parola, SQL bağlantı dizesi, tam exception, özel header ya da başka proje bilgisi taşımaz. `retryable` yalnız güvenli yeniden deneyimi anlatır; mutasyonun yinelenip yinelenmeyeceği ayrıca kontrol edilir. Hız limiti için güvenli ise `Retry-After` header'ı kullanılabilir.

### 1.4 Ortak liste ve sayfalama biçimi

```json
{
  "items": [],
  "pagination": {"page": 1, "per_page": 20, "total_items": 0, "total_pages": 0}
}
```

- Boş liste `[]`, boş toplam sayfa `0`; `total_pages = ceil(total_items/per_page)`.
- Deterministik sıralama: esas tarih `DESC`, ardından değişmez yerel `id DESC` (aksi endpoint'te belirtilmedikçe).
- Liste item'larında gizli prompt, token, ayrıntılı diff ve iç veri kolonları yoktur.

## 2. Endpoint dizini ve sahiplik

| # | Method | Endpoint | Servis | İlgili paket |
|---|---|---|---|---|
| 01 | `GET` | `/api/health` | system | WP-01/03 |
| 02 | `POST` | `/api/repositories` | repository | WP-06 |
| 03 | `GET` | `/api/repositories` | repository | WP-06 |
| 04 | `GET` | `/api/repositories/{id}` | repository | WP-06 |
| 05 | `POST` | `/api/repositories/{id}/sync` | sync | WP-12 |
| 06 | `GET` | `/api/sync-runs/{id}` | sync | WP-12 |
| 07 | `GET` | `/api/repositories/{id}/overview` | analytics | WP-13 |
| 08 | `GET` | `/api/repositories/{id}/timeline` | timeline | WP-15 |
| 09 | `GET` | `/api/repositories/{id}/health-signals` | analytics | WP-14 |
| 10 | `GET` | `/api/repositories/{id}/compare` | analytics | WP-15 |
| 11 | `POST` | `/api/repositories/{id}/chat` | chat | WP-18/19 |
| 12 | `GET` | `/api/repositories/{id}/chat-sessions` | chat | WP-19 |
| 13 | `GET` | `/api/chat-sessions/{id}/messages` | chat | WP-19 |
| 14 | `POST` | `/api/repositories/{id}/reports` | reports | WP-20/21/22 |
| 15 | `GET` | `/api/repositories/{id}/reports` | reports | WP-22 |
| 16 | `GET` | `/api/reports/{id}` | reports | WP-22 |
| 17 | `GET` | `/api/reports/{id}/export.md` | reports | WP-22 |

**Uygulama kuralları:** Path'teki `{id}` yerel pozitif `BIGINT`tir. `repository_id` farklı alanlarda kullanıldığında aynı yerel PK'yi ifade eder. `OpenAPI` şeması FastAPI tarafından türetilir; bu belgeyle drift olmaması API sözleşme testinde kontrol edilir.

### 2.1 `GET /api/health` (`WP-01`, `WP-03`)

İstek gövdesi yoktur. Yalnız uygulamanın ve **GitPulse veritabanının** çalışabilirliğini kontrol eder; Docker daemon'u, başka container'lar veya başka veritabanları taranmaz. OpenAI/GitHub erişim testi **yapılmaz**, çünkü bu bağımlılıklar yokken non-AI web arayüzü açılabilmelidir.

**`200 OK`:**

```json
{
  "status": "ok",
  "database": "ok",
  "service": "gitpulse-ai",
  "timestamp": "2026-11-20T16:30:00Z"
}
```

GitPulse DB erişilemiyorsa `503` ve ortak hata nesnesi (`code=DATABASE_UNAVAILABLE`, `retryable=true`). Uygulama iç DB URL/parolası, diğer servis bilgileri, container/env ayrıntıları veya genel traceback sağlık yanıtına girmez. Health endpoint'ine authentication eklenmediği için localhost dışına açılmaz. Uygulama sağlık sorgusu yalnız mevcut GitPulse session/connection pool ile `SELECT 1` türü salt-okunur kontrol yapar; migration/DDL çalıştırmaz.

## 3. Repository yönetimi (`WP-06`)

### 3.1 `POST /api/repositories`

**Girdi:** `application/json`, tam olarak bir `repository` alanı:

```json
{"repository": "https://github.com/example/project"}
```

- `repository` için hem `owner/repo` hem `https://github.com/owner/repo` kabul edilir; boş, sonuna başka path/query/hash eklenmiş veya GitHub dışı host reddedilir.
- Girdiden `owner` ve `repo` parçaları ayrılır; **girdi URL'sine HTTP isteği yapılmaz**. Yalnız allowlist `https://api.github.com/repos/{owner}/{repo}`.
- GitHub doğrulaması: repo mevcut, `private=false`, kalıcı `github_id`, `default_branch`, gerçek `html_url`.
- Yeni kayıt: `201 Created`; aynı GitHub ID'si zaten varsa idempotent biçimde `200 OK` ve mevcut kayıt dönülür.

```json
{
  "id": 7,
  "github_id": 123456,
  "full_name": "example/project",
  "owner": "example",
  "name": "project",
  "default_branch": "main",
  "html_url": "https://github.com/example/project",
  "added_at": "2026-11-20T16:40:00Z",
  "last_successful_sync_at": null,
  "sync_status": "never_synced",
  "data_partial": false
}
```

> API `added_at`, DB'deki `repositories.created_at` kolonunun gösterim alias'ıdır. GitHub repository'sinin oluşturulma tarihi değildir. Public repo GitHub'da bulunamıyorsa `404 GITHUB_REPOSITORY_UNAVAILABLE`; GitHub hız limitinde `429`; yanlış girişte `400`/`422`.

### 3.2 `GET /api/repositories`

Query: `page`, `per_page`, opsiyonel `q` (maks. 100 karakter, yalnız yerel tam ad/owner/name filtrelemesi). Yanıt ortak sayfalı `items` listesidir, her item repository DTO'sudur. Varsayılan sıralama: `added_at DESC, id DESC`. API burada GitHub'a tekrar gitmez.

### 3.3 `GET /api/repositories/{id}`

`200 OK`: repository DTO'su + `coverage` (`DataCoverage`) ve `latest_sync_run` (`null` veya `{id,status,stage,created_at,finished_at}`). Geçersiz veya yok ID `404 REPOSITORY_NOT_FOUND`. Reponun kapsamı başka reponun verisini döndüremez.

## 4. Veri senkronizasyonu (`WP-10`, `WP-12`)

### 4.1 `POST /api/repositories/{id}/sync`

**İstek gövdesi:** Boş `{}` veya hiç body; sync politikası server konfigürasyonundan alınır. Kullanıcı serbest GitHub endpoint URL'si, DB host'u ya da sınırsız tarih aralığı veremez.

**Yanıt:** `202 Accepted`:

```json
{
  "sync_run_id": 42,
  "repository_id": 7,
  "status": "queued",
  "stage": "queued",
  "created_at": "2026-11-20T16:45:00Z",
  "status_url": "/api/sync-runs/42"
}
```

- Yanıt başlığında `Location: /api/sync-runs/{id}` bulunur.
- Aynı repo için `queued`/`running` varsa `409 SYNC_ALREADY_ACTIVE` (`details.sync_run_id` etkin çalıştırmayı gösterir); aktif iş DB partial unique index ile de korunur. Yerel repo yoksa `404 REPOSITORY_NOT_FOUND`; gövde `{}` dışında alan içerirse `422 VALIDATION_ERROR`.
- `sync_runs` oluşturma ile task queue tetikleme arasında hata olursa `queued` kaydı sahipsiz bırakılmaz; crash recovery `interrupted` semantiğini uygular.
- Sync varsayılan son 90 günlük **default branch** commit'leri ve eski olsa bile hâlâ açık PR/issue kayıtları ile pencere içinde değişmiş/kapanmış kayıtları kapsar. Çekim başına varsayılan sınırlar: commit 1.000, PR 500, gerçek issue 500; üst sınır dolarsa `partial` notu.
- Sync işi tek FastAPI process'inde kontrollü arka plan görevi olarak çalışır; worker sayısı 1, aynı repo eşzamanlı sync yasak. Repo dışı Docker/DB servisine dokunma.

### 4.2 `GET /api/sync-runs/{id}`

```json
{
  "id": 42,
  "repository_id": 7,
  "status": "running",
  "stage": "pull_requests",
  "created_at": "2026-11-20T16:45:00Z",
  "started_at": "2026-11-20T16:45:02Z",
  "finished_at": null,
  "data_cutoff_at": null,
  "is_partial": false,
  "counts": {"commits_processed": 125, "prs_processed": 30, "issues_processed": 0},
  "error_code": null,
  "coverage_notes": []
}
```

- Kanonik `status`: `queued`, `running`, `success`, `partial`, `failed`, `interrupted`. Bilinmeyen çalıştırma `404 SYNC_RUN_NOT_FOUND`.
- Polling: tarayıcı `status` terminal olana kadar (`success`, `partial`, `failed`, `interrupted`) yaklaşık 2 saniyede bir sorar; bir dakikadan uzun süren işte aralık 5 saniyeye çıkarılabilir. WebSocket gerekmez.
- `coverage_notes` yalnız sabit not kodlarıdır (ör. `commits_cap_reached`, `pull_requests_failed`, `relations_skipped`); GitHub'dan gelen metin içermez.
- `stage`: `queued`, `commits`, `pull_requests`, `issues`, `relations`, `finalizing`, `completed`; DB'nin `stage VARCHAR(40)` içinde saklanır. `completed` terminal aşama etiketidir; terminal `status` değerini gölgelemez.
- Sayıların kaynağı `sync_runs.counts_json`, notların kaynağı redakte edilmiş `checkpoint_json`/repo kapsamıdır. `percent_complete` alanı **zorunlu değildir**: kesin tahmin edilemediği için varmış gibi uydurulmaz.
- Önceki başarılı sync, yeni başarısız/partial sync nedeniyle silinmez; `last_successful_sync_at` yalnız tam başarılı sync'te güncellenir.

## 5. Analitik API (`WP-13`, `WP-14`, `WP-15`)

### 5.1 `GET /api/repositories/{id}/overview`

**Query:** `date_from`, `date_to`, `interval=day|week` (varsayılan `week`). Başarılı yanıt `200`:

```json
{
  "repository_id": 7,
  "period": {"date_from": "2026-10-22", "date_to": "2026-11-20", "timezone": "UTC"},
  "metrics": {
    "commit_count": 76,
    "merged_pr_count": 12,
    "closed_issue_count": 5,
    "open_pr_count_current": 3,
    "open_issue_count_current": 7,
    "mean_pr_merge_hours": 42.5,
    "mean_pr_merge_sample_size": 12
  },
  "activity": [
    {"bucket_start": "2026-11-09", "commit_count": 25},
    {"bucket_start": "2026-11-16", "commit_count": 51}
  ],
  "coverage": {
    "data_partial": false,
    "data_cutoff_at": "2026-11-20T16:30:00Z",
    "last_successful_sync_at": "2026-11-20T16:30:00Z",
    "sync_status": "success",
    "window_from": "2026-08-22T00:00:00Z",
    "window_to": "2026-11-20T16:30:00Z",
    "default_branch_only": true,
    "missing_sections": [],
    "caps": {"commits": 1000, "pull_requests": 500, "issues": 500},
    "notes": []
  }
}
```

**Metrik tanımları:**

- `commit_count`: default branch'te `committed_at` aralığındaki commit sayısı.
- `merged_pr_count`: `merged_at` aralığında; kapalı ama merge edilmemiş PR hariç.
- `closed_issue_count`: **gerçek** issue `closed_at` aralığı; `pull_request` kaydı hariç.
- `open_*_count_current`: son sync anındaki açık kayıtlar, dönem içindeki geçmiş durum değil.
- `mean_pr_merge_hours`: `merged_at-created_at` ortalaması; örneklem yoksa `null` ve `mean_pr_merge_sample_size=0`.
- `activity`: UTC bucket'ları, boş bucket'lar `0`, sıralama artan. `interval=week` için başlangıç ISO pazartesi UTC.

### 5.2 `GET /api/repositories/{id}/timeline`

**Query:** `date_from`, `date_to`, `type=all|commit|pull_request|issue` (varsayılan `all`), `page`, `per_page`.

```json
{
  "repository_id": 7,
  "period": {"date_from": "2026-11-01", "date_to": "2026-11-20", "timezone": "UTC"},
  "items": [
    {
      "event_id": "pr:12:merged",
      "type": "pull_request",
      "event_kind": "merged",
      "event_at": "2026-11-14T11:00:00Z",
      "title": "Improve token handling",
      "summary": "Updates the authentication flow",
      "evidence_id": "pr:12",
      "html_url": "https://github.com/example/project/pull/12",
      "relations": [
        {"target_evidence_id": "commit:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "relation_type": "pr_contains_commit", "confidence": "verified"}
      ]
    }
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 1, "total_pages": 1},
  "coverage": {"data_partial": false, "data_cutoff_at": "2026-11-20T16:30:00Z", "last_successful_sync_at": "2026-11-20T16:30:00Z", "sync_status": "success", "window_from": "2026-08-22T00:00:00Z", "window_to": "2026-11-20T16:30:00Z", "default_branch_only": true, "missing_sections": [], "caps": {"commits": 1000, "pull_requests": 500, "issues": 500}, "notes": []}
}
```

**Semantik:**

- Commit olay zamanı `committed_at`; PR/issue'da oluşturulma, kapanma, merge gibi **gerçekte kaydedilmiş** olaylardan uygun event üretilir. `updated_at` veri değişikliği göstergesidir, audit log olmadığı için tekil tarihsel değişiklik serisi gibi çoğaltılmaz.
- `event_kind`: commit için `committed`; PR için `opened`, `merged` veya (merge edilmeden kapandıysa) `closed`; issue için `opened`, `closed`. Aynı ana denk gelen olayların sırası sabittir.
- `event_id` seçilen repo içinde deterministiktir; `evidence_id` olayın arkasındaki **nesne** kimliğidir. `title` ve `summary` düz metindir; açıklama yoksa `summary` `null` olur.
- `relations[].relation_type`: `pr_contains_commit`, `issue_pr_reference`, `issue_pr_verified_reference`. `confidence`: `verified` veya `reference_only`. Gösterimde `reference_only` kesin düzeltme/çözüm demek değildir.
- PR'nin `pr_commit_links.commit_sha` değeri `commits` tablosunda bulunmasa bile ilişki referansı geçerlidir. Ancak default-branch commit detail'i varmış gibi göstermemek gerekir.
- `GET /timeline` gerçek GitHub zaman geçmişini tam yeniden inşa etmeyi vaat etmez; elde bulunan snapshot kayıtlarına dayalı timeline gösterir.

### 5.3 `GET /api/repositories/{id}/health-signals`

**Query:** `date_from`, `date_to`, opsiyonel `pr_wait_days` (varsayılan 7), `issue_idle_days` (varsayılan 14), `drop_ratio` (varsayılan `0.30`, 0–1 arası). Kötü değer `422`.

```json
{
  "repository_id": 7,
  "period": {"date_from": "2026-10-22", "date_to": "2026-11-20", "timezone": "UTC"},
  "evaluated_at": "2026-11-20T16:30:00Z",
  "signals": [
    {
      "signal_id": "old_open_pr:12",
      "rule": "open_pr_older_than_threshold",
      "severity": "info",
      "entity_evidence_id": "pr:12",
      "threshold": {"unit": "days", "value": 7},
      "observed": {"unit": "days", "value": 9},
      "message": "PR #12 dokuz gündür açık; inceleme gerekebilir.",
      "html_url": "https://github.com/example/project/pull/12"
    }
  ],
  "coverage": {"data_partial": false, "data_cutoff_at": "2026-11-20T16:30:00Z", "last_successful_sync_at": "2026-11-20T16:30:00Z", "sync_status": "success", "window_from": "2026-08-22T00:00:00Z", "window_to": "2026-11-20T16:30:00Z", "default_branch_only": true, "missing_sections": [], "caps": {"commits": 1000, "pull_requests": 500, "issues": 500}, "notes": []}
}
```

- `severity` yalnız bilgi amaçlı `info` veya `warning`; otomatik kalite/güvenlik puanı değildir.
- Sağlık sinyalleri ilgili `evaluated_at` snapshot'ına bağlıdır. `open PR count` ile tarihsel dönem karıştırılmaz.
- Veri yetersizliğinde sinyal `[]` olabilir ama `coverage.notes` içinde `insufficient_data_for_signal` zorunludur; sıfır alarmı “sorunsuz” anlamına gelmez.

### 5.4 `GET /api/repositories/{id}/compare`

**Query:** `date_from`, `date_to`. Backend belirtilen dönemi ve hemen önceki **aynı uzunluktaki UTC gün** dönemini karşılaştırır. Kullanıcı ayrı uzunlukta ikinci dönem seçemez.

```json
{
  "repository_id": 7,
  "current_period": {"date_from": "2026-11-01", "date_to": "2026-11-14", "timezone": "UTC"},
  "previous_period": {"date_from": "2026-10-18", "date_to": "2026-10-31", "timezone": "UTC"},
  "metrics": [
    {"key": "commit_count", "current": 32, "previous": 40, "absolute_change": -8, "percentage_change": -20.0},
    {"key": "merged_pr_count", "current": 0, "previous": 0, "absolute_change": 0, "percentage_change": null}
  ],
  "coverage": {"data_partial": false, "data_cutoff_at": "2026-11-20T16:30:00Z", "last_successful_sync_at": "2026-11-20T16:30:00Z", "sync_status": "success", "window_from": "2026-08-22T00:00:00Z", "window_to": "2026-11-20T16:30:00Z", "default_branch_only": true, "missing_sections": [], "caps": {"commits": 1000, "pull_requests": 500, "issues": 500}, "notes": []}
}
```

- `previous=0` ise `percentage_change=null` (UI: `N/A`), sıfır bölme yok.
- `coverage.window_from` önceki dönemi kapsamıyorsa `data_partial=true` + `previous_period_outside_sync_window` notu; fark güvenilir sayı gibi sunulmaz.
- `metrics[].key`: `commit_count`, `merged_pr_count`, `closed_issue_count`; tanımlar `overview` ile aynıdır. `percentage_change` 1 ondalığa yuvarlanır.
- Açık PR/issue **güncel durum** metrikleri geçmiş iki dönem için karşılaştırılmaz.

## 6. AI sohbet API'si (`WP-18`, `WP-19`)

### 6.1 `POST /api/repositories/{id}/chat`

**Body:**

```json
{
  "question": "Geçen ay authentication sisteminde ne değişti?",
  "session_id": null,
  "date_from": "2026-10-22",
  "date_to": "2026-11-20",
  "types": ["commit", "pull_request", "issue"],
  "include_diff": false
}
```

- `question`: boşluklar temizlendikten sonra 3–2.000 karakter. Ek yüksek güvenlik/LLM maliyet bütçesi sunucu ayarlarıyla uygulanır.
- `session_id` opsiyonel. Verilmişse session'ın `repository_id`'si path'teki id ile **eşit** olmalı. Aksi `409 STALE_SESSION_CONTEXT` (oturum var ama başka repo) veya `404 SESSION_NOT_FOUND`.
- `types` değerleri allowlist'ten, yinelenmiş türler tekilleştirilir; boş liste `422`.
- `include_diff=true` olsa bile yalnız ilgili ve üst limitli birkaç commit detail fetch yapılır; diff yokluğu `coverage.notes`/`uncertainty_notes` içinde gösterilir.
- **Kayıt sırası:** Önce geçerli user mesajı ve session atomik saklanır; ardından evidence retrieval + LLM çağrısı. Başarılı ve doğrulanmış cevap tek assistant mesajı olarak kaydedilir. LLM başarısızsa uydurma assistant mesajı yazılmaz; session'daki son user mesajı kalır.

**`200 OK`** (yeni veya devam eden session; server'da yeni mesaj üretilir):

```json
{
  "session_id": 21,
  "user_message_id": 88,
  "assistant_message_id": 89,
  "repository_id": 7,
  "answer": "İlgili PR ve commit kayıtları token yenileme davranışındaki değişiklikleri gösteriyor.",
  "sources": [
    {
      "evidence_id": "pr:12",
      "type": "pull_request",
      "title": "Improve token handling",
      "event_at": "2026-11-14T11:00:00Z",
      "html_url": "https://github.com/example/project/pull/12",
      "confidence": "verified"
    }
  ],
  "uncertainty_notes": ["PR açıklaması değişikliğin tam gerekçesini açıkça belirtmiyor."],
  "insufficient_evidence": false,
  "model_id": "CONFIGURED_MODEL_ID",
  "coverage": {"data_partial": false, "data_cutoff_at": "2026-11-20T16:30:00Z", "last_successful_sync_at": "2026-11-20T16:30:00Z", "sync_status": "success", "window_from": "2026-08-22T00:00:00Z", "window_to": "2026-11-20T16:30:00Z", "default_branch_only": true, "missing_sections": [], "caps": {"commits": 1000, "pull_requests": 500, "issues": 500}, "notes": []}
}
```

- LLM'in yapılandırılmış **iç** cevabı: `answer`, `evidence_ids[]`, `uncertainty_notes[]`, `insufficient_evidence`. Public API `sources` alanını **backend allowlist** eşlemesinden inşa eder; modelden gelen URL yayınlanmaz.
- Kanıt yoksa `200 OK`, `insufficient_evidence=true`, `sources=[]`, sınırlılığı açıklayan cevap. Model çağrısı yapılıp yapılmaması kanıt durumuna göre belirlenir; kanıt yoksa güvenli şablon da kullanılabilir, **uydurma olgusal cevap verilmez**.
- LLM key yoksa `503 LLM_NOT_CONFIGURED` (var olan user mesajını sahte assistant cevabıyla tamamlamaz); frontend AI unavailable durumu gösterir. Uygulama, config yokluğunu çağrı öncesi kontrol ederek user mesajını saklayıp saklamama kararını deterministik ve test edilebilir biçimde verebilir; **tercih edilen politika:** config yoksa session/user mesajı oluşturulmadan `503`.
- Büyük/tekrarlı soru için sınırlı concurrency ve budget; gizli bilgiler loglanmaz.

### 6.2 `GET /api/repositories/{id}/chat-sessions`

Query: `page`, `per_page`. Yanıt ortak `items`/`pagination` biçiminde:

```json
{
  "items": [
    {"id": 21, "repository_id": 7, "title": "Authentication changes", "created_at": "2026-11-20T16:00:00Z", "updated_at": "2026-11-20T16:55:00Z", "message_count": 2}
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 1, "total_pages": 1}
}
```

### 6.3 `GET /api/chat-sessions/{id}/messages`

Query: `page`, `per_page` (mesajlarda **artan** `created_at, id` sırası). Session'ın bağlı repo kimliği kontrol edilir; liste yalnız bu session'ın mesajlarını döndürür. Yanıtta `session` nesnesi + `items` + `pagination`:

```json
{
  "session": {"id": 21, "repository_id": 7, "title": "Authentication changes", "created_at": "2026-11-20T16:00:00Z", "updated_at": "2026-11-20T16:55:00Z"},
  "items": [
    {"id": 88, "role": "user", "content": "Geçen ay ne değişti?", "created_at": "2026-11-20T16:54:00Z", "evidence": [], "model_id": null},
    {"id": 89, "role": "assistant", "content": "PR #12 ...", "created_at": "2026-11-20T16:55:00Z", "evidence": [{"evidence_id": "pr:12", "type": "pull_request", "url": "https://github.com/example/project/pull/12"}], "model_id": "CONFIGURED_MODEL_ID"}
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 2, "total_pages": 1}
}
```

> Şema notu: `chat_messages.evidence_json` kaynakların kayıt anındaki snapshot'ıdır; geçmişi açarken mevcut GitHub kayıtlarıyla sessizce yeniden hesaplanmaz. Oturum tek repository'ye bağlıdır; ID tahmini ile diğer repo bağlamına geçiş yoktur.

## 7. AI gelişim raporu API'si (`WP-20`–`WP-22`)

### 7.1 `POST /api/repositories/{id}/reports`

**Body:**

```json
{"date_from": "2026-11-01", "date_to": "2026-11-14"}
```

- Rapor oluşturma **tek istek içinde** analytics/signal snapshot, evidence selection, LLM anlatısı ve `reports` tablosuna **bir defalık INSERT** tamamlar. Uzun süreç için timeout/concurrency bütçesi uygulanır; rapor için ayrı queue/tablo eklenmez.
- Girdi tarihleri iki uç dahil UTC günleridir. Repo'nun kullanılabilir sync verisi yoksa `409 NO_SYNC_DATA`.
- Anlatı başarılı ve backend evidence validation geçtiyse `status=ready`, `is_partial` sadece veri kapsamına göre; `narrative` dolu, `model_id` ve `prompt_version` kaydedilmiş.
- LLM yok veya başarısızsa **deterministik metrik/sinyal üretimi mümkünse** `status=partial_without_narrative`, `narrative=null`, `is_partial=true`; gerekçe kaydedilmiş snapshot/meta'da açık. Bu durumda API `201` ile **tam AI raporu değil, işaretlenmiş kısmi kayıt** dönebilir. `status=failed` yalnız hiçbir kullanılabilir rapor üretilemeyen fakat hata durumu izlenen kayıt için kullanılabilir; böyle bir kaydı UI tam rapor diye sunmaz.
- Model servis maliyeti sebebiyle kullanıcı açık rapor oluşturma eylemi yaptığında çağrı başlatılır; arşiv görünümü/dışa aktarma LLM çağrısı yapmaz.

**`201 Created`:**

```json
{
  "id": 30,
  "repository_id": 7,
  "status": "ready",
  "period": {"date_from": "2026-11-01", "date_to": "2026-11-14", "timezone": "UTC"},
  "generated_at": "2026-11-20T17:05:00Z",
  "data_cutoff_at": "2026-11-20T16:30:00Z",
  "is_partial": false,
  "model_id": "CONFIGURED_MODEL_ID",
  "prompt_version": "report-v1",
  "metrics": {"commit_count": 32, "merged_pr_count": 4, "closed_issue_count": 2},
  "signals": [],
  "narrative": "Bu dönemde ... [pr:12]",
  "sources": [{"evidence_id": "pr:12", "type": "pull_request", "html_url": "https://github.com/example/project/pull/12"}],
  "notes": [],
  "immutable": true
}
```

- `metrics`, `signals`, `sources` DB'de sırasıyla `metrics_json`, `signals_json`, `sources_json` snapshot'larıdır. `notes` metadatası gerekiyorsa ayrı kolon eklemeden bu snapshot'larda açık sürümlü bir `coverage` bölümüyle saklanmalıdır.
- `status` DB'ye tam olarak `ready`, `partial_without_narrative`, `failed` olarak gider (gereksinim dosyasındaki örnek `success` değil, kanonik DB enum'u esas alınır).

**Uygulama notu:**
- Yanıttaki `metrics`, saklanan `metrics_json` snapshot'ının tamamıdır (`report-metrics-v1`: `metrics`, `activity`, `comparison`, `coverage`, `ai_failure_code`, `report_notes`; ayrıntı AI_AND_EVIDENCE §9.2). Yukarıdaki örnekte yalnız sayılar gösterilmiştir.
- `notes`, kapsam notları ile anlatı notlarının birleşimidir.
- Modelin hız limiti (`429`, `Retry-After`) rapor kaydı oluşturmaz.

### 7.2 `GET /api/repositories/{id}/reports`

Query: `page`, `per_page`. Yanıt `items` listesi (`id`, `status`, `period`, `generated_at`, `data_cutoff_at`, `is_partial`, kısa özet: `summary`, anlatının özet bölümünden en çok 200 karakter, anlatı yoksa `null`), ayrıca `repository_id` ve `pagination`. Sıralama `generated_at DESC, id DESC`. Arşiv listesi LLM çağırmaz ve yeni analiz üretmez.

### 7.3 `GET /api/reports/{id}`

`200 OK`: `POST /reports` sonucundaki ayrıntılı **kaydedilmiş snapshot**. Yeni sync sonrası id aynıysa response `metrics/signals/narrative/sources` değişmez. Yok ID `404 REPORT_NOT_FOUND`.

### 7.4 `GET /api/reports/{id}/export.md`

`200 OK`, `Content-Type: text/markdown; charset=utf-8`, `Content-Disposition: attachment; filename="gitpulse-report-<id>.md"`.

Çıktı örneği:

```markdown
# GitPulse AI Development Report

- Repository: example/project
- Period (UTC): 2026-11-01 — 2026-11-14
- Data cutoff: 2026-11-20T16:30:00Z
- Status: ready

## Metrics
- Commits: 32
- Merged PRs: 4

## AI Narrative
Bu dönemde ... [PR #12](https://github.com/example/project/pull/12)

## Evidence
- pr:12 — https://github.com/example/project/pull/12
```

- Export **yalnız veritabanındaki rapor snapshot'ını okur**; GitHub API/LLM/analytics yeniden çağrılmaz.
- Markdown içinde dış metin kaçışlanır/bağlantılar backend doğrulanmış GitHub URL'lerinden üretilir; sırlar ve sistem prompt'u dahil edilmez.
- Aynı snapshot iki kez export edildiğinde dosya içeriği bayt bazında aynı olmalıdır (export zamanı gibi değişken meta eklenmez).

## 8. Validasyon ve güvenlik sınırlamaları

### 8.1 Input sınırları

| Alan | Kabul edilen | Hatalı durumda |
|---|---|---|
| `repository` | `owner/repo` veya tam `https://github.com/owner/repo` | 400/422 |
| `id`, `session_id` | Pozitif `BIGINT` | 422/404 |
| `date_from`,`date_to` | Birlikte `YYYY-MM-DD`, tarih aralığı geçerli | 422 |
| `page` | 1–100000 (DB/sıralama maliyeti ayrıca sınır) | 422 |
| `per_page` | 1–100 | 422 |
| `q` | 0–100 karakter | 422 |
| `question` | 3–2.000 karakter (trim sonrası) | 422 |
| `types` | 1–3 eleman, allowlist | 422 |
| `include_diff` | `true/false` | 422 |
| `interval` | `day`, `week` | 422 |
| `pr_wait_days` | 1–365 | 422 |
| `issue_idle_days` | 1–365 | 422 |
| `drop_ratio` | 0–1 | 422 |

Pydantic `extra=forbid` uygulanır; bilinmeyen JSON parametreleri sessiz kabul edilmez. Veri boyutu sınırları (request byte, soru uzunluğu, LLM context, diff, pagination, sync caps) server'da zorunludur. Kullanıcı query parametresi serbest SQL/filter expression'a dönüştürülmez.

### 8.2 URL / SSRF / XSS

- Kullanıcının girdiği repo URL'si **asla** HTTP hedefi yapılmaz; owner ve repo doğrulandıktan sonra tek sabit `https://api.github.com` host'unda yol parametresi üretilir.
- `Link` pagination URL'leri GitHub API HTTPS host'u ve beklenen endpoint/query sınırları dışında takip edilmez.
- `html_url` alanları GitHub nesnesinden gelir, güvenli URL allowlist doğrulamasından geçer; LLM'e URL üretme yetkisi yok.
- Browser dış metinleri güvenli DOM (`textContent`, güvenli node creation) ile render eder; LLM yanıtı/issue body HTML olarak çalışmaz.
- GitHub API'ye sadece `GET`/salt-okunur yöntem; GitHub'a içerik yazma yok. API key veya token local storage'a, log'a, API response'a konmaz.

### 8.3 Servis hatasında dayanıklılık

- GitHub erişimi başarısızsa önceki veriler silinmez. Sync `partial`/`failed` durumuna geçer, `error_code` ve kapsam durumu açık tutulur.
- LLM yoksa `/overview`, `/timeline`, `/health-signals`, `/compare`, `/reports` arşiv ve export çalışmaya devam eder. Chat yeni cevap üretemediğini açık bildirir.
- Server process restart sonrası `running`/sahipsiz `queued` sync kayıtları `interrupted` olarak tutarlı temizlenir; yabancı container'a müdahale edilmez.
- Aynı istekten kaynaklanan hata nedeniyle transaction kısmen commit edilip yanlış `ready` rapor oluşturulmamalıdır.

## 9. OpenAPI, testler ve izlenebilirlik

### 9.1 Sözleşme testleri

1. `GET /api/health`: DB erişim hatasında iç connection string döndürmeden `503`.
2. Repo ekleme: valid public/invalid host/private/404/rate limit; çift eklemede aynı ID.
3. Sync: `202` + run ID; ikinci aktif sync `409`, polling terminal duruma ulaşır.
4. PR/issue ayrımı: GitHub `/issues` PR kaydını issue sayısına katma.
5. `overview`: aynı fixture üzerinden deterministik sayaç; açık sayıların güncel snapshot anlamı.
6. `timeline`: ilişki `verified/reference_only` doğru ve kaynak URL'si doğrulanmış.
7. `compare`: eşit gün uzunluğu; önceki sıfırsa yüzde `null`.
8. AI chat: kaynaksız soru, yanlış repo session'ı, geçersiz evidence ID ve LLM timeout.
9. History: kaynak referansı reload sonrası korunur, chat session repository kapsamını değiştirme.
10. Rapor: immutable snapshot, iki export'un baytça eşitliği, eksik LLM için partial durum.
11. Güvenlik: SSRF, HTML injection, başka repo ID sızması, `.env`/token/log sızıntısı.
12. Operasyon: yanlış DB host/Compose kimliği/volume sahipliği testinde **preflight fail**; yalnız GitPulse test DB'sine yaz.
13. `openapi.json`: route, method ve request/response field'ları bu sözleşmeyle eşleşir.

### 9.2 GitHub ve LLM adapter kontratları

GitHub çekim ayrıntıları `ARCHITECTURE.md` §7 ve WP-05–11 ile sınırlıdır. LLM structured output ve evidence doğrulaması `AI_AND_EVIDENCE.md` ile belirlenir; bu API dışarı LLM sağlayıcısının ham yanıtını sızdırmaz. **Tüm haricî servis testleri varsayılan olarak mock transport ile çalışır; canlı GitHub/Groq API anahtarı test zorunluluğu değildir.**

### 9.3 Tamamlanma kapısı

- 17 endpoint sözleşme testleriyle geçer; frontend bunları gerçek uygulama akışında kullanabilir.
- Secret'lar HTTP / log / git içinde görünmez.
- GitPulse dışında Docker/DB mutasyonu yok; testlerde önce/sonra envanter tutarlıdır.
- `data_partial` ve `insufficient_evidence` kullanıcıya gerçekten görünür; hatalı veri sahte başarı gibi işlenmez.
- `README.md` kurulum/örnek istekleri bu endpoint'lerle tutarlıdır.

## 10. Kaynaklar ve uygulama notları

- GitHub REST API — Repositories: https://docs.github.com/en/rest/repos/repos
- GitHub REST API — Commits: https://docs.github.com/en/rest/commits/commits
- GitHub REST API — Pull requests: https://docs.github.com/en/rest/pulls/pulls
- GitHub REST API — Issues: https://docs.github.com/en/rest/issues/issues
- GitHub REST API — Pagination: https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api
- FastAPI — OpenAPI response schema: https://fastapi.tiangolo.com/advanced/additional-responses/
- PostgreSQL — Transactions and Constraints: https://www.postgresql.org/docs/16/ddl-constraints.html

> **Son talimat:** Uygulama ajanı bu endpoint sözleşmesini önce Pydantic DTO/OpenAPI ve mock API testlerine çevirir, sonra modülleri birbirine bağlar. Tasarımın hiçbir noktası başka bir Docker veya PostgreSQL projesinin kaynaklarına erişmek için gerekçe sayılamaz.
