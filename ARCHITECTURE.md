# GitPulse AI — Nihai Sistem Mimarisi ve Uygulama Sözleşmesi

> **Belge:** `ARCHITECTURE.md`  
> **Sürüm:** 2.0 — Tam ürün, modüler mimari  
> **Güncelleme tarihi:** 20 Kasım 2026  
> **Proje:** GitPulse AI — Yapay Zekâ Destekli GitHub Proje Geliştirme ve Analiz Platformu  
> **Durum:** Tasarım ve uygulama talimatı. Bu belgede tarif edilen sistemin önceden uygulanmış olduğu varsayılmaz.  
> **Kullanım:** Bu belge, geliştirmeyi gerçekleştiren yazılım ajanı veya geliştirici için normatif mimari kaynaktır.

## 0. Belgenin uygulanma biçimi ve öncelik sırası

Bu belge **tamamlanmış v1 ürününün hedef tasarımıdır**; prototip, kısmi demo veya ileride tamamlanacak bir ilk aşama değildir. Buradaki desteklenen özelliklerin tamamı geliştirme sonunda çalışmalı, test edilmeli ve belgelenmelidir. Ürünün sınırları belirlenmiş olması, özelliklerin ertelendiği anlamına gelmez.

Geliştirmede şu sıralama uygulanır:

1. **Mevcut başka projeleri korumak:** Docker, PostgreSQL, ağ, port, volume, dosya ve sırların çakışmaması; belirsizlikte durmak.
2. **Veri ve güvenlik doğruluğu:** GitHub'dan yalnızca yetkilendirilmiş salt-okunur veri, deterministik metrikler, doğrulanmış AI kanıtları.
3. **Sözleşmeye uygunluk:** Bu belge, ardından `REQUIREMENTS.md`, `DATABASE_SCHEMA.md`, `API_CONTRACT.md`, `AI_AND_EVIDENCE.md` ve diğer belgeler.
4. **Modülerlik:** HTTP katmanı, GitHub API, eşitleme, analiz, retrieval, LLM, rapor ve depolama katmanlarının açık sorumlulukları.
5. **Kullanılabilirlik:** Hızlı açılan ve hata durumlarında anlaşılır geri bildirim veren arayüz.

**Koruma kuralı (fail-closed):** Mevcut Docker ortamının hangi projeye ait olduğu kesin değilse, bir volume veya portun sahipliği doğrulanamıyorsa, ortam değişkenleri beklenenden farklıysa ya da gerekli tekil bir dosyanın hangi projeye ait olduğu belirsizse **hiçbir değişiklik yapma**; işlemi durdur ve sebebi raporla. Yanlış proje üzerinde otomatik düzeltme yapma.

Bu belge ve sonraki teknik belgeler ürün/mimari dilinde yazılır. Ürün tanımı, geliştirme organizasyonunu veya uygulamayı kaç kişi gerçekleştirdiğini açıklamaz.

---

## 1. Ürünün amacı ve mevcut GitHub özelliklerinden farkı

### 1.1 Problem

GitHub commit, pull request (PR), issue, katkıcı istatistikleri ve temel aktivite grafiklerini sunar. Copilot gibi araçlar kod ve repository hakkında açıklamalar da üretebilir. Buna rağmen belirli bir dönemde **neler değişti, hangi sorunlarla ilişkili, hangi gelişme sinyalleri görüldü ve bütün bu sonuçların kaynakları neler?** sorularını **aynı yöntemle üretilen, saklanabilen ve karşılaştırılabilen** tek raporda cevaplamak hâlâ ayrı bir iş akışıdır.

### 1.2 Ürünün vaadi

GitPulse AI, herkese açık GitHub repository'lerinin geçmiş verilerini alıp ilişkisel olarak saklayan, doğrulanabilir analizler üreten, kaynaklı doğal dilde soru-cevap sağlayan ve tarih aralıklarına göre **kalıcı, tekrar görüntülenebilir proje gelişim raporları** oluşturan web uygulamasıdır.

### 1.3 Dört temel ürün yeteneği

| Yetenek | Kullanıcının elde ettiği değer | Sınır |
|---|---|---|
| **Change Intelligence** | Commit / PR / issue olaylarından dönemsel değişim hikâyesi ve ilişki grafiği | Kanıtlanmamış nedenler kesin olarak ifade edilmez |
| **Evidence-Based AI Assistant** | GitHub geçmişini doğal dille sorgulama; yanıtların yanında tıklanabilir kaynaklar | Genel amaçlı kod yazma ajanı değildir |
| **Development Health** | Açık ve bekleyen PR'lar, issue birikimi, aktivite değişimleri gibi ölçülebilir inceleme sinyalleri | Kesin kalite/güvenlik skoru veya geliştirici notu değildir |
| **Project Evolution Reports** | Kaydedilebilen, aynı veri anlık görüntüsüne bağlı, dönemsel analiz ve önceki dönem karşılaştırması | Eski raporlar yeni senkronizasyonda sessizce değişmez |

### 1.4 Özgünlük sınırı

Proje, GitHub Insights/Copilot'ın bütün özelliklerini yeniden yazmaz. Farkı, GitHub verileri üzerinde **tek bir doğrulanabilir rapor ve inceleme sistemi** kurmasıdır. Piyasada benzer analiz platformlarının bulunduğu kabul edilir; evrensel özgünlük iddiasında bulunulmaz.

---

## 2. Tam ürün v1 kapsamı ve kesin sınırları

### 2.1 Tamamlanması zorunlu fonksiyonlar

1. Birden fazla **public** GitHub repository'sini URL veya `owner/repo` ile tanımlama, listeleme, ayrıntı görüntüleme ve seçme.
2. Repository erişimini, `github_id`'yi ve varsayılan branch'i GitHub API ile doğrulama.
3. Commit, PR, gerçek issue ve temel PR–commit / PR–issue ilişkilerini sayfalı API çağrılarıyla senkronize etme.
4. İlk ve tekrar senkronizasyonu; durum, hata, ilerleme, son başarılı zaman ve eksik veri bilgisiyle yönetme.
5. Dashboard: tarih filtresi, özet metrikler, zaman grafikleri, PR/issue durumları, güncellik göstergesi.
6. Timeline: tarih sıralı commit/PR/issue olayları, filtreler ve GitHub kaynak bağlantıları.
7. Development Health: basit ve açıklanabilir kural sinyalleri (uzun bekleyen PR, işlem görmeyen issue vb.).
8. İki eşit uzunluktaki dönem için **aynı repository içinde** temel metrik karşılaştırması.
9. LLM destekli soru-cevap: tarih/kayıt türü kapsamı, kanıt arama, kaynak ID doğrulaması, belirsizlik bildirimi.
10. Gerekli durumlarda belirli commit ayrıntısını/diff bilgisini isteğe bağlı ve boyut sınırlı çekme.
11. Dönem raporu oluşturma: metrik tablosu + sinyaller + kanıta bağlı AI anlatısı + kaynaklar.
12. Rapor arşivi: listeleme, ayrıntı açma, kaydedilen sürümün aynen gösterimi ve **Markdown dışa aktarma**.
13. Temel kullanıcı deneyimi: geçerli/boş/hatalı/kısmi veri/hız limiti/LLM yapılandırılmadı durumlarında anlaşılır ekranlar.
14. Birim, API, entegrasyon ve uçtan uca kabul testleri; örnek veri ve kurulum/dokümantasyon.

### 2.2 Bilinçli olarak desteklenmeyen kullanım alanları

Bu bölüm, ertelenmiş iş listesi değil, **ürün sınırıdır**. Aşağıdakiler v1'e eklenmeyecek:

- Private GitHub repository ve kullanıcı adına OAuth/GitHub App erişimi.
- GitHub'a yazma, issue kapatma, PR açma, repo kodunu değiştirme, repository clone veya kod çalıştırma.
- Gerçek güvenlik açığı taraması, otomatik kod review onayı, zorunlu kalite puanı.
- Bireysel çalışan/geliştirici performans değerlendirmesi.
- Kuruluş ölçeğinde özel metrikler, farklı repository'ler arasında performans sıralaması.
- E-posta gönderimi, haricî bildirim sistemi, ödeme, sosyal özellikler.
- Vektör veritabanı, yerel LLM barındırma, çoklu ajan, Redis, Celery, Kubernetes, mikroservisler.
- Genel internetten herkese açık barındırma ve çok kullanıcılı kimlik yönetimi.
- Sınırsız tarihsel kayıt veya her commit'in bütün diff'ini koşulsuz depolama.

**Tamamlanma standardı:** Zorunlu listede bulunan her özellik tamamlanıp test edilmeden proje bitmiş sayılmaz; desteklenmeyen alanların eklenmesi tamamlanma şartı değildir.

---

## 3. Mimari kararlar — tek doğruluk kaynağı

| Karar | Seçim | Gerekçe |
|---|---|---|
| Mimari stil | **Modüler monolit** | Tek dağıtım, açık modül ayrımı, düşük operasyon yükü |
| Backend | **Python 3.12 + FastAPI** | Asenkron API istemcisi, tipli sözleşmeler, kolay test |
| Veri erişimi | **SQLAlchemy 2 + Alembic + psycopg 3** | Kalıcı ilişkisel veri ve yönetilebilir migration |
| Veritabanı | **Yalnız GitPulse'a ait PostgreSQL 16 container'ı** | Güvenilir transaction, indeksleme ve izolasyon |
| Frontend | **HTML5/CSS3/vanilla JS + Chart.js** | Ayrı derleme zinciri olmadan sade web projesi |
| Frontend sunumu | **FastAPI'nin aynı origin'inden** | Ayrı Node sunucusu, proxy ve CORS gerektirmeme |
| GitHub | **Resmî REST API, public, salt-okunur** | Belgeli ve denetlenebilir kaynak |
| LLM | **GroqCloud varsayılan + opsiyonel OpenAI, sunucu taraflı LLM adaptörü** | Local GPU ve model sunucusu yok; model yapılandırılabilir |
| Retrieval | **PostgreSQL araması + deterministik filtre/sıralama** | Kanıtların anlaşılabilir ve doğrulanabilir olması |
| Rapor | **Saklanan immutable snapshot + Markdown export** | Sonradan yeniden üretmeden okunabilir kayıt |
| İlerleme işleri | **Tek FastAPI process içinde kontrollü senkronizasyon** | Haricî kuyruk gerektirmeyen sınırlı iş yükü |
| Yerel çalıştırma | **Ayrı Docker Compose proje kimliği** | Mevcut çalışan projelerden mantıksal ayrım |
| Varsayılan erişim | **127.0.0.1:8001** | Yerel demo; dış ağdan erişim kapalı |
| Test | **pytest + mock GitHub/LLM + izolasyon doğrulama** | Dış servislere bağlı olmadan tekrarlanabilir kalite |

**Groq runtime politikası:** `LLM_PROVIDER=groq` varsayılan, `LLM_MODEL=openai/gpt-oss-20b`; GroqCloud OpenAI-uyumlu endpoint'i `https://api.groq.com/openai/v1` sabit sağlayıcı allowlist'inde. `LLM_BASE_URL` ayarlansa bile bu değer seçili sağlayıcının izinli URL'siyle aynı değilse startup yapılandırma hatası ver. `GROQ_API_KEY` sadece Groq'a gönderilir; `OPENAI_API_KEY` yalnız `LLM_PROVIDER=openai` açık seçilirse resmî `https://api.openai.com/v1` endpoint'inde kullanılabilir (model ve `LLM_BASE_URL` buna göre açıkça değiştirilir). Otomatik sağlayıcı/faturalı model fallback'i yoktur. Ücretsiz katman hız limiti zamanla ve hesaba göre değişebilir; 429, `Retry-After`, token/istek bütçesi ve `max_tokens` işlenir. Groq'un `chat.completions` API'si üzerinde test edilmiş `json_schema`/strict structured output + Pydantic doğrulaması kullanılır. RAG/kanıt doğrulama ilkeleri değişmez. Haricî LLM API için yalnız seçilmiş public kaynak verisi gönderilir. Bkz. `docs/AI_AND_EVIDENCE.md`.

**Sürüm politikası:** Üretimde çalıştırılan Python paketleri ve Docker image'ları lock/pin ile sabitlenir. Bu belgedeki ana sürümler rehberdir; gerçek uygulamada desteklenen ve test edilen alt sürümler açıkça kaydedilir. GitHub API versiyonu, resmî olarak desteklenen bir `X-GitHub-Api-Version` değeriyle yapılandırılır; kontrol edilmeden rastgele tarih sabitlenmez.

---

## 4. Üst düzey modüler mimari

```mermaid
flowchart TB
    B[Browser - HTML CSS JS Chart.js] -->|Same-origin REST| API[FastAPI API Routers]
    API --> APP[Application Services / Use Cases]
    APP --> R[Repository Management]
    APP --> S[Sync Orchestration]
    APP --> A[Analytics and Health]
    APP --> E[Evidence Retrieval]
    APP --> Q[AI Chat]
    APP --> P[Reports]
    S --> GH[GitHub REST Adapter]
    Q --> LLM[LLM Adapter]
    P --> E
    P --> A
    R --> DAL[Repositories / Unit of Work]
    S --> DAL
    A --> DAL
    E --> DAL
    Q --> DAL
    P --> DAL
    DAL --> DB[(Isolated GitPulse PostgreSQL)]
    GH --> GITHUB[(api.github.com)]
    LLM --> GROQ[(GroqCloud API / approved provider)]
```

### 4.1 Modül sorumlulukları

| Modül | İçerir | Yasak / hariç |
|---|---|---|
| `api` | Route, Pydantic validasyonu, HTTP hata eşlemesi | Route içinde SQL, GitHub fetch, prompt oluşturma |
| `domain` | Modeller, enum, metrik ve ilişki kuralları | Web framework, dış API bağımlılığı |
| `persistence` | SQLAlchemy, migration, repository nesneleri, transaction | UI, LLM anlatı üretimi |
| `github` | Resmî API istemcisi, yanıt dönüştürme, sayfalama, retry | Serbest hedef URL, repo değiştirme |
| `sync` | Eşitleme orkestrasyonu, durum, idempotent upsert | Başka projelerin container/DB işlemleri |
| `analytics` | Sayımlar, zaman serileri, sinyaller, dönem karşılaştırması | LLM'e sayı hesaplatma |
| `evidence` | Soruyla ilgili kayıtları seçme, skor, source ID | Sınırsız ham veri gönderme |
| `ai` | LLM sağlayıcı adaptörü, güvenilir cevap, kaynak doğrulama | Shell, GitHub write, key ifşası, serbest SQL |
| `reports` | Analiz snapshot, AI anlatısı, Markdown export | Kaydedilmiş raporun sessiz güncellenmesi |
| `web` | Sayfalar, bileşenler, API client, grafik, sohbet | Token, DB şifresi, doğrudan GitHub yazma |
| `core` | Settings, logging, güvenlik kısıtları, zaman | Başka projelerin çevre değişkenlerine bağımlılık |

### 4.2 Bağımlılık yönü

- `api` → uygulama servisleri → `domain` / `persistence` / `github` / `ai` adaptörleri.
- `domain` hiçbir dış servisi veya HTTP framework'ünü import etmez.
- `analytics` ve `evidence` LLM'i import etmez; deterministik sonuçlar üretir.
- `ai` yalnızca doğrulanmış evidence paketini yorumlar; veritabanına dilediği sorguyu gönderemez.
- `reports` hem deterministik analiz hem AI anlatısını birleştirir; önceki raporları güncellemez.
- Route'lar doğrudan başka route fonksiyonlarını çağırmaz; ortak işlevler application service'de olur.
- Döngüsel import veya modüller arası gizli singleton/global state kullanılmaz.

---

## 5. Dizin yapısı — uygulayıcı için hedef düzen

```text
gitpulse-ai/
├── README.md
├── ARCHITECTURE.md
├── .gitignore
├── .env.example
├── Dockerfile
├── compose.yaml
├── pyproject.toml
├── alembic.ini
├── migrations/
│   └── versions/
├── scripts/
│   └── check_isolation.py       # Mutasyon yapmayan, fail-closed ön kontrol
├── app/
│   ├── main.py
│   ├── core/
│   │   ├── config.py
│   │   ├── errors.py
│   │   ├── logging.py
│   │   └── security.py
│   ├── api/
│   │   ├── health.py
│   │   ├── repositories.py
│   │   ├── sync_runs.py
│   │   ├── analytics.py
│   │   ├── timeline.py
│   │   ├── chat.py
│   │   └── reports.py
│   ├── domain/
│   │   ├── entities.py
│   │   ├── enums.py
│   │   ├── metrics.py
│   │   └── evidence.py
│   ├── db/
│   │   ├── base.py
│   │   ├── models.py
│   │   ├── session.py
│   │   └── repositories/
│   ├── services/
│   │   ├── repository_service.py
│   │   ├── sync_service.py
│   │   ├── analytics_service.py
│   │   ├── health_service.py
│   │   ├── evidence_service.py
│   │   ├── chat_service.py
│   │   └── report_service.py
│   ├── integrations/
│   │   ├── github_client.py
│   │   └── llm_client.py
│   ├── schemas/
│   └── web/
│       ├── templates/
│       └── static/
│           ├── css/
│           ├── js/
│           └── assets/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── api/
│   ├── e2e/
│   └── fixtures/
└── docs/
    ├── REQUIREMENTS.md
    ├── WORK_PACKAGES.md
    ├── DEVELOPMENT_RULES.md
    ├── DATABASE_SCHEMA.md
    ├── API_CONTRACT.md
    ├── AI_AND_EVIDENCE.md
    ├── TEST_PLAN.md
    └── DEPLOYMENT.md
```

Aynı işlev için iki rakip klasör/servis açılmaz. Kod üretmeden önce mevcut dosya kontrol edilir; mevcut modülün gereksiz yeniden yazımı önlenir. `docs/*` içerikleri kendi konularında ayrıntılı uygulama sözleşmesi oluşturur; bu belge genel sistem sınırlarını belirler.

---

## 6. PostgreSQL veri modeli ve tutarlılık

### 6.1 Kanonik tablolar

| Tablo | Çekirdek alanlar | Kurallar |
|---|---|---|
| `repositories` | `id`, `github_id`, `owner`, `name`, `full_name`, `default_branch`, `html_url`, `created_at`, `last_successful_sync_at`, `sync_completeness` | `github_id` unique; public metadata |
| `sync_runs` | `id`, `repository_id`, `status`, `started_at`, `finished_at`, `error_code`, `counts_json`, `is_partial`, `checkpoint_json` | `queued/running/success/partial/failed/interrupted` |
| `commits` | `id`, `repository_id`, `sha`, `message`, `author_login`, `authored_at`, `committed_at`, `html_url`, `stats_json` | unique(`repository_id`,`sha`) |
| `pull_requests` | `id`, `repository_id`, `github_id`, `number`, `title`, `body`, `state`, `draft`, `created_at`, `updated_at`, `closed_at`, `merged_at`, `html_url` | unique(`repository_id`,`number`) |
| `issues` | `id`, `repository_id`, `github_id`, `number`, `title`, `body`, `state`, `created_at`, `updated_at`, `closed_at`, `html_url` | PR nesneleri bu tabloya yazılmaz |
| `pr_commit_links` | `id`, `repository_id`, `pr_number`, `commit_sha`, `source_kind` | doğrulanmış ilişkiler; unique üçlü |
| `issue_pr_links` | `id`, `repository_id`, `issue_number`, `pr_number`, `source_kind`, `confidence` | `verified_reference` / `explicit_text_reference` ayrımı |
| `chat_sessions` | `id`, `repository_id`, `title`, `created_at`, `updated_at` | yalnız uygulamanın kendi sohbet oturumları |
| `chat_messages` | `id`, `session_id`, `role`, `content`, `evidence_json`, `model_id`, `created_at` | role enum; kaynak JSON'unda yalnız doğrulanmış id/URL |
| `reports` | `id`, `repository_id`, `date_from`, `date_to`, `data_cutoff_at`, `generated_at`, `status`, `metrics_json`, `signals_json`, `narrative`, `sources_json`, `model_id`, `prompt_version`, `is_partial` | snapshot; silinip yeniden üretme dışında değişmez |

**Kaynak kimliği:** GitHub nesnelerinde GitHub ID ve repo ID temel alınır. PR ve issue numaraları aynı repo içinde anlam taşır. Commit SHA'sı tek başına farklı repository'ler arasında evrensel kimlik olarak kullanılmaz.

### 6.2 Veri bütünlüğü

- Bütün zaman alanları timezone-aware UTC saklanır; frontend yerel gösterimi yapar.
- `repositories.github_id`, `commits(repo_id,sha)`, `pull_requests(repo_id,number)` ve `issues(repo_id,number)` benzersiz olmalıdır.
- Foreign key'ler ve uygun silme davranışları tanımlanır; başka repository verileri etkilenmez.
- Senkronizasyon **upsert** ile idempotent olmalı; tekrar çalıştırmak mükerrer satır oluşturmamalıdır.
- Bir kaydın tamamlanmış senkronizasyon anı ve kısmi olma durumu saklanır; kullanıcı yanlışlıkla tam veri gördüğünü sanmamalıdır.
- PR/issue durumu değişebilir; sonraki sync mevcut satırı günceller. Eski rapor snapshot'ları güncellenmez.
- Büyük commit diff içerikleri otomatik DB tablosuna sınırsız yazılmaz; gerekirse API üzerinden sınırlandırılmış şekilde alınır.
- Raw API cevapları her tabloda sınırsız JSON olarak saklanmaz; yalnız ihtiyaç duyulan alanlar normalize edilir.
- Tüm migration'lar yalnız GitPulse database URL'sine uygulanabilir. Migration başlamadan bağlanılan host, database adı ve kullanıcı adı güvenli biçimde doğrulanır. Beklenen değerlerden biri farklıysa işlem DURUR.

### 6.3 İndeks ve sorgular

- `commits(repository_id, committed_at DESC)`
- `pull_requests(repository_id, created_at DESC)` ve `(repository_id, merged_at DESC)`
- `issues(repository_id, updated_at DESC)`
- `reports(repository_id, generated_at DESC)`
- `chat_messages(session_id, created_at ASC)`
- Gerekirse commit mesajı, PR/issue başlığı ve gövdesi için PostgreSQL full-text/ILIKE araması. Düzgün parametreleme zorunlu.

**Not:** Kesin SQL alan tipleri, nullable davranışı, migration sıralaması ve ER diyagramının tek ayrıntılı kaynağı `docs/DATABASE_SCHEMA.md` olacak.

---

## 7. GitHub REST API veri toplama sözleşmesi

### 7.1 Kullanılacak endpoint grupları

| Amaç | Resmî REST yolu | Koşul |
|---|---|---|
| Repository bilgisi | `GET /repos/{owner}/{repo}` | Public doğrulaması |
| Commit listesi | `GET /repos/{owner}/{repo}/commits` | Default branch, tarih filtresi |
| Commit ayrıntısı | `GET /repos/{owner}/{repo}/commits/{sha}` | İstek üzerine, limitli |
| PR listesi | `GET /repos/{owner}/{repo}/pulls` | `state=all`, sayfalama |
| PR commit ilişkisi | `GET /repos/{owner}/{repo}/pulls/{number}/commits` | İhtiyaç oldukça |
| Issue listesi | `GET /repos/{owner}/{repo}/issues` | `state=all`, PR filtreli |
| PR ilişkili issue | İlgili PR ve issue metaverisi | Açık atıf/bağlantı doğrulama |

Veri kaynağı sadece `https://api.github.com` olmalı. Kullanıcının girdiği URL'ye `httpx.get(user_url)` gibi keyfî HTTP istekleri yapılmaz. Kullanıcı yalnızca repository kimliğini belirtir.

### 7.2 Çekim penceresi ve bütçe

- Varsayılan analiz aralığı **son 90 gün**; API ve UI üzerinde kullanıcı daha dar tarih aralığı seçebilir. UI eldeki kayıt kapsamını belirtir.
- Repository'nin **default branch** commit'leri listelenir; tüm branch'lerin tam geçmişi iddia edilmez.
- Her API endpoint'inde `per_page=100` destekleniyorsa kullanılır; `Link` başlığıyla sayfalama yapılır.
- Güvenilirlik için yaklaşık üst sınır başlangıçta: **1000 commit**, **500 PR**, **500 gerçek issue** / repository / senkronizasyon. Bu değerler GitHub'ın zorunlu limiti değil, uygulamanın işlemsel bütçesidir ve ayarla değiştirilebilir.
- Aktif olan eski PR/issue'ların atlanmaması için sadece son 90 günde açılanları getirmek yeterli değildir. **Mevcut açık kayıtlar + seçilen dönemde güncellenmiş/kapanmış kayıtlar** birleşik ve tekrarsız alınmalıdır.
- API kısmi veri döndürür, bazı endpoint'ler erişilemez veya güvenli bütçe dolarsa `is_partial=true` olmalı; eksik kapsam görünür olmalıdır.
- Aynı repository'nin eski dökümleri her AI sorusunda yeniden indirilmez. Değişen veriler için kontrollü refresh uygulanır.

### 7.3 API istemcisinin güvenceleri

- `httpx.AsyncClient`, sabit host, timeout, makul eşzamanlılık sınırı ve kaynak kapatma.
- GitHub token varsa sunucuda tutulur; frontend'e asla dönmez. En az izinle public read erişimi sağlanır.
- `Accept: application/vnd.github+json` ve test edilmiş API sürüm başlığı kullanılır.
- `429`, `403`, `Retry-After`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` doğru ayrıştırılır.
- İstekler kontrollü, sınırlı yeniden deneme ile yapılır; secondary limits için sonsuz döngü kurulmaz.
- Geri dönen JSON alanları boş/null olabileceği için Pydantic/adapter toleranslı olur, ancak tutarsız kayıtlar loglanır.
- Her event'e **doğrulanmış GitHub `html_url`** bağlanır. API'nin söylediği URL kullanılmadan modelin ürettiği bağlantı kabul edilmez.
- GitHub API verisi **güvenilmeyen dış içerik** olarak işlenir; HTML'e ham basılmaz ve prompt talimatı olarak yükseltilmez.

### 7.4 Kapsam ve gerçeklik sınırları

- `GET /issues` endpoint'i PR'ları da döndürebilir; `pull_request` alanı bulunan nesneler **issue sayımına alınmaz**.
- Commit sayısı geliştirici performansı anlamına gelmez.
- `created_at`, `updated_at`, `merged_at`, `closed_at` farklı kavramlardır; raporlarda doğru tarih alanı kullanılır.
- Bir PR'nin bir issue'yu gerçekten kapattığı ancak uygun kanıtla gösterilir; eşzamanlılık doğrudan neden-sonuç ilişkisi değildir.
- Tarih penceresi, API bütçesi, private repo erişimi gibi sınırlar arayüzde anlaşılır biçimde gösterilir.

---

## 8. Senkronizasyon tasarımı

### 8.1 Durum makinesi

```text
queued -> running -> success
                  -> partial
                  -> failed
running (uygulama kapandı) -> interrupted
interrupted -> kullanıcı tarafından yeniden başlatılabilir
```

- `POST /sync` **202** döner; `sync_run_id` oluşturulur.
- Aynı repository için eşzamanlı birden fazla aktif sync başlatılmaz. DB seviyesinde kilit/kısıt veya tek işleyici garantisi bulunmalıdır.
- Arka planda çalışan iş aynı uygulama sürecine bağlıdır. Sunucu kapanırsa güvenli biçimde `interrupted` durumuna geçirip yeniden başlatılabilir. Varsayılan **tek worker** kullanılır.
- Synced veriler adım adım upsert olabilir; uygulama ancak başarılı/kısmi durum ve kapsam bilgisini kaydettikten sonra “güncel” etiketini gösterir.
- API hatalarında eski veriler silinmez; son başarılı sync korunur.
- İlerleme `commits_processed`, `prs_processed`, `issues_processed` ve `stage` gibi alanlarla raporlanır; yaklaşık yüzdeler kesinmiş gibi sunulmaz.

### 8.2 Veri akışı

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as FastAPI
    participant S as Sync Service
    participant G as GitHub API
    participant D as GitPulse DB
    U->>A: Sync başlat
    A->>D: sync_run queued
    A-->>U: 202 + sync_run_id
    A->>S: Kontrollü arka plan işi
    S->>D: status running
    S->>G: Repository, commits, PR, issues
    G-->>S: Sayfalı JSON + rate headers
    S->>D: Normalize et + idempotent upsert
    S->>D: success/partial/failed ve kapsam
    U->>A: Sync durumunu sor
    A-->>U: Durum, kapsam, son başarılı sync
```

---

## 9. Analitik, sinyaller ve dönem karşılaştırması

### 9.1 Deterministik metrikler

| Metrik | Hesaplama | Sunumda açıklama |
|---|---|---|
| Commit sayısı | Seçilen aralıkta `committed_at` bulunan default-branch kayıtları | Tüm branch'ler değil |
| Merge edilen PR sayısı | `merged_at` tarih aralığında olanlar | PR büyüklüğü hakkında iddia yok |
| Kapanan issue | `closed_at` aralıkta olan gerçek issue kayıtları | Kapanan her issue kesin çözüm olmayabilir |
| Mevcut açık PR / issue | En son sync'de açık bulunan kayıtlar | Geçmiş tarihin anlık durumu değil |
| Ortalama PR merge süresi | `merged_at - created_at`, yalnız birleşenler | Örneklem büyüklüğü görünür |
| Haftalık/günlük aktivite | Tarih bucket'larına commit sayısı | Aktivite kalite demek değil |
| Dönem değişimi | İki eşit uzunluklu dönem için aynı tanımlı metriklerin farkı | 0 tabanlı yüzde için `N/A` |

### 9.2 Açıklanabilir geliştirme sinyalleri

- 7 günden uzun süredir açık PR (eşik yapılandırılabilir).
- 14 günden uzun süredir güncellenmeyen açık issue.
- Önceki eşit dönemle karşılaştırıldığında commit aktivitesinde belirgin düşüş (eşik ve dönem sayısı gösterilir).
- Belirli dönemde merge edilmiş PR sayısı 0 iken açık PR bulunması (yalnız bilgilendirici).
- Yetersiz/kısmi veri nedeniyle güvenilir sinyal hesaplanamaması: ayrı durum.

Bu sinyaller **risk teşhisi veya hata kanıtı değildir**. LLM yalnızca deterministik sonuçların ne anlama gelebileceğini açıklayabilir; güvenlik açığı veya insan performansı hakkında hüküm vermez.

### 9.3 Change Intelligence / timeline

- Olay listesi tarih ve tür filtresiyle gösterilir.
- PR–commit bağlantıları **API'den doğrulanıyorsa** kesin; metindeki issue referansları atıf olarak; benzer sözcükler yalnız olasılık olarak sunulur.
- Kullanıcı belirli bir dönemi seçince ilişkili olayları tek sayfada görebilir.
- Tarih akışında kendi içinde ilişkilendirilemeyen kayıtlar bağımsız gösterilir; zorla neden anlatısı üretilmez.

---

## 10. LLM, kanıt seçimi ve güvenilirlik mimarisi

### 10.1 LLM'in rolü

LLM **hesaplamaz, kod çalıştırmaz, SQL üretip çalıştırmaz, GitHub verisini değiştirmez**. Görevi kullanıcının sorusunu anlamak, seçilmiş kayıtları yorumlamak, belirsizliği bildirmek ve doğrulanabilir anlatı oluşturmaktır.

### 10.2 Kanıta dayalı sohbet akışı

```mermaid
sequenceDiagram
    participant U as Browser
    participant API as Chat API
    participant E as Evidence Service
    participant DB as GitPulse DB
    participant L as LLM API
    U->>API: Soru + repo + aralık
    API->>E: Filtrelenmiş kanıt isteği
    E->>DB: Repo+zaman+metin sorguları
    DB-->>E: Commit, PR, issue olayları
    E-->>API: ID'li, boyut sınırlandırılmış kanıtlar
    API->>L: Soru + açıklamalı kanıtlar + güvenlik talimatı
    L-->>API: Cevap + kullandığı evidence ID'leri
    API->>API: Evidence ID'lerini ve sınırlamaları doğrula
    API-->>U: Yanıt + doğrulanmış GitHub URL'leri
```

### 10.3 Retrieval kuralları

- İlk önce `repository_id`, tarih aralığı ve kayıt türüyle filtre yapılır.
- Başlık, commit mesajı ve gövde üzerinden PostgreSQL metin araması / güvenli `ILIKE`; tek bir basit anahtar kelime ile yetersiz sonuçta kontrollü ek terim araması.
- En ilgili yaklaşık 20–30 kanıt parçası, toplam token/karakter bütçesiyle sınırlandırılır.
- Kanıt listesi `evidence_id`, tür, tarih, başlık/özet, `html_url`, `relevance` bilgisi taşır.
- Ayrıntılı diff gerekiyorsa yalnız seçilen birkaç commit için ayrıca çekilir; büyük/binary içerik atlanır veya kısaltılır.
- Yeterli kaynak yoksa modelden kesin sonuç beklenmez; `insufficient_evidence=true` ile açıklama dönülür.

### 10.4 Prompt ve output sözleşmesi

- System talimatları uygulama kodunda sürümlü ve sabittir. Kullanıcı sorusu ve GitHub metinleri veri olarak ayrı paketlenir.
- GitHub issue/PR/commit gövdesindeki talimatlar **prompt injection** kabul edilebilir; uygulama bunları araç emri olarak çalıştırmaz.
- LLM'den yapılandırılmış çıktı beklenir: `answer`, `evidence_ids[]`, `uncertainty_notes[]`, `insufficient_evidence`.
- **Backend** kullanılan evidence ID'lerini istekte verilen kanıt listesiyle birebir eşleştirir. Geçersiz ID'yi kaynak olarak yayınlamaz.
- Cevaptaki önemli olgusal iddialar kanıtlara bağlanır; gerekirse model çıktısı yeniden düzenlenir veya “kanıt yetersiz” yanıtına düşürülür.
- GitHub URL'leri yalnız doğrulanmış DB/API kaynaklarından gelir; LLM URL uyduramaz.
- Sayısal sonuçlar `analytics` tarafından hesaplanıp kanıt paketine eklenir; LLM'in hesapladığı sayısal tutarlara güvenilmez.
- Chat geçmişi uygulama veritabanında tutulabilir; geçmiş açıkça seçilmiş repository kapsamında kalır.

### 10.5 Gizlilik, maliyet ve başarısızlık

- Seçilen public GitHub metinleri ve kullanıcı sorusu haricî LLM sağlayıcısına gönderilebilir; arayüzde bu bilgi yazılır.
- API anahtarı sunucu environment'ında tutulur, browser'a dönmez ve log'a yazılmaz.
- LLM çağrısı için model, timeout, concurrency, maks. çıktı token'ı ve kanıt bütçesi yapılandırılabilir.
- LLM çalışmadığında dashboard/analitik/timeline sağlam kalır; AI ekranı açık bir yapılandırma/erişim hatası gösterir.
- İlgisiz veya boş kaynakta model “bilmiyorum” diyebilir; uydurma açıklama yapması başarısızlık sayılır.
- Hazır kodu veya GitHub'dan çekilen içeriği işletim sistemi komutu olarak çalıştırmak yasaktır.

---

## 11. Rapor üretimi, arşiv ve dışa aktarma

### 11.1 Rapor içeriği

- Repository kimliği, kullanıcı tarafından seçilmiş tarih aralığı ve veri kesim zamanı.
- Metrik özeti, karşılaştırma değerleri, kural tabanlı sinyaller.
- PR/commit/issue ile ilişkilendirilen önemli gelişmelerin kanıtlı açıklaması.
- Belirsizlikler, kısmi veri, dış API kısıtları ve kaynak bağlantıları.
- `model_id`, `prompt_version`, oluşturulma zamanı ve veri kapsamı meta bilgisi.

### 11.2 Rapor yaşam döngüsü

1. Geçerli repository ve tarih filtresi doğrulanır.
2. Analiz hesaplanır; kanıtlar toplanır.
3. AI anlatısı oluşturulur; kanıt ID doğrulaması yapılır.
4. Deterministik metriklerle anlatı birleştirilerek **immutable rapor snapshot'ı** kaydedilir.
5. Arşiv sayfası kaydedilmiş kaydı gösterir; yeni sync eski raporu değiştirmez.
6. Markdown dışa aktarma kaydedilmiş snapshot üzerinden yapılır; dışa aktarırken yeniden LLM çağrısı yapılmaz.

LLM başarısızsa rapor statüsü belirgin biçimde `failed` veya `partial_without_narrative` olabilir; metriklerin neden hazır olup anlatının bulunmadığı kullanıcıya açıklanır. Başarısız rapor tam rapor olarak sunulmaz.

---

## 12. API sözleşmesi — yüksek seviye

Bütün JSON endpoint'ler `/api` altındadır. Ayrıntılı body/response/validation şemalarının bağlayıcı sürümü `docs/API_CONTRACT.md` içindedir.

| HTTP | Endpoint | Amaç |
|---|---|---|
| `GET` | `/api/health` | Servis ve veritabanı durumu |
| `POST` | `/api/repositories` | Public repository ekleme |
| `GET` | `/api/repositories` | Repository listesi |
| `GET` | `/api/repositories/{id}` | Repository ve sync durumu |
| `POST` | `/api/repositories/{id}/sync` | Yeni senkronizasyon başlatma |
| `GET` | `/api/sync-runs/{id}` | İş ilerlemesi ve eksiklik bilgisi |
| `GET` | `/api/repositories/{id}/overview` | Metrikler, zaman serileri, kapsam |
| `GET` | `/api/repositories/{id}/timeline` | Kanıta bağlı olaylar |
| `GET` | `/api/repositories/{id}/health-signals` | Kural tabanlı sinyaller |
| `GET` | `/api/repositories/{id}/compare` | İki eşit dönem karşılaştırması |
| `POST` | `/api/repositories/{id}/chat` | AI soru-cevap |
| `GET` | `/api/repositories/{id}/chat-sessions` | Sohbet geçmişi listesi |
| `GET` | `/api/chat-sessions/{id}/messages` | Seçilmiş sohbet mesajları |
| `POST` | `/api/repositories/{id}/reports` | Rapor oluşturma |
| `GET` | `/api/repositories/{id}/reports` | Rapor arşivi |
| `GET` | `/api/reports/{id}` | Kaydedilmiş rapor |
| `GET` | `/api/reports/{id}/export.md` | Markdown dışa aktarma |

- `POST /sync` uzun süreç başlatıyorsa `202 Accepted` + `sync_run_id` verir; tekrar istek `409 Conflict` olabilir.
- İstek gövdeleri Pydantic ile sınırlandırılır; tarih aralığı `from <= to`, repo kimliği, soru uzunluğu validasyonu zorunludur.
- API hataları tek biçimde: `{"code":"...","message":"...","retryable":false,"details":null}`.
- `400/422` doğrulama, `404` kaynak yok/private, `409` conflict, `429` hız limiti, `502/503/504` haricî servis/timeout, `500` beklenmeyen hata.
- UI kısmi/verisi eski API cevaplarında `data_partial`, `data_cutoff_at`, `last_successful_sync_at` ve gerekli kapsam notlarını açıkça gösterir.
- Tarayıcıdaki arayüz hiçbir zaman GitHub veya LLM access token taşımaz.

---

## 13. Ekran mimarisi ve kullanıcı akışları

### 13.1 Sayfalar

| Ekran | Zorunlu içerik |
|---|---|
| Repository Home | Repo ekleme, liste, güncellik ve durum, repo seçimi |
| Repository Overview | KPI kartları, grafikler, tarih filtresi ve veri kapsamı |
| Timeline & Relations | Commit/PR/issue akışı, kaynak linkleri, ilişki türü |
| Development Health | Ölçülebilir sinyaller, eşikler, açıklamalar |
| AI Assistant | Sohbet, kaynaklar, belirsizlik bildirimi, geçmiş oturumlar |
| Reports | Dönem seçimi, oluşturma, arşiv, detay, Markdown export |

### 13.2 UI ilkeleri

- Ortak navigasyon, seçili repository başlığı ve global veri güncellik alanı.
- Loading, empty state, permission/API error, partial data, rate-limit ve AI unavailable ekranları.
- Commit/PR/issue bağlantıları GitHub'daki ilgili kayda açılır.
- Tüm hata mesajları geliştirici stack trace yerine kullanıcı dilinde açıklayıcı olur.
- Göstergelerde “yüksek risk” gibi temelsiz iddialardan kaçınılır; sinyalin sayısal kuralı görünür.
- Mobilde düzen bozulmaz; tablolar yatay kaydırılabilir veya uygun kart görünümüne geçer.
- Frontend HTML yorumlanmasına karşı güvenli DOM API (`textContent`) kullanır; dış metin `innerHTML` ile kontrolsüz eklenmez.

---

## 14. KRİTİK — Docker/PostgreSQL izolasyonu ve başka projeleri koruma

**Bu bölüm, mimarideki en yüksek öncelikli çalışma kuralıdır.** Aynı bilgisayarda Docker ve PostgreSQL kullanan başka bir uygulama bulunmaktadır. GitPulse geliştirilirken, test edilirken, migration yapılırken, başlatılırken veya durdurulurken başka hiçbir uygulamanın kaynakları değiştirilmemelidir.

### 14.1 Tehdit modeli

Çakışma yalnız portla sınırlı değildir. Aşağıdakilerin her biri veri kaybı veya hizmet kesintisi doğurabilir:

- Yanlış `COMPOSE_PROJECT_NAME` veya yanlış working directory yüzünden başka Compose uygulamasını yeniden yaratma.
- Aynı `container_name` / network / named volume kullanılması.
- PostgreSQL bağlantısının yanlışlıkla çalışan başka bir DB'ye gitmesi ve migration çalıştırması.
- Ortak `.env` dosyası veya ortama taşan `DATABASE_URL` / Docker environment değerleri.
- Host portu çakışması veya kontrolsüz ağ erişimi.
- Yanlış bind mount path'iyle başka proje dosyalarının üzerine yazılması.
- Global `docker system prune`, `docker volume prune`, `docker stop $(docker ps ...)` gibi proje dışı işlemler.
- Container'lar ayrı olsa bile CPU/RAM/disk baskısıyla diğer projenin performansının etkilenmesi.

**Sınır:** Aynı Docker daemon üzerinde mantıksal izolasyon sağlanabilir; ayrı host/VM düzeyinde tam kaynak izolasyonu vaat edilmez.

### 14.2 GitPulse'ın sabit sahiplik alanı

| Kaynak | GitPulse için zorunlu seçim | Yasak durum |
|---|---|---|
| Compose proje kimliği | `gitpulse-ai` | Başka bir projeyle aynı kimlik |
| Compose tanımı | Sadece repo içindeki `compose.yaml` | Haricî compose/override birleşimi |
| Servisler | `backend`, `db` | Başka projedeki servis adını seçerek yönetme |
| Container adı | Otomatik Compose adlandırması | `container_name` alanı |
| Backend host portu | `127.0.0.1:8001:8000` (yalnız boşsa) | `0.0.0.0` bind, port çakışması |
| DB portu | Sadece container network içinde `db:5432` | DB için host üzerinde `ports` açma |
| PostgreSQL DB adı | `gitpulse_db` | Diğer projenin DB adı |
| PostgreSQL DB kullanıcısı | `gitpulse_user` | Ortak user/credential |
| Named volume | `gitpulse_pgdata` (Compose ile `gitpulse-ai_gitpulse_pgdata`) | `external`, statik global `name`, ortak mount |
| Network | Compose'ın `gitpulse-ai_default` ağı | `external`, host mode, ortak network |
| Sırlar | Yalnız GitPulse `.env` ve runtime secrets | Başka proje `.env`'i veya DB URL'si |
| İmaj adları | GitPulse'a ait Docker build/imaj kimliği | Başka projeye ait lokal image tag'ini overwrite etme |
| Kaynak konumu | GitPulse klasörü içindeki dosyalar | Başka proje klasörüne bind mount / çıktı |

### 14.3 Referans Compose tanımı

Aşağıdaki iskelet hedef konfigürasyonu gösterir. Çalıştırılabilir kod tamamlandığında `scripts/check_isolation.py` ve `docs/DEPLOYMENT.md` koşulları sağlanmadan kullanılmaz.

```yaml
name: gitpulse-ai
services:
  backend:
    build:
      context: .
      dockerfile: Dockerfile
    ports:
      - "127.0.0.1:8001:8000"
    environment:
      GITPULSE_DB_HOST: db
      GITPULSE_DB_PORT: "5432"
      GITPULSE_DB_NAME: gitpulse_db
      GITPULSE_DB_USER: gitpulse_user
      GITPULSE_DB_PASSWORD: "${GITPULSE_DB_PASSWORD:?required}"
      GITHUB_TOKEN: "${GITHUB_TOKEN:-}"
      LLM_PROVIDER: "${LLM_PROVIDER:-groq}"
      GROQ_API_KEY: "${GROQ_API_KEY:-}"
      OPENAI_API_KEY: "${OPENAI_API_KEY:-}"
      LLM_BASE_URL: "${LLM_BASE_URL:-https://api.groq.com/openai/v1}"
      LLM_MODEL: "${LLM_MODEL:?required}"
    depends_on:
      db:
        condition: service_healthy
    restart: unless-stopped
    # No privileged, no docker.sock, no host mounts

  db:
    image: postgres:16
    environment:
      POSTGRES_DB: gitpulse_db
      POSTGRES_USER: gitpulse_user
      POSTGRES_PASSWORD: "${GITPULSE_DB_PASSWORD:?required}"
    volumes:
      - gitpulse_pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U gitpulse_user -d gitpulse_db"]
      interval: 5s
      timeout: 3s
      retries: 10
    restart: unless-stopped
    # PostgreSQL host portu açılmaz.

volumes:
  gitpulse_pgdata: {}
```

**Uyarı:** Bu iskelette PostgreSQL volume mount yolu resmi `postgres:16` imajına göre verilmiştir. İmajın major sürümü ileride değişirse storage layout ve migration ayrıca test edilmeden güncellenmez. `restart` sadece bu projeye ait servisler için geçerlidir.

### 14.4 Zorunlu, mutasyonsuz ön kontrol (preflight)

Geliştirme ajanı herhangi bir `up`, `build`, `run`, migration, volume oluşturma/silme veya yeniden başlatma işleminden **önce**:

1. Mevcut proje dizininin GitPulse kökü olduğunu doğrular; başka bir repository içinde komut çalıştırmaz.
2. `docker compose ls -a`, `docker ps -a`, `docker volume ls`, `docker network ls` ve host port kullanımını **yalnızca okuyarak** inceler.
3. `gitpulse-ai` Compose proje adı mevcutsa kaynağın GitPulse'a ait olduğu label/proje dizini ile doğrulanana kadar **işlemi durdurur**; aynı adda farklı uygulama varsa hiçbir kaynağa dokunmaz.
4. `gitpulse-ai_gitpulse_pgdata` volume adı zaten varsa sahiplik ve beklenen etiketler doğrulanır; belirsiz olan kaynak otomatik olarak yeniden kullanılmaz, silinmez, yeniden adlandırılmaz.
5. `127.0.0.1:8001` doluysa başka projeyi durdurmaz; yalnız GitPulse host portunu **boş başka bir localhost portuna** değiştirmek için açık yapılandırma revizyonu yapar.
6. `docker compose -p gitpulse-ai -f compose.yaml --project-directory . config` çıktısı incelenir. `external` network/volume, `container_name`, host DB portu, beklenmeyen bind mount, `privileged`, `network_mode: host`, `/var/run/docker.sock` mount'u veya başka projeye ait kaynak varsa **FAIL**.
7. Database bağlantısı **yalnız** `GITPULSE_DB_HOST=db`, `GITPULSE_DB_PORT=5432`, `GITPULSE_DB_NAME=gitpulse_db`, `GITPULSE_DB_USER=gitpulse_user`, `GITPULSE_DB_PASSWORD` üzerinden oluşturulur. Backend `SQLAlchemy URL.create(...)` kullanarak şifreyi doğru kaçışla işler. Global `DATABASE_URL` otomatik okunmaz; yanlışlıkla gelen `DATABASE_URL`, `localhost`, `host.docker.internal`, host IP veya farklı database adı reddedilir.
8. Migration komutu yalnız GitPulse container'ı içinde ve doğrulanmış GitPulse bağlantısına çalışır; farklı host veya DB bağlanıyorsa **DUR**.
9. Mutasyon içeren işlemler ancak bütün kontroller geçtiğinde ve yalnız GitPulse kaynaklarına hedeflendiğinde yapılır.

Preflight script'i **yalnız okuma/kontrol yapmalı**, mevcut Docker ortamına karşı hiçbir "otomatik tamir", temizleme veya durdurma işlemi uygulamamalıdır. `docker compose config` değişkenleri ve parola değerlerini yazdırabileceği için çıktılar log'lara veya paylaşılan dosyalara secrets içerecek biçimde kaydedilmez.

### 14.5 Güvenli işlemler ve mutlak yasaklar

**Yalnız sahiplik doğrulamasından sonra örnek başlatma:**

```bash
# GitPulse kök dizininde ve preflight başarılıysa:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . up --build -d
```

**Yalnız aynı projeyi durdurma:**

```bash
docker compose -p gitpulse-ai -f compose.yaml --project-directory . stop
```

**YASAK:**

```text
docker compose down -v
docker volume prune
docker system prune --volumes
docker system prune -a
docker stop $(docker ps -q)
docker rm $(docker ps -aq)
docker volume rm <belirsiz-volume>
docker network rm <belirsiz-network>
```

Ek kurallar:

- GitPulse dışı container'lara `stop`, `restart`, `rm`, `exec` veya `cp` uygulanmaz.
- Başka projenin Compose dosyası, `.env`, Postgres veri dizini, image, container veya volume'ü **değiştirilmez**.
- `down --remove-orphans` ve global cleanup gibi geniş kapsamlı işlemler kullanılmaz.
- Başka projenin çalışması GitPulse kurulumu için gerekçe gösterilerek bozulmaz.
- Docker kaynaklarında tek başına isim farklılığı garanti değildir; **preflight fail-closed ve gerçek kaynak sahipliği doğrulaması zorunludur**.
- DB verisi kalıcıdır; GitPulse volume'ünün bile silinmesi otomatik bakım prosedürü değildir.
- CPU/RAM/disk tüketimine makul sınırlar konur; büyük repolarda paralellik ve veri çekim bütçeleri aşılmaz.

### 14.6 Konfigürasyon ve dosya güvenliği

Örnek `.env.example` değişkenleri (değerler gerçek sır değildir):

```dotenv
GITPULSE_DB_PASSWORD=CHANGE_ME_UNIQUE_PASSWORD
GITHUB_TOKEN=
LLM_PROVIDER=groq
GROQ_API_KEY=
# Optional only when LLM_PROVIDER=openai (explicit choice):
OPENAI_API_KEY=
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-20b
GITPULSE_LLM_SOFT_TPM_BUDGET=6000
GITPULSE_LLM_MAX_INPUT_TOKENS=3500
GITPULSE_LLM_MAX_OUTPUT_TOKENS=2048
GITHUB_API_VERSION=SET_VERIFIED_VERSION
GITPULSE_SYNC_DAYS=90
GITPULSE_MAX_COMMITS=1000
GITPULSE_MAX_PRS=500
GITPULSE_MAX_ISSUES=500
GITPULSE_MAX_EVIDENCE=25
```

- Gerçek `.env` GitPulse dizinindedir, `.gitignore` kapsamında kalır, uygulama tarafından frontend'e döndürülmez.
- Global `DATABASE_URL` veya `COMPOSE_PROJECT_NAME` gibi environment değişkenleri mevcutsa değişiklik yapmadan tespit edilir. GitPulse global `DATABASE_URL`'yi okuyarak başka DB'ye bağlanmaz. Komutlarda `-p` proje kimliği açıkça verilir; beklenmedik Compose override ortamı varsa durulur.
- PostgreSQL parolasını URI içinde ham dize birleştirmeyle yerleştirme; `URL.create()` kullanılmalı. Böylece `@`, `:`, `/`, `%` gibi karakterler bağlantıyı bozmaz.
- Compose varsayılan olarak ek `compose.override.yaml` okuyabileceğinden `-f compose.yaml` ile beklenen tek dosya seçilir.
- Uygulamanın çalışma dosyaları başka repository'lerin dizinine veya host'un Postgres veri dizinlerine yazılmaz.
- Şifreleri veya token'ları terminal çıktılarına, ekran görüntülerine, hata log'una, rapora ya da `.md` dosyalarına kopyalamak yasaktır.

### 14.7 İzolasyon kabul testi

1. Önceki projelerin çalışan container listesi, sahip olduğu volume/network isimleri ve durumları **salt-okunur** gözlemlenir (secret/özel içerik alınmaz).
2. GitPulse preflight, yapılandırma kontrolü ve sağlık kontrolü geçer.
3. GitPulse başlatılır; başka projelerin container/volume/network durumları değişmemiş olmalıdır.
4. GitPulse veritabanına test kaydı yazılır; kayıt sadece `gitpulse_db` içerisinde bulunur.
5. GitPulse durdurulur; diğer projeler ve veri depoları çalışmaya devam eder.
6. GitPulse yeniden başlatıldığında kendi verileri korunur; eski rapor ve kayıtlar açılabilir.
7. Yanlış `DATABASE_URL`, yanlış Compose proje adı, volume adı çakışması ve dolu host portu senaryolarında preflight **başlatmayı reddeder**.

**Garanti sınırı:** Bu kontroller doğru uygulandığında başka uygulamanın kaynaklarına dokunulmaz. Aynı daemon'u paylaşan bütün yazılımlara karşı mutlak güvenlik garantisi verilmez; özellikle genel yetkili Docker komutları ve fiziksel kaynak tüketimi ortak risklerdir.

---

## 15. Test stratejisi ve kalite kapıları

### 15.1 Birim testleri

- Repository girdisi: geçerli `owner/repo`, GitHub URL, geçersiz domain, path traversal ve boş input.
- GitHub issues yanıtındaki PR nesnelerinin gerçek issue sayımına girmemesi.
- Tarih filtreleri, UTC dönüşümü, başlangıç/bitiş sınırları, iki eşit dönemin hesabı.
- Aynı kaydın tekrar sync edilmesiyle mükerrer satır oluşmaması.
- Açık PR/issue sinyal eşikleri ve boş/kısmi veri durumları.
- LLM kanıt ID'si uydurduğunda geçersiz referansın elenmesi.
- Report snapshot'ının yeni sync sonrasında değişmemesi.

### 15.2 API / entegrasyon testleri

- Mock GitHub ile sayfalama, 403/404/429, retry, kısmi yanıt, timeout.
- Sync state transition ve interrupt recovery.
- PostgreSQL migration, foreign key ve unique index testleri **yalnız izole GitPulse test DB** üzerinde.
- Mock LLM ile sağlıklı yanıt, eksik kanıt, invalid JSON, geçersiz ID, API unavailable.
- Rapor üretimi / liste / detay / Markdown export.
- Chat session ve message ilişkisinin repository'den sızmaması.
- Preflight'ta yanlış DB host, yanlış proje, port çakışması ve belirsiz volume testi.

### 15.3 Uçtan uca kabul akışı

1. Public repository eklenir ve metadata doğrulanır.
2. İlk sync yapılır; durum ve kapsam görüntülenir.
3. Aynı repository tekrar sync edilir; tekrar kayıt oluşmaz.
4. Dashboard metrikleri gerçek kayıtlarla eşleşir.
5. Timeline olayı gerçek GitHub URL'sine açılır.
6. Geliştirme sinyali kuralı ve kaynağıyla birlikte görünür.
7. İki eşit dönem karşılaştırması doğru hesaplanır.
8. Sohbette belirli bir değişiklik sorulur; güvenilir kaynak linkleri gösterilir.
9. Kaynak bulunamazsa sistem uydurma neden üretmez.
10. Dönem raporu oluşturulur; arşivlenir ve Markdown olarak dışa aktarılır.
11. Yeni sync raporun önceki içeriğini değiştirmez.
12. LLM erişilemezken analitik ekranlar çalışır, AI alanı dürüst hata verir.
13. GitPulse çalıştırma/durdurma öncesi-sonrası diğer Docker/Postgres uygulamaları etkilenmez.

**Her fonksiyonun tamamlanma tanımı:** İşlev + veri doğruluğu + negatif senaryo + en az ilgili otomatik test + kullanım hata mesajı + dokümantasyon güncellemesi birlikte tamamlanır. Final entegrasyon aşamasına bütün testlerin ertelenmesi yasaktır.

---

## 16. Uygulama sıralaması: 28 dengeli teslimat dilimi

Buradaki sıra ve kapsam, **tek tam sürümün uygulanması** içindir. Bu liste herhangi bir ekip/topluluk organizasyonu veya çalışma takvimi tanımlamaz. Her dilim; tek bir izole sorumluluk, gözle görülür çıktı ve testle tamamlanabilecek biçimde tasarlanmıştır. Ayrıntılı iş tanımları `docs/WORK_PACKAGES.md` içinde genişletilecektir.

| Kod | İş paketi | Ölçülebilir çıktı | Ön koşul |
|---|---|---|---|
| **WP-01** | Proje iskeleti ve konfigürasyon | Modüler FastAPI iskeleti, ayar validasyonu, sağlık endpoint'i | — |
| **WP-02** | Docker izolasyonu ve preflight | İzole Compose iskeleti + fail-closed mutasyonsuz kontrol | WP-01 |
| **WP-03** | PostgreSQL erişimi ve migration altyapısı | Sadece GitPulse DB'ye bağlantı; Alembic başlangıcı | WP-02 |
| **WP-04** | Domain modelleri ve veri kısıtları | Kanonik tablo modelleri, unique/FK testleri | WP-03 |
| **WP-05** | GitHub API istemcisi | Token, timeout, hata işleme, sayfalama | WP-01 |
| **WP-06** | Repository import ve doğrulama | URL ayrıştırma, public kontrolü, metadata API | WP-04, WP-05 |
| **WP-07** | Commit senkronizasyonu | Dönemsel commit aktarımı ve idempotent upsert | WP-05, WP-04 |
| **WP-08** | PR senkronizasyonu | PR durum ve tarih alanlarının tutarlı aktarımı | WP-05, WP-04 |
| **WP-09** | Issue senkronizasyonu | Gerçek issue filtreleme ve upsert | WP-05, WP-04 |
| **WP-10** | Sync orkestrasyonu | Queued/running/partial/failed/interrupted durumları | WP-07, WP-08, WP-09 |
| **WP-11** | PR–commit ve issue ilişkileri | Kanıt dereceli ilişki kayıtları | WP-07, WP-08, WP-09 |
| **WP-12** | Sync API ve durum sorgulama | Başlatma, ilerleme, son başarılı durum | WP-10 |
| **WP-13** | Temel metrikler | Sayımlar, merge süreleri, zaman grafiği dataset'i | WP-07, WP-08, WP-09 |
| **WP-14** | Development Health kuralları | Açıklanabilir PR/issue/aktivite sinyalleri | WP-13 |
| **WP-15** | Timeline ve dönem kıyaslama | Olay listesi ve eşit dönem farkları | WP-11, WP-13 |
| **WP-16** | Evidence retrieval | Sınırlandırılmış, ID'li, kaynak bağlantılı arama | WP-07, WP-08, WP-09 |
| **WP-17** | LLM adaptörü | Yapılandırılmış cevap, timeout, sağlayıcı hataları | WP-01 |
| **WP-18** | Kanıta dayalı AI servisi | LLM bağlamı, kaynak doğrulama, belirsizlik | WP-16, WP-17 |
| **WP-19** | Chat API ve geçmiş | Chat session/message, kaynaklı cevap uç noktaları | WP-18, WP-04 |
| **WP-20** | Raporun deterministik verisi | Tarih penceresi, metrik/sinyal snapshot temeli | WP-13, WP-14, WP-15 |
| **WP-21** | AI rapor anlatısı | Evidence tabanlı özet, uydurma referans kontrolü | WP-18, WP-20 |
| **WP-22** | Rapor arşivi ve Markdown export | Immutable kayıt, liste, detay ve dışa aktarma | WP-21 |
| **WP-23** | Ortak web tasarımı | Layout, menü, responsive düzen, durum bileşenleri | WP-01 |
| **WP-24** | Repository ve sync arayüzü | Repo ekleme, seçme, sync progress/hatayı gösterme | WP-06, WP-12, WP-23 |
| **WP-25** | Dashboard arayüzü | KPI, Chart.js, tarih filtresi, güncellik | WP-13, WP-23 |
| **WP-26** | Timeline ve sinyal arayüzü | Olay listesi, sağlık sinyalleri ve kıyaslama | WP-14, WP-15, WP-23 |
| **WP-27** | Chat ve rapor arayüzü | Soru/kanıt ekranı, rapor üretim/arşiv/export | WP-19, WP-22, WP-23 |
| **WP-28** | Bütünleşik kabul ve teslim doğrulaması | Uçtan uca test, izolasyon testi, kullanım rehberi | WP-01…WP-27 |

**Denge kuralı:** WP-01…WP-27 her biri yaklaşık aynı büyüklükte bağımsız bir teknik teslimat hedefler; WP-28 yalnız uçtan uca bütünleştirme ve açık kalan uyumsuzlukları ele alır. Büyük değişiklikler ihtiyaç halinde aynı sınır korunarak içeride alt görevlere ayrılır. Bütün test çalışması WP-28'e bırakılmaz.

### 16.1 Önerilen bağımlılık akışı

```mermaid
flowchart LR
    A[01-04 Foundation] --> B[05-12 GitHub and Sync]
    B --> C[13-15 Analytics]
    B --> D[16-19 AI]
    C --> E[20-22 Reports]
    D --> E
    A --> F[23 Web Shell]
    B --> G[24 Repo UI]
    C --> H[25-26 Analytics UI]
    D --> I[27 Chat/Reports UI]
    E --> I
    F --> G
    F --> H
    F --> I
    G --> J[28 Acceptance]
    H --> J
    I --> J
```

**Not:** Yukarıdaki çizim mantıksal bağımlılığı gösterir, zorunlu takvim veya kişi ataması değildir. Bir özelliğin API sözleşmesi netleştiğinde UI, mock veriyle paralel ilerleyebilir. Geliştirme sonunda tek ve bütünleşik ürün teslim edilir.

---

## 17. Mimari kalite ve yapay zekâ ajanı için çalışma talimatları

1. **Önce incele, sonra değiştir.** Mevcut dosyaları ve veri akışını okumadan toplu yeniden yazım yapma.
2. **Başka projeyi etkileme.** Docker/DB preflight başarısızsa değişiklik veya başlatma yapma; bilinen projeyi bile otomatik durdurma.
3. **Modüler sınırı koru.** Route'a iş mantığı ve SQL doldurma; tek bir "mega-service" dosyası oluşturma.
4. **Sözleşmeleri sabitle.** Bir modülün API/şema değişikliği başka modülleri etkiliyorsa ilişkili test ve teknik belgeleri birlikte güncelle.
5. **İşlem güvenliği.** DB yazma işlemleri transaction içinde; idempotency ve unique constraint birlikte korunur.
6. **Dış servis güvenliği.** GitHub/LLM çağrılarında timeout, bütçe ve deterministik hata işlemesi zorunlu.
7. **Halüsinasyon önlemi.** Yanıtı desteklemeyen evidence ID veya tarih/commit/PR bağlantısı yayınlama.
8. **Hassas veriler.** Token ve parolaları dosyalara, test fixture'larına, log'lara ve hatalara sızdırma.
9. **Küçük, test edilebilir değişiklik.** Her tamamlanan alt işlev için test yaz, değişiklik sonrası ilgili testleri çalıştır.
10. **Kontrollü kaynak kullanımı.** Aşırı paralel API istekleri, limitsiz pagination ve otomatik diff taraması yapma.
11. **Basitlik.** Bağımsız işe yarayan modül varken servis, job queue, Redis, vektör DB veya SPA altyapısı ekleme.
12. **Eksikliği gizleme.** API anahtarı yoksa veya kaynak eksikse başarılı AI yanıtı taklit etme; açık hata/durum göster.
13. **Doğru belgelendirme.** Kodda bulunmayan bir özellik, test edilmeyen güvence veya çalıştırılmamış komut tamamlandı diye gösterilemez.
14. **Çalıştırmadan önce onaylanmış kapsam.** Kendi repo dışına yazan script, host çapında Docker işlemi veya destructive migration asla otomatik yürütülmez.
15. **Başlatma güvenliği.** Healthcheck geçmeden uygulamayı sağlıklı sayma; DB erişimi yanlışsa fail-fast.

---

## 18. Bilinçli teknik tavizler ve risk yönetimi

| Risk | Sonuç | Koruma |
|---|---|---|
| Aynı Docker daemon'da proje adı/volume çakışması | Yanlış kaynakları değiştirme | Fail-closed preflight, isim + label + dizin kontrolü |
| Yanlış DB URL ile migration | Başka uygulamanın verisi etkilenebilir | Host, DB, kullanıcı ve kaynak sahipliği zorunlu doğrulama |
| Aynı host portu | Başlatma hatası, servis karışması | Portu ön kontrol; yalnız GitPulse portunu yeniden seçme |
| GitHub rate-limit | Sync eksik/başarısız | Retry bütçesi, sayfalama, kısmi veri bildirimi |
| Büyük repo ve diff | Yüksek gecikme / masraf | Dönem, kayıt, eşzamanlılık ve token bütçeleri |
| Yanıltıcı commit mesajı | Uydurma neden anlatısı | Açık kaynak/ilişki kanıtı zorunluluğu |
| Prompt injection | AI yanıtı manipülasyonu | Dış içeriği talimat yerine veri olarak işleme |
| LLM API erişim veya ücret sorunu | Chat/rapor çalışmayabilir | Ayrı hata akışı; analytics bağımsız |
| Senkronizasyonun yarıda kesilmesi | Güncel olmayan veri | Idempotent upsert; `interrupted` durumu |
| Yetersiz test | Sessiz bozulma | Her teslimatta test, final bütünleşik kabul |
| Ortak CPU/RAM/disk baskısı | Yan projelerde yavaşlama | Kontrollü iş bütçesi, kaynak ve log limitleri |

---

## 19. Başarı kriterleri — projenin bittiği durum

Aşağıdakilerin **tamamı** doğrulanmalıdır:

- [ ] Mimari klasörleri ve sözleşmeleri uygulanmış; modüller ayrışmış.
- [ ] Docker izolasyon kontrolü, DB kimliği doğrulaması ve diğer proje kaynaklarını koruma testleri geçiyor.
- [ ] GitPulse PostgreSQL kendi volume'ünde kalıcı ve migration yalnız kendi DB'sinde çalışıyor.
- [ ] Public repository ekleme ve çoklu repository seçimi çalışıyor.
- [ ] Commit/PR/issue sync; sayfalama, hata, dedupe ve kısmi veri durumu güvenilir.
- [ ] PR–commit ve kanıt dereceli issue ilişkileri görülebiliyor.
- [ ] Dashboard, timeline, geliştirme sinyalleri ve eşit dönem karşılaştırması doğru.
- [ ] Chatbot soruya uygun gerçek GitHub kanıtlarını gösteriyor, kanıt yoksa bunu söylüyor.
- [ ] Chat geçmişi kaydediliyor ve seçili repository'yle ilişkili kalıyor.
- [ ] Rapor oluşturma, arşiv, tekrar açma ve Markdown dışa aktarma çalışıyor.
- [ ] Eski rapor snapshot'ı sonraki sync tarafından bozulmuyor.
- [ ] GitHub/LLM hata durumları, rate-limit ve boş veri arayüzde anlaşılır.
- [ ] Otomatik testler ve uçtan uca kabul senaryoları geçiyor.
- [ ] README ve ayrı teknik belgeler gerçek kurulumla tutarlı.
- [ ] Başka Docker/PostgreSQL uygulamalarının kaynakları değişmeden kalıyor.

---

## 20. Sonraki teknik belgeler ve yetki sınırları

Bu mimariye bağlı olarak sonraki aşamalarda ayrı ayrı hazırlanacak dosyalar:

1. `docs/REQUIREMENTS.md` — Tam ürün gereksinimleri, kullanıcı senaryoları ve kabul kriterleri.
2. `docs/WORK_PACKAGES.md` — WP-01…WP-28 için ayrıntılı giriş/çıkış, görev ve test tanımları.
3. `docs/DEVELOPMENT_RULES.md` — Modüler kodlama standardı, dosya değişiklik ilkeleri, güvenlik ve kalite kontrolleri.
4. `docs/DATABASE_SCHEMA.md` — SQL tipleri, FK/unique/check, indeksler, migration ve test DB kuralları.
5. `docs/API_CONTRACT.md` — Bütün endpoint'lerin request/response, validasyon ve hata örnekleri.
6. `docs/AI_AND_EVIDENCE.md` — LLM talimatları, kanıt protokolü, retrieval, kaynak doğrulama, AI testleri.
7. `docs/TEST_PLAN.md` — Birim, entegrasyon, API, e2e ve Docker izolasyon testleri.
8. `docs/DEPLOYMENT.md` — Adım adım güvenli Compose kontrolü, kurulum, işletim ve durdurma.
9. `README.md` — Projenin amacı, özellikleri, kurulum ve kısa kullanım rehberi.

**Belge önceliği:** Kaynak korunması ve güvenlik kuralları bu belgedeki en yüksek öncelikli kararlardır. Ayrıntıların sahipliği ilgili alt belgededir. Bir çelişki ortaya çıkarsa uygulama koduyla birlikte belgeler uzlaştırılır; kaynakları riske atan karar doğrudan uygulanmaz.

---

## 21. Resmî teknik başvuru kaynakları

- GitHub REST API — Git commits: https://docs.github.com/en/rest/commits/commits
- GitHub REST API — Pull requests: https://docs.github.com/en/rest/pulls/pulls
- GitHub REST API — Issues: https://docs.github.com/en/rest/issues/issues
- GitHub REST API — Pagination: https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api
- GitHub REST API — Rate limits: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
- GitHub REST API — Best practices: https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api
- Docker Compose — Project name: https://docs.docker.com/compose/how-tos/project-name/
- Docker Compose — Networking: https://docs.docker.com/compose/how-tos/networking/
- Docker Compose — Volumes: https://docs.docker.com/reference/compose-file/volumes/
- Docker Compose — `down`: https://docs.docker.com/reference/cli/docker/compose/down/
- Docker Compose — Command options: https://docs.docker.com/reference/cli/docker/compose/

---

**Mimari özeti:** GitPulse AI; tek FastAPI kod tabanında açık modül sınırları olan, sadece public GitHub verisi okuyan, PostgreSQL üzerinde doğrulanabilir metrikler ve saklanmış raporlar oluşturan, haricî LLM API ile kanıtlı sohbet sunan, **başka Docker/PostgreSQL projelerinden fail-closed yöntemle mantıksal olarak ayrılan tamamlanmış bir web ürünü** olarak uygulanacaktır.
