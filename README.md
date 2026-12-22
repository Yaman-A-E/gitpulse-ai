# GitPulse AI

**Yapay Zekâ Destekli GitHub Proje Geliştirme ve Analiz Platformu**  
*Evidence-based GitHub development intelligence and reporting*

GitPulse AI, **herkese açık GitHub repository'lerinin** geliştirme geçmişini analiz etmek için tasarlanmış, Python tabanlı bir web uygulamasıdır. Commit, pull request (PR) ve issue kayıtlarını GitHub REST API aracılığıyla toplar; bu olaylardan ölçülebilir geliştirme sinyalleri, kaynaklı yapay zekâ yanıtları ve kalıcı dönemsel raporlar üretir.

> **Proje durumu:** Bu sürümde [mimarideki](ARCHITECTURE.md) ve [gereksinimlerdeki](docs/REQUIREMENTS.md) bütün işlevler uygulanmış ve test edilmiştir (bkz. [Testler](#testler) ve [izlenebilirlik tablosu](docs/TRACEABILITY.md)). Uygulama Windows 11 + Docker Desktop üzerinde gerçek GitHub verisi ve GroqCloud modeliyle uçtan uca çalıştırılarak doğrulandı; macOS üzerinde çalıştırma ayrıca doğrulanmadı.

## Neden GitPulse AI?

GitHub, commit geçmişi, PR/issue takibi ve çeşitli aktivite grafikleri sunar. GitHub Copilot da bazı kod ve repository sorularını cevaplayabilir. GitPulse AI'ın odağı, bu özellikleri yalnızca tekrar etmek değildir:

- **Değişikliklerin bağlamı:** Belirli bir dönemdeki commit, PR ve issue kayıtlarını kanıtlanabilir bağlantılarla bir arada incelemek.
- **Kanıta dayalı sohbet:** “Bu ay kimlik doğrulamada neler değişti?” gibi soruları, ilgili GitHub kayıtlarına bağlantı vererek cevaplamak.
- **Açıklanabilir sağlık sinyalleri:** Uzun süredir bekleyen PR veya hareketsiz issue gibi durumları, kullanılan kural ve eşikle birlikte göstermek.
- **Kalıcı gelişim raporları:** Belirli dönem için üretilen analiz ve AI anlatısını bir anlık görüntü olarak kaydetmek, sonra aynı sürümü açabilmek ve Markdown olarak dışa aktarmak.

Bu proje yeni bir kod yazma ajanı, otomatik güvenlik denetçisi veya geliştirici performans puanlama sistemi değildir. Bir değişikliğin gerekçesi mevcut kayıtlardan doğrulanamıyorsa sistem bunu açıkça belirtir.

## Temel işlevler

| Alan | Hedef davranış |
|---|---|
| Repository yönetimi | `owner/repo` ya da GitHub URL'siyle birden çok public repository tanımlama ve seçme |
| Veri eşitleme | Varsayılan branch commit'leri, PR'ler ve gerçek issue'ları kontrollü, sayfalı ve salt-okunur çekme |
| Senkronizasyon durumu | Başarı, kısmi veri, hata, güncellik, ilerleme ve son senkronizasyon bilgisi |
| Dashboard | Tarih filtresi, commit/PR/issue metrikleri ve Chart.js zaman grafikleri |
| Change timeline | Commit, PR, issue olayları ve doğrulanmış ilişkiler ile kaynak bağlantıları |
| Development Health | Açıkça tanımlanmış eşiklere bağlı dikkat sinyalleri |
| Dönem karşılaştırması | Aynı repository'nin eşit uzunluktaki iki dönemini karşılaştırma |
| AI Assistant | İlgili kayıtları seçip kaynak ID'lerini doğrulayan doğal dilde soru-cevap |
| Chat geçmişi | Repository bağlamı korunarak geçmiş oturumları ve mesajları saklama |
| Evolution Reports | Kaynaklı dönem raporu üretme, değişmez snapshot, arşiv ve `.md` dışa aktarma |
| Hata durumları | Boş veri, sınır dolması, API kesintisi, eksik LLM yapılandırması ve kısmi sonuçları açık gösterme |

**Veri kapsamı:** Varsayılan senkronizasyon penceresi 90 gündür; GitHub API ve uygulama limitleri geçerlidir. Sistemin görmediği geçmiş, eksiksiz incelenmiş gibi sunulmaz. Güncel açık PR/issue durumu geçmiş bir tarihin kesin anlık fotoğrafı olarak yorumlanmaz.

## Nasıl çalışır?

```mermaid
flowchart TB
    U[Tarayıcı: Dashboard / Timeline / Chat / Reports]
    F[FastAPI: aynı origin üzerinden HTML ve REST API]
    G[GitHub REST API - salt okunur]
    S[Sync ve normalizasyon servisleri]
    DB[(GitPulse PostgreSQL 16)]
    A[Deterministik Analytics / Health]
    E[Kanıt seçimi ve kaynak doğrulama]
    L[GroqCloud / approved LLM API]
    R[Değişmez rapor snapshot'ı]

    U <--> F
    F --> S --> G
    S --> DB
    F --> A --> DB
    F --> E --> DB
    E --> L
    L --> E
    F --> R --> DB
```

1. Kullanıcı public bir GitHub repository'sini seçer veya ekler.
2. Backend GitHub REST API'den kayıtları getirir, doğrular ve PostgreSQL'e idempotent biçimde kaydeder.
3. Python servisleri istatistikleri, zaman çizelgesini ve kural temelli sinyalleri hesaplar.
4. AI sorularında önce ilgili kayıtlar bulunur; LLM yalnızca seçilen kanıtları yorumlar. Kaynak bağlantılarını model değil backend oluşturur.
5. Raporlar belirli veri kesitiyle saklanır; sonraki senkronizasyonlar eski raporların içeriğini sessizce değiştirmez.

## Teknoloji yığını

| Katman | Teknoloji |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic |
| ORM / migration | SQLAlchemy 2, Alembic, psycopg 3 |
| Veritabanı | Ayrı GitPulse PostgreSQL 16 container'ı |
| Arayüz | HTML5, CSS3, vanilla JavaScript, Chart.js |
| GitHub verileri | GitHub REST API, public/salt-okunur |
| AI | Sunucu tarafında varsayılan GroqCloud (`openai/gpt-oss-20b`); OpenAI yalnız açık seçimle opsiyonel |
| Kanıt bulma | PostgreSQL araması ve deterministik filtreleme |
| Test | pytest; API, DB, AI, güvenlik ve E2E testleri |
| Yerel işletim | Docker Compose, localhost |

Mimari, **modüler monolit** olarak tasarlanmıştır: `api`, `domain`, `db`, `services`, `integrations` ve `web` modülleri açık sorumluluklara sahiptir. Bu proje için mikroservis, Redis, Celery, vektör veritabanı, yerel LLM, GitHub'a yazma izni veya Git clone işlemi gerekli değildir.

## Güvenlik ve çalışma sınırları

> **Kritik:** Aynı bilgisayarda başka Docker/PostgreSQL uygulamaları bulunabilir. GitPulse kurulumu bu uygulamaların container'larını, veritabanlarını, volume'lerini, ağlarını, portlarını, dosyalarını veya sırlarını değiştirmemelidir.

- Compose proje adı: **`gitpulse-ai`**; servisler: **`backend`**, **`db`**.
- Veritabanı: **`gitpulse_db`**, kullanıcı: **`gitpulse_user`**; ayrı Compose-scoped volume.
- Web erişimi: yalnız **`127.0.0.1:8001`** (port boşsa); PostgreSQL host'a port açmaz.
- Her Docker veya DB mutasyonu öncesinde mutasyonsuz **`scripts/check_isolation.py`** kontrolü ve ilgili kaynakların sahiplik doğrulaması zorunludur.
- Kaynak çakışması veya sahiplik belirsizliğinde **FAIL-CLOSED**: işlem durur, diğer uygulama üzerinde otomatik düzeltme yapılmaz.
- `.env`, API token'ları ve veritabanı parolaları Git'e, frontend'e, raporlara veya loglara yazılmaz.
- Global `DATABASE_URL` kullanılmaz; DB bağlantısı yalnız GitPulse'a ait `GITPULSE_DB_*` ayarlarından, iç ağdaki `db:5432` hedefine kurulur. Başka projenin PostgreSQL servisine veya host PostgreSQL'ine bağlanmak yasaktır.
- Toplu Docker temizlik/silme komutları ve başka projeye yönelen migration kesinlikle kullanılmaz.

**Önemli:** Docker Compose ayrımı mantıksal izolasyon sağlar; aynı host'un CPU, bellek, disk ve Docker daemon'u paylaşılmaya devam eder. Ayrıntılı güvenli işletim sözleşmesi [DEPLOYMENT.md](docs/DEPLOYMENT.md) içindedir.

## Kurulum ve yerel çalıştırma

**Önkoşullar:** Docker Engine / Docker Desktop ve Compose, GitPulse kaynakları için boş bir localhost portu, GitHub API erişimi; AI özellikleri için geçerli Groq API anahtarı (OpenAI opsiyonu seçildiyse ilgili anahtar). Kullanılacak modelin adı ayrıca yapılandırılır.

1. Repository kökünde çalıştığınızı doğrulayın; başka projenin dizininden işlem başlatmayın.
2. `.env.example` şablonundan **yalnız GitPulse kökünde** `.env` oluşturun. Eşsiz `GITPULSE_DB_PASSWORD` belirleyin; `LLM_PROVIDER=groq`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=openai/gpt-oss-20b` ve `GROQ_API_KEY` değerlerini ayarlayın. OpenAI sağlayıcısı yalnız açıkça seçilirse ilgili anahtarı kullanın. `GITHUB_TOKEN` public API kullanım limitlerini yönetmek için önerilir.
3. İlk olarak yalnız okuma yapan kontrolü çalıştırın:

   ```bash
   python scripts/check_isolation.py
   ```

4. Kontrol **PASS** döndürdüyse **yalnız GitPulse** bileşenlerini aşağıdaki sırayla hazırlayın; **her adımdan önce** kontrolü yeniden çalıştırın ve `PASS` değilse durun:

   ```bash
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . build backend
   python scripts/check_isolation.py
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . up -d db
   python scripts/check_isolation.py
   ```

5. Veritabanı şemasını yalnız GitPulse veritabanında oluşturun (Alembic, bağlanmadan önce hedefi ve veritabanı kimliğini denetler), sonra backend'i başlatın:

   ```bash
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . run --rm --no-deps backend python -m alembic upgrade head
   python scripts/check_isolation.py
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . up -d backend
   ```

   Ayrıntılar ve durdurma/yeniden başlatma: [DEPLOYMENT.md](docs/DEPLOYMENT.md) §5.
6. Uygulamanın `http://127.0.0.1:8001` ve `http://127.0.0.1:8001/api/health` adreslerini kontrol edin. Port, GitPulse yapılandırmasında güvenle değiştirilmişse gerçek seçili localhost portunu kullanın.

Bir kontrol başarısızsa komutları zorlayarak çalıştırmayın. **`docker compose down -v`, `docker volume prune`, `docker system prune` veya başka projenin container'ını durdurma** çözüm değildir.

Docker gerektirmeyen testler ve geliştirme sunucusu için aşağıdaki "Docker gerektirmeyen yerel geliştirme" adımlarına bakın.

### Uygulamanın bölümleri

Aşağıdaki bölümler uygulamanın her katmanını, gerçek davranışıyla birlikte anlatır: yapılandırma ve hata modeli, izole Docker Compose ve salt-okunur ön kontrol, güvenli PostgreSQL bağlantısı ve migration, veritabanı şeması, salt-okunur GitHub istemcisi, repository ve senkronizasyon, ilişkiler, analiz uç noktaları, kanıt seçimi, dil modeli bağlantısı, kaynağa dayalı sohbet, raporlar ve web arayüzü.

**Veritabanı şeması (`app/db/models.py`, `migrations/versions/`):** Migration geçmişi `0001_baseline` (tablo içermez) ve `0002_canonical_schema` (10 tablo) revizyonlarından oluşur: `repositories`, `sync_runs`, `commits`, `pull_requests`, `issues`, `pr_commit_links`, `issue_pr_links`, `chat_sessions`, `chat_messages`, `reports`.

- Tekillikler: GitHub repo ID'si; repo + commit SHA; repo + PR/issue numarası (ve GitHub ID'si). Aynı numara farklı repolarda ayrı kayıttır; ilişki tabloları başka repodaki kayda bağlanamaz (repo dahil bileşik yabancı anahtar).
- PR–commit bağlantısı, commit'in varsayılan dalda bulunmasını gerektirmez (`commits` tablosuna yabancı anahtar bilinçli olarak yoktur).
- Durum alanları sabit değer kümeleriyle sınırlıdır (ör. rapor durumu `ready` / `partial_without_narrative` / `failed`); JSON alanlarının nesne/dizi biçimi ve tarih sıraları veritabanında denetlenir. Bir repo için aynı anda yalnız bir etkin (`queued`/`running`) senkronizasyon olabilir.
- Bütün kısıt ve indekslerin sabit, okunabilir adları vardır. Silmeler kısıtlıdır (`ON DELETE RESTRICT`).
- **Kaydedilmiş raporlar değiştirilemez:** veritabanı `reports` tablosunda `UPDATE`, `DELETE` ve `TRUNCATE` işlemlerini reddeder.
- `0002` geri alınamaz (`alembic downgrade` reddedilir); tabloları kaldırmak GitPulse verisini sileceği için kurtarma yalnız gözden geçirilmiş bir planla elle yapılır.
- Not: Resmî PostgreSQL imajında `gitpulse_user` veritabanı süper kullanıcısıdır; uygulama ve migration bu sabit kimlikle çalışır. Rapor değişmezliği uygulama yolundaki hatalara karşı veritabanı tetikleyicisiyle korunur; süper kullanıcı yetkisinin kendisi bu tetikleyiciyi aşabilir.

**Veritabanı bağlantısı (`app/db/`):**

- Bağlantı yalnız `GITPULSE_DB_*` ayarlarından ve SQLAlchemy `URL.create()` ile kurulur; tek kabul edilen hedef `db:5432/gitpulse_db/gitpulse_user`'dır. Paroladaki `@ : / %` karakterleri hedefi değiştiremez.
- Ortamda `DATABASE_URL` veya PostgreSQL istemcisinin kendiliğinden okuduğu `PGHOST`, `PGHOSTADDR`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSERVICE`, `PGSERVICEFILE`, `PGPASSFILE` değişkenlerinden biri varsa uygulama başlamaz ve değişkenin nasıl kaldırılacağını söyler (değeri hiçbir zaman okunmaz/yazdırılmaz).
- Her yeni bağlantıda, başka hiçbir SQL'den önce salt-okunur kimlik sorgusu çalışır: `current_database()` = `gitpulse_db`, `current_user` = `gitpulse_user`, PostgreSQL 16, sunucu portu 5432. Uyuşmazsa bağlantı hiç kullanılmadan kapatılır.
- Veritabanına erişilemezse veya kimlik yanlışsa uygulama açık kalır; `/api/health` `503 DATABASE_UNAVAILABLE` döner ve `details.reason` değeri `unreachable`, `identity_mismatch` veya (parola tanımlı değilse) `not_configured` olur. Başka bir veritabanına asla geçilmez. Veritabanı düzelince kendiliğinden toparlanır.
- Uygulama açılışta migration **çalıştırmaz**.

**Repository API (`/api/repositories`):**

- `POST /api/repositories` gövdesi tam olarak `{"repository": "..."}` olmalıdır. Kabul edilen yazımlar: `owner/repo`, `https://github.com/owner/repo`, `https://www.github.com/owner/repo`, şemasız `github.com/owner/repo`; sonda `/` veya `.git` olabilir. `http://`, başka host, port, kullanıcı adı/parola, ek path (`/tree/main` gibi), query ve `#` reddedilir (`400 INVALID_REPOSITORY_INPUT`, `details.reason` ile). Gövde yapısı hatalıysa (alan eksik/fazla, metin değil, 300 karakterden uzun) `422 VALIDATION_ERROR` döner. Girilen adrese hiçbir zaman istek atılmaz.
- Repo, GitHub'ın resmî API'sinden doğrulanır (public, kalıcı GitHub ID, varsayılan dal, gerçek `html_url`). Arşivlenmiş, fork veya boş public repolar eklenebilir; private, bulunamayan veya erişime kapalı repo eklenmez (`404 GITHUB_REPOSITORY_UNAVAILABLE`). GitHub hız limiti `429 GITHUB_RATE_LIMITED`, zaman aşımı `504 UPSTREAM_TIMEOUT`, diğer GitHub arızaları `502` döner; bu durumlarda hiçbir şey kaydedilmez.
- Yeni repo `201`; aynı GitHub ID'li repo (başka bir yazımla da) yeniden eklenirse yeni satır oluşmaz, `200` ile mevcut kayıt döner. Ad, sahip, varsayılan dal ve URL GitHub'daki güncel değerlerle yenilenir; yerel `id`, `added_at` ve senkronizasyon bilgileri değişmez.
- `GET /api/repositories?page=&per_page=&q=` en son eklenen önce sayfalı liste döner (`per_page` en çok 100; `q` yalnız yerel `owner/name` içinde düz metin arar, `%` ve `_` joker değildir). `GET /api/repositories/{id}` ayrıntıyla birlikte kapsam bilgisini (`coverage`) ve son senkronizasyonu (`latest_sync_run`) verir. Bilinmeyen kimlik `404 REPOSITORY_NOT_FOUND` döner.
- Hiç senkronize edilmemiş repo `sync_status = never_synced` gösterir; diğer durumlar en son senkronizasyon kaydından gelir.
- **Aynı-origin koruması:** Değişiklik yapan bütün istekler (`POST/PUT/PATCH/DELETE`), başka bir siteden geldiği anlaşılırsa `403 ORIGIN_NOT_ALLOWED` ile reddedilir. Tarayıcının gönderdiği `Origin` yalnız `http://127.0.0.1:<port>`, `http://localhost:<port>` veya `http://[::1]:<port>` olabilir ve isteğin gittiği adresle aynı olmalıdır. `Origin` göndermeyen araçlar (curl, betikler) etkilenmez.
- Veritabanı yapılandırılmamışsa ya da erişilemiyorsa bu uçlar `503 DATABASE_UNAVAILABLE` döner. Veritabanı yapılandırılmamışsa GitHub'a hiç istek atılmaz.

**Commit senkronizasyonu (`app/services/commit_sync.py`):**

- Yalnız varsayılan dalın commit'leri okunur; diğer dallar okunmaz ve "bütün commit'ler" diye sunulmaz.
- Pencere, API'nin varsayılan dönemiyle aynıdır: son `GITPULSE_SYNC_DAYS` (90) UTC takvim günü, yani `(bugün − 89 gün) 00:00Z` ile senkronizasyonun başladığı an arası. En çok `GITPULSE_MAX_COMMITS` (1000) commit alınır.
- Her GitHub sayfası (100 commit) geldiği anda kısa bir veritabanı işlemiyle yazılır; GitHub beklenirken işlem açık tutulmaz. Sonraki bir sayfada GitHub hata verirse yazılmış sayfalar korunur.
- Kayıt `(repository_id, sha)` üzerinde tekildir: tekrar senkronizasyon yeni satır üretmez, mesaj/yazar/tarih/URL ve `synced_at` güncellenir. Aynı SHA farklı repolarda ayrı satırdır. Hiçbir commit silinmez.
- Yazarı GitHub hesabına bağlı olmayan commit'lerde `author_login` boş kalır. Tarihler UTC'ye çevrilir. Satır istatistikleri (`stats_json`) toplu çekilmez ve boş (NULL) kalır; 0 yazılmaz.
- Sonuç `complete`, `partial` veya `failed` olur. `partial`: commit sınırına ulaşıldı ya da en az bir sayfa yazıldıktan sonra GitHub hata verdi. `failed`: hiçbir şey yazılmadan GitHub hata verdi. Hata kodu sonuca eklenir.

**Pull request senkronizasyonu (`app/services/pull_request_sync.py`):**

- İki okuma yapılır: şu an açık olan bütün PR'lar (ne kadar eski olursa olsun) ve pencere içinde güncellenmiş kapalı/merge edilmiş PR'lar. Böylece 90 günden önce açılmış ama hâlâ açık bir PR kaybolmaz.
- `GITPULSE_MAX_PRS` (500) iki okuma için ortaktır; önce açık PR'lar alınır. Sınıra ulaşılırsa sonuç `partial` olur.
- Kayıt `(repository_id, number)` üzerinde tekildir. Başlık, açıklama, durum, draft ve tarihler son GitHub verisiyle güncellenir; yeniden açılan PR'ın `closed_at`/`merged_at` alanları boşalır. Daha eski tarihli bir yanıt yeni kaydın üstüne yazılmaz. Hiçbir PR silinmez.
- Merge edilmiş PR `merged_at` ile belirlenir; `closed` ama `merged_at` boş olan PR merge edilmeden kapatılmıştır.
- Sayfalar commit senkronizasyonundaki gibi geldiği anda yazılır; sonuç `complete` / `partial` / `failed` olarak döner.

**Issue senkronizasyonu (`app/services/issue_sync.py`):**

- GitHub'ın `/issues` listesi PR'ları da döndürür; `pull_request` alanı olan öğeler issue tablosuna yazılmaz, issue sayısına girmez ve issue sınırını kullanmaz. Yalnız kaç tane atlandığı sonuca eklenir.
- PR senkronizasyonundaki gibi iki okuma yapılır: şu an açık olan bütün issue'lar (ne kadar eski olursa olsun) ve pencere içinde güncellenmiş kapalı issue'lar (GitHub'ın `since` filtresiyle). İkisi birlikte bütün durumları kapsar.
- `GITPULSE_MAX_ISSUES` (500) iki okuma için ortaktır; önce açık issue'lar alınır. Sınıra ulaşılırsa sonuç `partial` olur.
- Kayıt `(repository_id, number)` üzerinde tekildir. Başlık, açıklama (boş olabilir), durum ve tarihler son GitHub verisiyle güncellenir; yeniden açılan issue'nun `closed_at` alanı boşalır. Daha eski tarihli bir yanıt yeni kaydın üstüne yazılmaz. Hiçbir issue silinmez ve GitHub'daki issue'lar değiştirilmez.
- Sayfalar geldiği anda yazılır; sonuç `complete` / `partial` / `failed` olarak döner.

**Özet metrikler (`GET /api/repositories/{id}/overview`):**

- Sorgu: `date_from` ve `date_to` (`YYYY-MM-DD`, UTC takvim günü, iki uç dahil) ile `interval=day|week` (varsayılan `week`). İkisi de verilmezse bugün dahil son 90 UTC günü kullanılır. Yalnız biri verilirse `422 DATE_RANGE_INCOMPLETE`, başlangıç bitişten sonraysa ya da tarih 1970-01-01 – 2999-12-31 dışındaysa `422 INVALID_DATE_RANGE`, dönem 366 günü (`GITPULSE_MAX_DATE_RANGE_DAYS`) aşarsa `422 DATE_RANGE_TOO_LARGE`. Sorgular `[date_from 00:00Z, date_to + 1 gün 00:00Z)` aralığını kullanır.
- `commit_count`: varsayılan daldaki commit'ler (`committed_at`). `merged_pr_count`: dönem içinde merge edilen PR'lar (`merged_at`); merge edilmeden kapatılanlar sayılmaz. `closed_issue_count`: dönem içinde kapanan gerçek issue'lar (`closed_at`).
- `open_pr_count_current` / `open_issue_count_current`: son senkronizasyondaki açık kayıtlardır; seçilen dönemin geçmiş durumu değildir.
- `mean_pr_merge_hours`: dönemde merge edilen PR'larda `merged_at − created_at` ortalaması (saat, 2 ondalık) ve örnek sayısı. Merge yoksa `null` ve `0`; ortalama uydurulmaz.
- `activity`: Chart.js için commit serisi; günlük ya da ISO haftası (pazartesi) kovaları, boş kovalar `0`, artan sıralı. Haftalık kova dönemden önce başlayabilir ama yalnız dönemdeki günleri sayar. Örnek yanıtlar: `tests/fixtures/api/overview/`.
- Her yanıt `coverage` (veri kapsamı) taşır. Dönem senkronize edilen pencereden önce başlıyorsa ya da son senkronizasyon kısmiyse `data_partial: true` ve not (`requested_period_outside_sync_window`) döner. Hiç kullanılabilir senkronizasyon yoksa sıfırlar yerine `409 NO_SYNC_DATA` döner.
- Bütün sayılar SQL sayımları ve sabit hesaplardan gelir; dil modeli kullanılmaz.

**Geliştirme sağlığı sinyalleri (`GET /api/repositories/{id}/health-signals`):**

- Sorgu: overview ile aynı `date_from` / `date_to` kuralları ve eşikler: `pr_wait_days` (1–365, varsayılan 7), `issue_idle_days` (1–365, varsayılan 14), `drop_ratio` (0–1, varsayılan 0.30). Geçersiz değer `422`.
- Kurallar; her sinyalde kural adı, eşik, gözlenen değer, kaynak kimliği ve GitHub bağlantısı bulunur:
  - `open_pr_older_than_threshold`: eşikten uzun süredir açık PR (taslaklar belirtilir).
  - `open_issue_idle_over_threshold`: eşikten uzun süredir güncellenmeyen açık issue.
  - `commit_activity_drop`: dönemin commit sayısı, hemen önceki eşit uzunluktaki döneme göre en az `drop_ratio` oranında düşmüşse.
  - `open_prs_without_merge_in_period`: dönemde hiç PR merge edilmemişken açık PR varsa (bilgi amaçlı).
- Süreler `evaluated_at` anına göre ölçülür. Bu an son kullanılabilir senkronizasyonun veri kesim zamanıdır, yani aynı veri her zaman aynı sinyalleri verir. Veri 24 saatten eskiyse `sync_data_stale` notu eklenir.
- `severity` yalnız sıralama etiketidir: eşiğin iki katını aşan süreler ve aktivite düşüşü `warning`, diğerleri `info`. Sinyaller risk, hata ya da kişi performansı hakkında hüküm değildir. Dil modeli kullanılmaz.
- Bir kural güvenilir hesaplanamıyorsa sinyal üretilmez; `coverage.notes` içine `insufficient_data_for_signal` ve `<kural>_not_evaluated` eklenir. Bu durumlar şunlardır: önceki dönem senkronize edilen pencerenin dışında, önceki dönemde hiç commit yok (oran hesaplanamaz) ya da ilgili bölüm eksik senkronize edilmiş. Sinyal olmaması "sorun yok" anlamına gelmez. Örnek yanıtlar: `tests/fixtures/api/health_signals/`.

**Zaman çizelgesi (`GET /api/repositories/{id}/timeline`):**

- Sorgu: overview ile aynı `date_from` / `date_to` kuralları, `type=all|commit|pull_request|issue` (varsayılan `all`), `page` ve `per_page` (varsayılan 20, en çok 100).
- Yalnız GitHub'da kaydedilmiş anlar olay olur: commit (`committed`), PR açılışı ve birleşmesi (`opened`, `merged`; merge edilmeden kapandıysa `closed`), issue açılışı ve kapanışı (`opened`, `closed`). `updated_at` olay sayılmaz.
- Sıra en yeniden eskiye doğrudur ve aynı ana denk gelen olaylarda da sabittir; veri değişmedikçe sayfalar arasında olay tekrarlanmaz veya atlanmaz.
- Her olayda kaynak kimliği (`evidence_id`), GitHub bağlantısı ve kanıt dereceli ilişkiler (`relations`) vardır: `pr_contains_commit` ve `issue_pr_verified_reference` (`verified`), `issue_pr_reference` (`reference_only`; yalnız metinde atıf, çözüldüğü anlamına gelmez). PR'ın commit'i varsayılan dalda bulunmasa da ilişki gösterilir. Olay başına en çok 100 ilişki döner; kesilirse `timeline_relations_truncated` notu eklenir.
- `title` ve `summary` GitHub'dan gelen düz metindir (özet en çok 280 karakter); HTML olarak işlenmemelidir.

**Dönem karşılaştırması (`GET /api/repositories/{id}/compare`):**

- Seçilen dönemi hemen önceki aynı uzunluktaki dönemle karşılaştırır: commit, merge edilen PR ve kapanan issue sayıları; mutlak fark ve yüzde değişim (1 ondalık).
- Önceki değer 0 ise yüzde `null` döner (arayüzde N/A). Açık PR/issue sayıları son senkronizasyonun durumu olduğu için karşılaştırılmaz.
- Önceki dönem senkronize edilen pencereden önce başlıyorsa `data_partial: true` ve `previous_period_outside_sync_window` notu döner. Pencere 90 gün olduğundan varsayılan 90 günlük dönemde bu not her zaman görünür; güvenilir karşılaştırma için 45 gün veya daha kısa dönem seçilmelidir.
- Örnek yanıtlar: `tests/fixtures/api/timeline/` ve `tests/fixtures/api/compare/`.

**Web arayüzü (`app/web/`):**

- `http://127.0.0.1:8001/` tek bir HTML sayfasıdır. Ekranlar `/static/js` altındaki düz JavaScript modülleridir; derleme adımı yoktur. Sayfalar `#/repos/7/timeline` gibi adreslerle açılır. Sayfa yalnız aynı adresteki `/api` ile konuşur; tarayıcıda anahtar ya da token bulunmaz.
- **Güvenlik:**
  - GitHub, model ve kullanıcı metinleri her zaman düz metin olarak eklenir; `innerHTML` kullanılmaz.
  - Bağlantılar yalnız uygulama içi adresler, `/api` indirmeleri ve doğrulanmış `https://github.com/...` kayıtlarıdır.
  - Her yanıtta Content Security Policy vardır: yalnız kendi dosyaları, satır içi betik/stil yok, çerçeveleme yok. Ek başlıklar: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`.
- **Durumlar:** Yükleniyor, boş, hata (kodu Türkçe açıklamaya çevrilir; mümkünse "Tekrar dene"), kısmi ve eski veri, hız limiti (`Retry-After` süresiyle) gibi durumlar ortak bileşenlerle gösterilir ve renk dışında yazıyla da belirtilir.
- **Erişilebilirlik:** Klavyeyle gezinme ve içeriğe geç bağlantısı vardır. Dar ekranda menü yatay kaydırılır; karanlık tema ve azaltılmış hareket desteklenir.
- **Repository ekranı (`#/`):**
  - **Ekleme:** `owner/repo` ya da GitHub adresiyle repository eklenir. Yeni kayıt "eklendi", var olan "zaten kayıtlıydı" olarak bildirilir; geçersiz adres, bulunamayan/private repo ve GitHub hız limiti açıklanır.
  - **Liste:** Arama ve sayfalı listede senkronizasyon durumu, kısmi veri, son başarılı senkronizasyon ve GitHub bağlantısı görünür.
  - **Seçili repository:** Kapsam kutusu (kesim anı, kısmi ve eski veri, eksik bölümler), senkronizasyon düğmesi ve analiz ekranlarına bağlantılar gösterilir.
  - **Senkronizasyon:** Başlatılınca ilerleme yaklaşık 2 saniyede bir sorulur (bir dakikadan sonra 5 saniye); aşama ve işlenen sayılar gösterilir. Zaten çalışan bir senkronizasyon varsa onun ilerlemesi izlenir. Sonuç `success`, `partial`, `failed` ya da `interrupted` olarak ayrı ayrı açıklanır; kısmi sonuç başarılı gibi gösterilmez.
- **Genel bakış (`#/repos/{id}`):**
  - **Filtre:** Dönem filtresi (UTC günleri, iki uç dahil; hızlı seçim 14/30/90 gün; en çok 366 gün) ve günlük/haftalık grafik aralığı. Seçim adreste saklanır (`?date_from=&date_to=&interval=`).
  - **Sayılar:** Dönem sayıları (commit, merge edilen PR, kapanan issue, ortalama merge süresi) ile son senkronizasyondaki güncel açık PR/issue sayıları ayrı bölümlerdedir.
  - **Yeniden hesaplama yok:** Bütün sayılar `GET /overview` yanıtından olduğu gibi alınır. Merge yoksa süre `N/A` gösterilir.
  - **Grafik:** Chart.js ile commit grafiği çizilir. Aynı veriler tablo olarak da açılabilir; grafik çizilemezse ya da seri bozuksa bu açıkça yazılır.
  - Kapsam kutusu ve veri yokken (`409`) senkronizasyona yönlendirme vardır.
- **Zaman çizelgesi (`#/repos/{id}/timeline`):**
  - Dönem ve kayıt türü filtresi, sayfalama; olaylar en yeniden eskiye sıralanır.
  - Her olayda tür ve olay ("PR merge edildi", "PR merge edilmeden kapandı" gibi), zaman, kaynak kimliği, GitHub bağlantısı ve özet bulunur.
  - İlişkiler kesinlik etiketiyle gösterilir: "Doğrulanmış" (GitHub'dan) ya da "Yalnız atıf" (yalnız metinde geçer; çözdüğü ya da kapattığı anlamına gelmez).
- **Sağlık sinyalleri (`#/repos/{id}/health`):**
  - Eşikler değiştirilebilir. Her sinyalde kural açıklaması, eşik, gözlenen değer ve ilgili GitHub kaydı bulunur.
  - Puan ya da "risk" hükmü verilmez. Bazı kurallar değerlendirilemediyse sinyal olmaması "sorun yok" diye sunulmaz.
- **Karşılaştırma (`#/repos/{id}/compare`):**
  - İki dönemin değerleri, fark ve yüzde değişim gösterilir. Önceki değer 0 ise yüzde `N/A` olur (`0 %` değil) ve nedeni yazılır.
  - Önceki dönem tam senkronize değilse "güvenilir değil" uyarısı çıkar.
- **AI asistan (`#/repos/{id}/chat`, `#/repos/{id}/chat/{oturum}`):**
  - Soru (3–2.000 karakter) ve isteğe bağlı kapsam (dönem, kayıt türleri, diff) seçilir. Soru sorulmadan önce, kayıtların ve sorunun haricî dil modeli sağlayıcısına gönderileceği yazılır.
  - Cevap türleri renk dışında yazıyla da ayrılır: "Kaynaklı cevap", "Kanıt yetersiz" ve model hatası. Kaynaklar (başlık, tarih, GitHub bağlantısı) ve belirsizlik notları gösterilir.
  - Hız limitinde `Retry-After` süresi gösterilir; model hata verse de soru görünür kalır.
  - Oturumlar repository bazında listelenir ve yeniden açılır; kaynaklar kayıttaki anlık görüntüden gelir. Başka repository'ye ait oturum açılmaz.
- **Raporlar (`#/repos/{id}/reports`, `#/reports/{id}`):**
  - Dönem seçilerek rapor oluşturulur; arşiv durum ("Hazır" ya da "Anlatısız (kısmi)") ve özetle listelenir.
  - Rapor sayfası kaydedilmiş görüntüyü gösterir: metrikler, karşılaştırma, sinyaller, anlatı (bölümler ve doğrulanmış kaynak bağlantıları) ve kaynaklar. Anlatı yoksa nedeni yazılır. "Markdown indir" bağlantısı vardır.
  - Rapor ekranı modeli yeniden çağırmaz; sonraki senkronizasyonlar raporu değiştirmez.
- **Chart.js:** Kütüphane `app/web/static/vendor/chartjs/` altında, 4.6.3 sürümüyle ve değiştirilmeden tutulur (MIT lisansı, kaynak ve özet: `SOURCE.md`). CSP yalnız aynı adresten betiğe izin verdiği için CDN kullanılmaz.
- **Testler:**
  - JavaScript modülleri: `node --test tests/js/` (Node.js gerekir; `pytest` da Node varsa bunu çalıştırır).
  - Gerçek tarayıcı denemesi isteğe bağlıdır: `python -m pytest -m e2e tests/e2e`. Kurulu Chrome ya da Edge'i başsız çalıştırır; başka bir tarayıcı `GITPULSE_E2E_BROWSER` ile verilebilir.
  - Veritabanlı akış (yazma, tıklama, 390 piksel telefon görünümü; sahte GitHub ile) için `--gitpulse-db` eklenir.

**Rapor API'si (`app/api/reports.py`):**

- `POST /api/repositories/{id}/reports` gövdesi `{"date_from": "YYYY-MM-DD", "date_to": "YYYY-MM-DD"}` olabilir ya da boş bırakılabilir (son 90 gün). Overview ile aynı dönem kuralları geçerlidir; bilinmeyen alan `422` döner.
- Rapor tek istekte üretilir ve **tek bir INSERT** ile saklanır; yanıt `201` ve `Location: /api/reports/{id}`'dir. Kayıttan önce hata olursa hiçbir şey saklanmaz:
  - repo yoksa `404`;
  - kullanılabilir veri yoksa `409 NO_SYNC_DATA`;
  - modelin hız limiti dolduysa `429` (`Retry-After` ile).
- Model yoksa ya da anlatı doğrulanamazsa rapor `partial_without_narrative` olarak saklanır ve hata kodu `metrics.ai_failure_code` alanında görünür.
- Yanıt alanları:
  - `status`, `period`, `generated_at`, `data_cutoff_at`, `is_partial`, `model_id`, `prompt_version`;
  - `metrics`: saklanan `report-metrics-v1` snapshot'ının tamamı;
  - `signals`, `narrative`, `sources`;
  - `notes`: kapsam ve anlatı notları;
  - `immutable: true`.
- `GET /api/repositories/{id}/reports` arşivi en yeniden başlayarak, sayfalı listeler. Her öğede özetin ilk satırları (`summary`) bulunur.
- `GET /api/reports/{id}` kaydedilmiş raporu birebir döndürür. Sonraki senkronizasyonlar ve değişen PR'lar mevcut raporu değiştirmez; veritabanı da `UPDATE`/`DELETE` işlemlerini reddeder. Bilinmeyen kimlik `404 REPORT_NOT_FOUND` döner.
- `GET /api/reports/{id}/export.md` `text/markdown; charset=utf-8` olarak indirilir (`gitpulse-report-<id>.md`).
  - İçerik: kapsam, metrikler, önceki dönemle karşılaştırma, sinyaller, anlatı ve kaynaklar.
  - Yalnız kayıttan üretilir; model, GitHub ya da analiz çağrısı yapılmaz ve dışa aktarma zamanı eklenmez. Aynı rapor her seferinde bayt bayt aynı dosyayı verir.
  - Saklanan metin kaçışlanır ve içindeki bağlantılar kaldırılır. `[pr:12]` atıfları yalnız kayıtlı, doğrulanmış kaynak bağlantılarına çevrilir.
- Arşiv, ayrıntı ve dışa aktarma dil modeli olmadan da çalışır.

**Rapor verisi (`app/services/report_service.py`, iç servis):**

- Raporun sayısal temeli dil modelinden bağımsızdır: dönem overview ile aynı kurallarla doğrulanır; özet metrikler, sağlık sinyalleri ve önceki eşit dönemle karşılaştırma mevcut analiz servislerinden alınır, yeniden hesaplanmaz.
- Bütün parçalar tek bir salt-okunur `REPEATABLE READ` veritabanı işleminde okunur. Rapor hazırlanırken başka bir senkronizasyon biterse rapora karışmaz; bütün değerler aynı veri kesim anına (`data_cutoff_at`) aittir. Kesim anı yoksa rapor temeli oluşmaz (`409 NO_SYNC_DATA`).
- Snapshot (`report-metrics-v1`): repo, dönem, metrikler, aktivite serisi (31 güne kadar günlük, üstünde haftalık), karşılaştırma (kendi `data_partial` bayrağıyla), sinyallerin değerlendirildiği an ve kapsam bilgisi. Rapor `is_partial` değeri dönemin kapsamından gelir; sinyal ve karşılaştırma notları korunur.
- Sinyallerin işaret ettiği GitHub kayıtları kaynak listesine girer; kimlik ve bağlantı repoya göre yeniden doğrulanır, doğrulanamayan kayıt eklenmez. Paydası sıfır olan değerler (`null`) sıfır gibi gösterilmez.

**Rapor anlatısı (`app/services/report_narrative.py`, `app/domain/report_gate.py`; iç servis):**

- Modele hazır hesaplanmış metrikler (`trusted_analytics`), dönemin olayları ve kayıtlı ilişkiler gönderilir. Olaylar yalnız dönem içinde gerçekten olanlardır: merge edilen, merge edilmeden kapanan ya da açılan PR'lar, kapanan ya da açılan issue'lar ve commit'ler (merge ve kapanışlar önce). Yalnız güncellenmiş kayıt olay sayılmaz. Kanıt, rapor sayılarıyla aynı veritabanı işleminde seçilir.
- Model bölümlü bir anlatı döndürür: özet, önemli değişiklikler, gözlenen sinyaller ve belirsizlikler. Önemli değişiklikler kaynağını `[pr:12]` biçiminde metin içinde gösterir. Çıktı sınırı `GITPULSE_LLM_REPORT_MAX_OUTPUT_TOKENS` (varsayılan 1500) ile belirlenir.
- Her cümle denetlenir; şu cümleler yayınlanmaz:
  - gönderilmemiş ya da biçimi bozuk bir kaynak kimliğine atıf yapanlar;
  - dönemde merge edilmemiş bir PR için "merge edildi" diyenler;
  - kayıtlı bir ilişki olmadan iki kaydı "kapattı", "çözdü", "bağlı" gibi sözcüklerle birbirine bağlayanlar;
  - verilen verilerde geçmeyen sayı, tarih, hash ya da numara içerenler.

  Bağlantılar silinir. Kaynağı olmayan önemli değişiklik maddesi çıkarılır. Çıkarılan içerik olursa okuyucuya belirsizlik notu olarak söylenir. Kaynak listesini sunucu oluşturur.
- Rapor durumu:
  - Anlatı doğrulanırsa rapor `ready` olur.
  - Model yapılandırılmamışsa, zaman aşımına uğrarsa, hata verirse ya da çıktısı denetimden geçmezse (özet kalmazsa ya da kanıt varken hiçbir kaynağa atıf yoksa) rapor `partial_without_narrative` olarak işaretlenir. Bu durumda anlatı yoktur, sayılar ve sinyaller korunur, hata kodu snapshot'a yazılır.
  - Hız limiti farklıdır: rapor oluşturulmaz ve `429` döner; kullanıcı biraz sonra tekrar dener.

**Sohbet API'si (`app/api/chat.py`):**

- `POST /api/repositories/{id}/chat` gövdesi: `question` (boşluklar atıldıktan sonra 3–2.000 karakter), isteğe bağlı `session_id`, `date_from` / `date_to`, `types` (`commit`, `pull_request`, `issue`; tekrarlar tekilleştirilir, boş liste `422`), `include_diff`. Bilinmeyen alan `422`.
- Yapay zekâ yapılandırılmamışsa `503 LLM_NOT_CONFIGURED` döner ve hiçbir şey kaydedilmez. Dönem, repo, kullanılabilir senkronizasyon ve oturum kayıttan önce denetlenir: başka repoya ait oturum `409 STALE_SESSION_CONTEXT`, bilinmeyen oturum `404 SESSION_NOT_FOUND`.
- Oturum ve kullanıcı mesajı önce kaydedilir, sonra kaynağa dayalı cevap üretilir ve doğrulanan cevap tek asistan mesajı olarak saklanır (kaynak anlık görüntüsü: `evidence_id`, `type`, `url`). Model hata verirse soru kalır ama asistan mesajı yazılmaz; hata gövdesinde `session_id` ve `user_message_id` bulunur.
- Yanıt: `session_id`, mesaj kimlikleri, `answer`, sunucuda oluşturulan `sources` (başlık, tarih, GitHub bağlantısı), `uncertainty_notes`, `insufficient_evidence`, `model_id`, `coverage`.
- `GET /api/repositories/{id}/chat-sessions` oturumları en son güncellenenden başlayarak mesaj sayılarıyla listeler; `GET /api/chat-sessions/{id}/messages` mesajları eskiden yeniye, kaydedildikleri kaynaklarla döndürür. Sonraki senkronizasyonlar eski cevapların kaynaklarını değiştirmez.
- Dakikalık token bütçesi (`GITPULSE_LLM_SOFT_TPM_BUDGET`) dolarsa `429 RATE_LIMITED` ve `Retry-After` döner; varsayılan ayarlarla art arda sorulan uzun sorular arasında kısa bir bekleme gerekebilir.

**Kaynağa dayalı soru-cevap (`app/services/chat_service.py`):**

- Akış: AI yapılandırması yoksa hemen `503 LLM_NOT_CONFIGURED`. Varsa önce kanıt paketi hazırlanır; ilgili kayıt yoksa model hiç çağrılmaz ve "kayıt bulunamadı" diyen sabit, temkinli bir cevap döner (`insufficient_evidence: true`, kaynak yok).
- Modele giden kanıt `GITPULSE_LLM_MAX_INPUT_TOKENS` sınırına sığdırılır: alıntılar ve diff'ler kısaltılır, gerekirse en düşük sıradaki kayıtlar çıkarılır. Cevabın atıf yapabileceği kayıtlar yalnız modele gerçekten gönderilenlerdir.
- Cevap yayınlanmadan önce denetlenir: izin listesinde olmayan kanıt kimlikleri kaynak yapılmaz; metindeki serbest bağlantılar silinir; verilen kayıtlarda geçmeyen sayı, commit hash'i ya da gönderilmemiş bir PR/issue numarası (`#999` gibi) içeren cümleler yayınlanmaz; geçerli kaynağı olmayan kesin cevap reddedilir (`LLM_BAD_OUTPUT`).
- Kaynak listesi (`sources`) yalnız sunucudaki doğrulanmış kayıtlardan oluşturulur (başlık, tarih, GitHub bağlantısı). Kısmi veri, dönem dışı tarih, kısaltılan kanıt veya alınamayan diff gibi durumlar belirsizlik notu olarak eklenir.
- Model ve sağlayıcı hataları tipli kalır; uydurma bir asistan cevabı üretilmez.

**Dil modeli bağlantısı (`app/integrations/llm_client.py`; HTTP ucu yoktur, sohbet ve raporlar bunu kullanacak):**

- Varsayılan sağlayıcı GroqCloud, model `openai/gpt-oss-20b` (`LLM_PROVIDER=groq`, `GROQ_API_KEY`). OpenAI yalnız `LLM_PROVIDER=openai` açıkça seçilirse kullanılır ve yalnız `OPENAI_API_KEY` gönderilir. Adres, seçilen sağlayıcının sabit adresidir; ortamdaki proxy ayarları ve yönlendirmeler kullanılmaz; başka sağlayıcıya ya da modele kendiliğinden geçilmez.
- Anahtar yoksa AI yapılandırılmamış sayılır (`LLM_NOT_CONFIGURED`); bütün AI dışı ekranlar ve uç noktalar çalışmaya devam eder.
- Model yanıtı sabit bir JSON şemasıyla istenir (`answer`, `evidence_ids`, `uncertainty_notes`, `insufficient_evidence`) ve ayrıca sunucuda doğrulanır. Kesilmiş, reddedilmiş, JSON olmayan ya da şemaya uymayan yanıt hiçbir zaman başarı sayılmaz (`LLM_BAD_OUTPUT`).
- Hatalar tiplidir: `LLM_UNAVAILABLE` (anahtar/model reddedildi, servis kapalı), `LLM_UPSTREAM_ERROR`, `RATE_LIMITED` (`Retry-After` ile), `UPSTREAM_TIMEOUT`.
- Sınırlar: varsayılan olarak aynı anda tek çağrı (`GITPULSE_LLM_CONCURRENCY`); çıktı sınırı sohbette `GITPULSE_LLM_MAX_OUTPUT_TOKENS` (2048), raporda `GITPULSE_LLM_REPORT_MAX_OUTPUT_TOKENS` (1500), ikisi de token bütçesinden ayrılır; `GITPULSE_LLM_MAX_INPUT_TOKENS` üstündeki istek gönderilmez; dakikalık yumuşak token bütçesi (`GITPULSE_LLM_SOFT_TPM_BUDGET`) aşılırsa beklemeden `RATE_LIMITED` döner; en çok `GITPULSE_AI_MAX_RETRY` (1) yeniden deneme ve yalnız geçici hatalarda (429, 5xx, bağlantı hatası ve sağlayıcının tek bir üretimi şemaya uymadığı için reddettiği `json_validate_failed`).
- Sistem talimatları kodda ve sürümlüdür (`chat-v1`, `report-v1`). Kullanıcı sorusu ve GitHub metinleri talimat değil, ayrı bir JSON veri mesajı olarak gönderilir. Anahtarlar, istem ve yanıt metinleri log'a yazılmaz.

**Kanıt seçimi (`app/services/evidence_service.py`, iç servis; HTTP ucu yoktur):**

- Dil modeline bütün veritabanı değil, yalnız soruyla ilgili ve doğrulanmış kayıtlar verilir. Seçim önce repo, kayıt türü ve dönemle sınırlanır (overview ile aynı tarih kuralları; kullanılabilir senkronizasyon yoksa `409 NO_SYNC_DATA`).
- Sorudan sabit kurallarla anahtar sözcükler (en çok 8; etkisiz sözcükler atılır, uzun sözcüklerin ekleri kırpılır) ve açık kimlikler (`#12`, `PR 12`, `issue 7`, en az 7 karakterlik commit hash'i) çıkarılır. Arama yalnız parametreli PostgreSQL `ILIKE` ile yapılır; `%` ve `_` düz karakterdir. Vektör veritabanı yoktur, model SQL üretmez.
- Sıralama `retrieval-v1`: kimlik eşleşmesi > başlıkta geçen sözcükler > metinde geçen sözcükler > tarih yakınlığı; eşitlikte tarih ve kimlik. `relevance` bu sıralamanın 0–1 puanıdır, doğruluk olasılığı değildir.
- Bütçe: en çok `GITPULSE_MAX_EVIDENCE` (25) kayıt ve `GITPULSE_MAX_EVIDENCE_CHARS` (30.000) karakter; kayıt başına en çok 800 karakterlik alıntı, kesilen alıntı `truncated` işaretlenir.
- Her kayıt kanonik kimlik (`commit:<sha>`, `pr:<n>`, `issue:<n>`) ve repoya göre yeniden doğrulanmış GitHub bağlantısı taşır; doğrulanamayan kayıt pakete girmez. Paketin kimlik listesi, sonraki cevabın atıf yapabileceği tek kaynak listesidir.
- Eşleşme yoksa paket boştur (`insufficient_evidence`); soruda hiç anahtar sözcük yoksa dönemin en yeni kayıtları seçilir ve bu not edilir.
- İstenirse en çok `GITPULSE_MAX_DIFF_COMMITS` (3) commit'in değişiklikleri GitHub'dan okunur; binary, çok büyük veya bütçeyi aşan dosyalar atlanır ve işaretlenir.
- Commit, PR ve issue metinleri güvenilmeyen veridir: içlerindeki talimatlar seçimi, repoyu veya bütçeyi değiştirmez; yalnız düz metin olarak taşınır.

**Senkronizasyon API'si (`app/api/sync_runs.py`):**

- `POST /api/repositories/{id}/sync` gövdesiz ya da `{}` ile çağrılır; pencere ve sınırlar yalnız sunucu ayarlarından gelir (başka alan `422`). İş kuyruğa alınır ve hemen `202` döner: `sync_run_id`, `status`, `stage`, `created_at`, `status_url` ve `Location: /api/sync-runs/{id}` başlığı. Senkronizasyon HTTP isteğinden bağımsız olarak arka planda sürer.
- Aynı repo için etkin bir çalıştırma varsa `409 SYNC_ALREADY_ACTIVE` (`details.sync_run_id` ile); repo yoksa `404 REPOSITORY_NOT_FOUND`; veritabanı yoksa `503 DATABASE_UNAVAILABLE`; başka siteden gelen istek `403 ORIGIN_NOT_ALLOWED`.
- `GET /api/sync-runs/{id}`: `status`, `stage`, `started_at` / `finished_at`, `data_cutoff_at`, `is_partial`, işlenen commit/PR/issue sayıları (`counts`), `error_code` ve `coverage_notes` (yalnız sabit not kodları, ör. `pull_requests_failed`). Bilinmeyen kimlik `404 SYNC_RUN_NOT_FOUND`. Yüzde tahmini yoktur.
- Arayüz durumu `success`, `partial`, `failed` veya `interrupted` olana kadar yaklaşık 2 saniyede bir sorar (uzun işte 5 saniye). Örnek yanıtlar: `tests/fixtures/api/sync_runs/`.
- Son başarılı senkronizasyon ve kapsam bilgisi (`last_successful_sync_at`, `coverage`) `GET /api/repositories/{id}` yanıtındadır.

**Senkronizasyon çalıştırmaları (`app/services/sync_service.py`):**

- Her senkronizasyon `sync_runs` tablosunda bir kayıttır: `queued → running → success / partial / failed`. Uygulama kapanırken ya da yeniden başladığında yarım kalan kayıtlar `interrupted` olur; aynı repo için yeni bir senkronizasyon başlatılabilir.
- Bir repo için aynı anda yalnız bir etkin (`queued`/`running`) çalıştırma olabilir; ikinci istek `409 SYNC_ALREADY_ACTIVE` ile reddedilir (veritabanındaki kısmi tekil indeks de bunu garanti eder).
- Sıra: repo bilgisi GitHub'dan doğrulanır (GitHub ID değişmişse çalıştırma `failed` olur), ardından commit'ler, PR'lar ve issue'lar aynı zaman penceresiyle okunur ve son olarak ilişkiler (`relations`) kurulur. Her yazılan sayfadan sonra aşama (`stage`) ve işlenen sayılar kaydedilir; yüzde tahmini yapılmaz.
- Sonuç: bütün bölümler (ilişkiler dahil) eksiksizse `success`; bir kısmı eksik (sınıra ulaşıldı ya da GitHub hata verdi) ama kullanılabilir veri varsa `partial`; hiçbir bölüm tamamlanamadıysa `failed`. Hız limiti, erişilemeyen repo veya kimlik hatasından sonra kalan bölümler denenmez. Hata kodu ve bölüm sonuçları kayda eklenir.
- `success` ve `partial` çalıştırmalar repo kapsamını (`sync_completeness`: pencere, eksik bölümler, sınırlar, notlar) günceller. `last_successful_sync_at` yalnız `success` ile ilerler. Başarısız veya yarım kalan çalıştırma daha önce kaydedilmiş hiçbir veriyi silmez.
- Çalıştırmalar uygulama sürecinin içinde arka planda ve sırayla (aynı anda bir tane) yürür; Redis/Celery gibi ayrı bir kuyruk yoktur. Bu yüzden uygulama tek worker süreciyle çalıştırılmalıdır (uvicorn ve container varsayılanı).

**İlişkiler (`app/services/relation_sync.py`, `app/domain/references.py`):**

Her ilişki kanıt derecesiyle saklanır; tarih yakınlığı veya benzer sözcükler hiçbir zaman ilişki sayılmaz.

| İlişki | Kaynak | Kayıt | Anlamı |
|---|---|---|---|
| PR–commit | GitHub'ın PR commit listesi (`GET /pulls/{n}/commits`) | `pr_commit_links`, `verified_api` | Commit bu PR'ın listesinde. Commit'in varsayılan dalda olması gerekmez; varsayılan dala girdiği iddia edilmez. |
| Issue–PR (GitHub bağlantısı) | Issue zaman çizelgesindeki `connected` / `disconnected` olayları | `issue_pr_links`, `verified_reference` / `verified` | GitHub'da issue ile PR birbirine bağlı (kapatma anahtar sözcüğü veya "Development" bölümünden elle bağlama). |
| Issue–PR (metin) | PR başlık/açıklamasında issue'ya, issue metninde PR'a açık atıf | `issue_pr_links`, `explicit_text_reference` / `reference_only` | Yalnız atıf; issue'nun bu PR ile çözüldüğü veya kapatıldığı anlamına gelmez. |

- Tanınan atıflar: `#12`, `GH-12`, `owner/repo#12` ve `https://github.com/owner/repo/issues/12` (veya `/pull/12`); yalnız aynı repo için. Başka repoya atıflar, kod blokları, satır içi kod ve HTML yorumları (PR şablonlarındaki örnekler) yok sayılır. Atıf yapılan numara bu repoda kayıtlı gerçek bir issue/PR değilse ilişki kurulmaz.
- GitHub yalnız senkronizasyon kapsamındaki (açık veya pencere içinde güncellenmiş) PR ve issue'lar için, en son güncellenenden başlayarak okunur. Çalıştırma başına en çok 200 istek kullanılır; kalan varsa ilişkiler `partial` olur ve not düşülür. Metin atıfları GitHub'a istek atmadan, kayıtlı metinlerden her çalıştırmada yeniden hesaplanır.
- Kaynağından kalkan ilişki silinir: PR'ın tam commit listesinde artık olmayan commit, bağlantısı kaldırılan issue–PR çifti, metinden çıkarılan atıf. Liste eksik geldiyse (kırpılmış ya da okunamayan öğe içeriyorsa) hiçbir ilişki silinmez; eksik zaman çizelgesinden doğrulanmış ilişki çıkarılmaz.
- İlişkiler yalnız aynı repo içindeki kayıtlar arasında kurulabilir (veritabanında repo dahil bileşik yabancı anahtarlar).

**GitHub istemcisi (`app/integrations/github_client.py`, `github_models.py`):**

- Yalnız `https://api.github.com` adresine, yalnız `GET` isteği gider. Kullanıcının yazdığı bir URL'ye hiçbir zaman istek atılmaz; repository yalnız doğrulanmış `owner/name` parçalarıyla (harf, rakam, `-`, `.`, `_`) yola eklenir. Her istek gönderilmeden hemen önce adres bir kez daha denetlenir.
- Başlıklar: `Accept: application/vnd.github+json`, `X-GitHub-Api-Version` (`GITHUB_API_VERSION`; yalnız GitHub'ın resmî desteklediği `2026-03-10` (önerilen) veya `2022-11-28`, başka değerle uygulama başlamaz) ve `User-Agent: GitPulse-AI/<sürüm>`. Proxy ortam değişkenleri ve `.netrc` kullanılmaz; HTTPS sertifikaları işletim sisteminin sertifika deposuyla doğrulanır.
- `GITHUB_TOKEN` isteğe bağlıdır ve yalnız `api.github.com`'a `Authorization` başlığında gönderilir; hata mesajlarına ve loglara girmez. Token yoksa public repository'ler GitHub'ın düşük anonim limitiyle (saatte 60 istek) okunur ve açılışta bir uyarı loglanır. Token GitHub tarafından reddedilirse anonim moda sessizce geçilmez, `GITHUB_AUTH_FAILED` hatası verilir.
- Sayfalama `Link` başlığıyla yapılır (`per_page=100`); sonraki sayfa adresi aynı host, aynı uç nokta ve aynı sorgu dışında bir yere gidemez, sayfa numarası yalnız artabilir, aynı adres iki kez izlenmez. Kayıt sayısı (ör. `GITPULSE_MAX_COMMITS`) ve sayfa bütçesi (en çok 50 sayfa) dolarsa sonuç "eksik" (`truncated`) olarak işaretlenir.
- Hatalar: 5xx, zaman aşımı ve bağlantı hatasında en çok 3 yeniden deneme (1 → 2 → 4 sn, küçük rastgele sapmayla). GitHub ≤ 60 sn beklemeyi isterse (`Retry-After` / ikincil limit) bir kez beklenir; daha uzun bekleme isteniyorsa veya saatlik limit bittiyse beklenmeden `GITHUB_RATE_LIMITED` (sıfırlanma zamanıyla) döner. Bir istekteki toplam bekleme 90 sn'yi geçmez. Bulunamayan, private veya erişime kapalı repo `GITHUB_REPOSITORY_UNAVAILABLE`; bozuk/çok büyük (8 MB üstü) yanıt `GITHUB_UPSTREAM_ERROR` olur.
- GitHub verisi güvenilmeyen dış veri sayılır: her kayıt tipli bir nesneye dönüştürülür, boş gelebilen alanlar (ör. commit yazarı) boş kalır, `html_url` yalnız kaydın kendi `https://github.com/{owner}/{repo}/…` adresiyse kabul edilir. Doğrulanamayan kayıt atlanır, gerekçe koduyla sayılır ve loglanır (içerik loglanmaz). `/issues` yanıtındaki pull request'ler issue sayılmaz. Commit farklarında (patch) dosya başına en çok 20.000 karakter tutulur.
- Varsayılan testler GitHub'a bağlanmaz (sahte HTTP katmanı). Gerçek GitHub'a salt-okunur, tokensız küçük bir duman testi yalnız açıkça istenirse çalışır: `python -m pytest -m live tests/live`.
**Migration (yalnız GitPulse veritabanında):** Ön kontrol `PASS` verdikten sonra, yalnız GitPulse `db` servisi çalışırken ve yalnız geçici bir GitPulse backend container'ında:

```bash
python scripts/check_isolation.py
docker compose -p gitpulse-ai -f compose.yaml --project-directory . up -d db
python scripts/check_isolation.py
docker compose -p gitpulse-ai -f compose.yaml --project-directory . run --rm --no-deps backend python -m alembic upgrade head
python scripts/check_isolation.py
```

Migration öncesinde aynı kimlik kontrolü yapılır; ek olarak veritabanı boş değilse yalnız GitPulse tablolarını ve GitPulse migration geçmişini içermelidir (başka projenin tablosu/şeması veya bilinmeyen Alembic revizyonu varsa hiçbir şey değiştirilmeden durur). `alembic.ini` içinde bağlantı adresi yoktur ve tanımlanırsa reddedilir; SQL dosyası üreten `--sql` (offline) modu desteklenmez. Hata durumunda otomatik `downgrade`, `DROP`, `TRUNCATE` veya volume silme yapılmaz.

Docker gerektirmeyen yerel geliştirme ve test (Python 3.12):

```bash
python3.12 -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1   macOS/Linux: source .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps -e .
python -m pytest
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
```

- `127.0.0.1:8001` başka bir uygulama tarafından kullanılıyorsa o uygulamayı durdurmayın; boş başka bir localhost portu seçin.
- Ortamda global `DATABASE_URL` tanımlıysa uygulama güvenlik nedeniyle başlamaz ve değişkenin nasıl kaldırılacağını açıklar.
- Varsayılan testler ağ, veritabanı veya Docker daemon'u kullanmaz; gerçek `.env` dosyasını okumaz. Docker CLI kuruluysa bir test, `compose.yaml` dosyasının sahte değerlerle `docker compose config` çıktısını (yalnız istemci tarafında, daemon olmadan) doğrular.
- **Veritabanı entegrasyon testleri** isteğe bağlıdır: `python -m pytest --gitpulse-db`. Docker Desktop açık ve `scripts/check_isolation.py` `PASS` olmalıdır. Testler gerçek GitPulse veritabanını kullanmaz; her çalıştırmada aynı sabit PostgreSQL 16 imajından **geçici** bir test container'ı (`gitpulse-testdb-…`, veritabanı `gitpulse_test_db`, yalnız `127.0.0.1`'de rastgele port, veriler RAM'de, her seferinde üretilen rastgele parola) açılır ve testler bitince durdurulup kendiliğinden silinir. Önceki çalıştırmadan kalmış bir test container'ı varsa testler ona dokunmadan durur. Koşullar sağlanmazsa testler `BLOCKED` gerekçesiyle atlanır; `--gitpulse-db` verilmezse `NOT_RUN` olarak atlanır.

### Docker ile çalıştırma (yalnız GitPulse kaynakları)

1. `.env.example` dosyasını repo kökünde `.env` olarak kopyalayın. `GITPULSE_DB_PASSWORD` için benzersiz bir parola, `GITPULSE_INSTANCE_ID` için bir kez üretilen rastgele kimlik (`python -c "import secrets; print(secrets.token_hex(16))"`) ve GitHub'ın desteklediği bir `GITHUB_API_VERSION` girin. `GITPULSE_INSTANCE_ID` sonradan değiştirilmez: bütün GitPulse container, volume, ağ ve imajları bununla etiketlenir ve ön kontrol sahipliği bu etiketle kanıtlar.
2. Her Docker komutundan önce ön kontrolü çalıştırın; sonuç `PASS` değilse Docker komutu çalıştırmayın:

   ```bash
   python scripts/check_isolation.py
   ```

   Çıkış kodları: `0` PASS, `1` FAIL, `2` BLOCKED (ör. Docker Desktop kapalı). Ön kontrol yalnız okur: Docker'ı başlatmaz, hiçbir kaynağı oluşturmaz/durdurmaz/silmez, başka container'ların ortam değişkenlerini okumaz ve `docker compose config` çıktısındaki sırları ekrana yazmaz. Yalnız yerel Docker Desktop bağlantılarına güvenir.
3. `PASS` sonrası yalnız GitPulse servislerini başlatın ve durdurun:

   ```bash
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . up --build -d
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . ps
   docker compose -p gitpulse-ai -f compose.yaml --project-directory . stop
   ```

   `stop` veriyi silmez. `down -v`, `--remove-orphans`, `prune` ve başka projeye yönelik komutlar kullanılmaz.
4. `8001` doluysa `.env` içinde boş başka bir `GITPULSE_HOST_PORT` (1024–65535) seçin ve ön kontrolü yeniden çalıştırın; portu kullanan uygulamayı durdurmayın.
5. İsteğe bağlı: `python scripts/check_isolation.py --foreign-inventory` GitPulse dışı container/volume/ağ/imajların yalnız sayısını ve parmak izini (SHA-256) yazdırır. GitPulse işleminden önce ve sonra çalıştırıp karşılaştırarak başka projelerin kaynaklarının değişmediğini doğrulayabilirsiniz (adlar yazdırılmaz).

Kaynak sınırları: backend 1 CPU / 512 MB, db 1 CPU / 1 GB; log dosyaları 10 MB × 3 ile sınırlıdır. Python ve PostgreSQL imajları sürüm + digest ile sabittir; backend ayrıcalıksız kullanıcıyla çalışır ve `.env` imaja kopyalanmaz.

## API'ye genel bakış

FastAPI aynı origin'de `/api` altında 17 endpoint sunar (hepsi uygulanmıştır):

- Repository ekleme, listeleme ve ayrıntı: `POST/GET /api/repositories`, `GET /api/repositories/{id}`.
- Senkronizasyon: `POST /api/repositories/{id}/sync`, `GET /api/sync-runs/{id}`.
- Analiz: `GET /api/repositories/{id}/overview`, `/timeline`, `/health-signals`, `/compare`.
- AI sohbet: `POST /api/repositories/{id}/chat`, sohbet oturumları ve mesaj geçmişi.
- Raporlar: oluşturma, listeleme, ayrıntı görüntüleme ve `/api/reports/{id}/export.md`.
- Sağlık: `GET /api/health`.

Tam JSON sözleşmeleri, tarih semantiği, `DataCoverage`, hata kodları ve endpoint listesi için [API_CONTRACT.md](docs/API_CONTRACT.md) esas alınmalıdır.

## Proje yapısı

```text
gitpulse-ai/
├── README.md
├── ARCHITECTURE.md
├── Dockerfile
├── compose.yaml
├── .env.example
├── pyproject.toml
├── requirements.lock
├── requirements-dev.lock
├── alembic.ini
├── app/
│   ├── main.py
│   ├── api/
│   ├── core/
│   ├── domain/
│   ├── db/
│   ├── integrations/
│   ├── schemas/
│   ├── services/
│   └── web/
├── migrations/
├── scripts/check_isolation.py
├── tests/
│   ├── unit/ api/ integration/   # pytest; integration için --gitpulse-db
│   ├── e2e/                        # gerçek tarayıcı (-m e2e)
│   ├── js/                         # node --test
│   ├── live/                       # canlı GitHub/LLM (-m live)
│   └── support/
└── docs/
    ├── REQUIREMENTS.md
    ├── WORK_PACKAGES.md
    ├── DEVELOPMENT_RULES.md
    ├── DATABASE_SCHEMA.md
    ├── API_CONTRACT.md
    ├── AI_AND_EVIDENCE.md
    ├── TEST_PLAN.md
    ├── TRACEABILITY.md
    └── DEPLOYMENT.md
```

Web arayüzü `app/web/` altındadır (`templates/index.html`, `static/js`, `static/css`, sürümü sabitlenmiş Chart.js `static/vendor/chartjs`).

## Testler

| Düzey | Komut | Gereken |
|---|---|---|
| Birim, API ve statik kontroller | `python -m pytest` | Yalnız Python (Node varsa JavaScript testleri de çalışır) |
| Veritabanı entegrasyonu | `python -m pytest --gitpulse-db` | Docker Desktop ve `scripts/check_isolation.py` PASS; geçici, ayrı bir test PostgreSQL container'ı kullanılır |
| JavaScript modülleri | `node --test tests/js/` | Node.js |
| Gerçek tarayıcı | `python -m pytest -m e2e --gitpulse-db tests/e2e` | Chrome ya da Edge (+ veritabanı testleri için Docker) |
| Canlı GitHub / dil modeli | `python -m pytest -m live tests/live` | İnternet; LLM için geçerli anahtar |
| Kod kalitesi | `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | — |

- Dış servis testleri varsayılan olarak sahte HTTP katmanıyla çalışır; canlı testler yalnız açıkça seçilince çalışır.
- Tarayıcı testlerinde GitHub ve dil modeli sahtedir. Uygulamanın geri kalanı gerçektir: sayfa, API, veritabanı, CSP.
- Uçtan uca kabul yolculuğu tek testtedir: repository → sync → dashboard/zaman çizelgesi/karşılaştırma/sağlık → sohbet → rapor → arşiv → dışa aktarma → yeniden başlatma → kalıcılık.
- [TRACEABILITY.md](docs/TRACEABILITY.md) her gereksinim kimliğini onu anan test dosyalarına bağlar ve testlerden üretilir.
- `PASS`, `FAIL`, `BLOCKED` ve `NOT_RUN` ayrı statülerdir. Çalıştırılmamış canlı test, Docker'sız ortamda atlanan veritabanı testi ya da Node/tarayıcı yokken atlanan test **başarılı sayılmaz**.

## Geliştirici dokümantasyonu

| Belge | Ne için okunur? |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Mimari kararlar ve ürün sınırları |
| [REQUIREMENTS.md](docs/REQUIREMENTS.md) | Fonksiyonlar ve kabul kriterleri |
| [WORK_PACKAGES.md](docs/WORK_PACKAGES.md) | 28 teknik teslimat ve bağımlılıkları |
| [DEVELOPMENT_RULES.md](docs/DEVELOPMENT_RULES.md) | Kodlama ve güvenlik kuralları |
| [DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | Veri modeli, kısıtlar ve migration |
| [API_CONTRACT.md](docs/API_CONTRACT.md) | 17 REST API endpoint'inin sözleşmesi |
| [AI_AND_EVIDENCE.md](docs/AI_AND_EVIDENCE.md) | LLM, kanıt ve kaynak doğrulaması |
| [TEST_PLAN.md](docs/TEST_PLAN.md) | Test matrisi ve kabul planı |
| [TRACEABILITY.md](docs/TRACEABILITY.md) | Gereksinim → test izlenebilirliği |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | İzolasyon kontrollü işletim talimatı |

## Lisans ve katkı

Bu depoda bir `LICENSE` dosyası bulunmadığı sürece açık kaynak lisansı verildiği varsayılmamalıdır. GitHub repository'sinin public olması tek başına yeniden kullanım lisansı anlamına gelmez. Katkılarda güvenli geliştirme ve ilgili dokümantasyon sözleşmeleri esas alınır.

## Geliştirme durumuna ilişkin not

Bu sürüm 28 iş paketinin tamamını içerir. Doğrulama Windows 11 üzerinde yapıldı:
- Python 3.12, Docker Desktop, PostgreSQL 16.
- Başsız Chrome ile tarayıcı testleri.
- Gerçek GitHub verisi ve GroqCloud `openai/gpt-oss-20b` ile canlı denemeler.

macOS üzerinde uygulama ve tarayıcı denemesi yapılmadı. Bir özellik yalnız kaynak kodu ve testleri ile doğrulandığında tamamlanmış sayılır.
