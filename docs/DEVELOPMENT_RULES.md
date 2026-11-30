# GitPulse AI — Geliştirme Kuralları ve Uygulama Ajanı Sözleşmesi

> **Hedef yol:** `docs/DEVELOPMENT_RULES.md`  
> **Sürüm:** 1.0  
> **Tarih:** 20 Kasım 2026  
> **Dayanak:** `ARCHITECTURE.md` v2.0; `docs/REQUIREMENTS.md` v1.0; `docs/WORK_PACKAGES.md` v1.0  
> **Durum:** Uygulama sırasında bağlayıcı talimatlar. Yazılan kuralların henüz kodda uygulanmış olduğu iddia edilmez.

## 0. Ajanın görevi ve karar önceliği

**Görev:** GitPulse AI'ın tanımlı **tam ürününü** (`WP-01`–`WP-28`) modüler, test edilebilir ve güvenli biçimde geliştirmek. Eksik işlevi başarılı göstermemek; konfigürasyon, GitHub ve LLM aksaklıklarında açık durum sunmak. İş paketleri ürün sürümleri değildir; bütün kapsam tek tamamlanmış ürünün parçasıdır.

**Çakışmalarda öncelik sırası:**

1. **BAŞKA PROJELERİN KORUNMASI:** Mevcut Docker/PostgreSQL uygulamaları, servisler, veri depoları, sırlar ve proje dosyalarına müdahale edilmez. Şüphede **DUR**.
2. **VERİ GÜVENLİĞİ:** Yanlış DB'ye migration, silme, taşıma, foreign container'ı yeniden başlatma, kimlik bilgilerini sızdırma yasak.
3. **DOĞRULUK:** Kaynaklı AI, deterministik metrikler, doğru GitHub olay semantiği.
4. **SÖZLEŞME:** `ARCHITECTURE.md`, ardından kendi konusunun detay kaynağı olan `docs/*` dosyaları; çelişki varsa güvenli çözüm belgelenir, rastgele karar uygulanmaz.
5. **MODÜLERLİK, TEST EDİLEBİLİRLİK, KULLANILABİLİRLİK:** En küçük anlaşılır değişiklikle ilerle.

**Yetki sınırı:** Bu talimatlar, geliştirme sürecini tarif eder. Başka proje, servis, hesabı veya veri kaynağı üzerinde herhangi bir genel yönetim yetkisi vermez.

## 1. İşe başlama protokolü

Her WP öncesinde:

1. Repository kökünü doğrula: yalnız GitPulse AI projesinde olduğundan emin ol (`pwd`, `git rev-parse --show-toplevel`, gerekli dosya incelemesi).
2. Sırasıyla `ARCHITECTURE.md`, `docs/REQUIREMENTS.md`, `docs/WORK_PACKAGES.md` ve mevcut ilgili detay sözleşmelerini oku.
3. Seçilen WP'nin önkoşullarını, kullanacağı arayüzleri, ilgili FR/SAFE/NFR kimliklerini ve test beklentilerini çıkar.
4. Mevcut kaynak kodu ve testleri oku; önceki işlevi silme veya aynı modülün alternatif kopyasını açma.
5. Dokunulacak dosyaların yalnız GitPulse kökünde olduğunu, hiçbir dış bind mount/symlink ile yabancı projeye gitmediğini doğrula. Şüpheli yol, symlink veya mount varsa işlem yapma.
6. Docker / DB / ağ / servis üzerinde **mutasyon** gerekiyorsa önce Bölüm 2'deki güvenli ön kontrol uygulanır. Preflight mevcut değilse henüz böyle bir mutasyona girilmez.
7. Beklenen arayüz, veri modeli ve test senaryolarını belirledikten sonra kodla; gerekirse önce küçük bir contract testi yaz.

**WP çıkış kontrolü:** Gerçek işlev + pozitif/negatif test + veri güvenliği kontrolü + sözleşme uyumu + ilgili dokümanın güncelliği. Yalnız dosya oluşturmak, dummy yanıt vermek veya mock UI çizmek tamamlanma değildir.

## 2. DURDURMA KAPISI — Diğer Docker ve PostgreSQL projelerinin korunması

### 2.1 Kapsam ve gerçek garanti sınırı

Aynı host üzerinde Docker daemon'ı ve kaynaklar diğer projelerle paylaşılır. **Mantıksal kaynak izolasyonu** uygulanır; host CPU/RAM/disk üzerinde tam fiziksel izolasyon iddiası yapılmaz. Başka uygulamanın çalışması GitPulse'ın kurulumu için durdurulamaz, taşınamaz veya değiştirilemez.

**Kritik kural:** Kaynak sahibi, proje dizini, Compose kimliği, volume, network, port veya DB hedefi doğrulanamıyorsa bir adım bile ileri gitme. Otomatik “temizleyip yeniden dene”, alternatif container'a bağlan veya mevcut servisi boşalt davranışı yasaktır.

### 2.2 Sabit ve benzersiz GitPulse kaynakları

| Öğe | Beklenen değer / davranış | Kabul edilmeyen durum |
|---|---|---|
| Compose proje adı | `gitpulse-ai` | Başka projeye ait aynı ad; proje adının ortamdan sessiz değişmesi |
| Compose dosyası | GitPulse kökündeki `compose.yaml` | Ek `compose.override.yaml`, dış `COMPOSE_FILE`, yabancı dosya |
| Compose invocation | `docker compose -p gitpulse-ai -f compose.yaml --project-directory . ...` | Proje belirtilmeden yapılan veya yanlış dizindeki mutasyon |
| Servisler | `backend`, `db` | İlişkisiz servislerin compose'a dahil edilmesi |
| Container isimleri | Compose tarafından türetilen | Sabit `container_name` veya başka uygulamanın adı |
| Web host portu | `127.0.0.1:8001:8000`, yalnız boşsa | `0.0.0.0` veya dolu portu ele geçirme |
| PostgreSQL erişimi | İç ağda yalnız `db:5432` | DB'nin host portuna publish edilmesi |
| DB adı / kullanıcı | `gitpulse_db` / `gitpulse_user` | Başka uygulamayla paylaşılan DB veya hesap |
| Veri volume'ü | Compose-scope `gitpulse_pgdata` | `external`, sabit global volume adı veya yabancı volume |
| Network | Compose default, GitPulse kapsamı | `external`, `host`, yabancı network |
| Secrets | GitPulse `.env`, yalnız backend/runtime | Diğer projenin `.env` veya paylaşılan credentials |
| Mount'lar | Beklenen GitPulse build context ve kendi volume'ü | Başka repo, host PostgreSQL dizini, docker.sock mount |
| Image | GitPulse'a özgü build etiketi/kapsamı | Başka projenin lokal image tag'ini üzerine yazma |

### 2.3 Zorunlu, mutasyonsuz preflight

**Her** Docker `build`, `up`, `run`, `exec` ile DB yazma, migration, recreate, restart veya volumes/networks üzerinde değişiklik öncesinde `scripts/check_isolation.py` çalıştır ve sonucunu kontrol et. Script eksikse önce WP-02 gereğince geliştir; scriptin yokluğunu atlama bahanesi yapma.

Preflight aşağıdaki **salt-okunur** verileri değerlendirmelidir:

- Gerçek çalışma dizini, Git kökü, beklenen `compose.yaml` ve dosya/symlink sınırı.
- `docker compose ls -a`, `docker ps -a`, `docker volume ls`, `docker network ls` ve gerekli `docker inspect` kimlik/sahiplik etiketleri.
- `gitpulse-ai` adı varsa `com.docker.compose.project` ve ilişkilendirilebilen çalışma dizini/Compose dosyası; sahiplik uyuşmuyorsa **FAIL**.
- GitPulse volume adı mevcutsa Compose etiketleri ve beklenen sahibi; doğrulanamayan mevcut volume **FAIL**.
- `127.0.0.1:8001` portu; doluysa yabancı process durdurulmaz. Yalnız GitPulse'ın yapılandırması açıkça revize edilerek başka boş *localhost* portu seçilebilir.
- Tam dosya seçimiyle Compose config'in yapısal kontrolü: `external` resource, `container_name`, `privileged`, `network_mode: host`, `pid: host`, docker socket mount, diğer dizinlere bind mount, DB host portu ve beklenmeyen servis bulunmamalı.
- `COMPOSE_FILE`, `COMPOSE_PROJECT_NAME`, `COMPOSE_PROFILES`, `DOCKER_HOST`, `DOCKER_CONTEXT`, global `DATABASE_URL` gibi miras ortam ayarları tespit edilmeli; beklenmedik hedef/override varsa fail-closed. Ajan host'un Docker context'ini değiştirmez.
- Docker/Compose config çıktısı **secret içeriyor olabilir**: stdout/log/artifact'a ham içerik, çözümlenmiş parola veya token basma; yalnız redakte edilmiş ihlal kodu yaz.

**Preflight'ın kendisi mutasyon yapamaz:** Docker start/stop/rm/prune, volume create/remove, network change, DB bağlantısında write, başka projenin dosyasını düzeltme veya `.env` kopyalama YASAK. Docker'a erişilemiyorsa güvenli statik/test işleri devam edebilir; canlı entegrasyon doğrulaması `BLOCKED` olarak kaydedilir.

### 2.4 Veritabanı için ikinci koruma katmanı

Preflight geçse de **her uygulama başlatmasında ve her migration öncesinde** DB hedefi ayrıca doğrulanır:

- Connection string `SQLAlchemy URL.create(...)` ile **yalnız** `GITPULSE_DB_HOST=db`, `GITPULSE_DB_PORT=5432`, `GITPULSE_DB_NAME=gitpulse_db`, `GITPULSE_DB_USER=gitpulse_user`, `GITPULSE_DB_PASSWORD` kullanılarak oluşturulur.
- `DATABASE_URL` otomatik yüklenmez. `localhost`, `127.0.0.1`, `host.docker.internal`, host IP, farklı DB/user, yabancı Docker servisi veya başka projeye ait secret reddedilir.
- İlk SQL işlemi **salt-okunur kimlik sorguları** olabilir: PostgreSQL'de `current_database()`, `current_user` ve gerekiyorsa bağlantı/adres kimliği doğrulanır. Yanlış ise **hiç DDL/DML çalıştırmadan DUR**.
- Migration yalnız GitPulse `backend` container'ında, doğrulanmış `db` servisinde çalıştırılır. Konfigürasyon uyuşmazsa `alembic upgrade` çalıştırılmaz.
- `create_all`, `drop_all`, `DROP DATABASE`, `TRUNCATE`, `ALTER ROLE` gibi genel/kolaylık işlemleri yabancı hedefte veya otomatik bakım akışında uygulanmaz.
- Gerekli DB oluşturma işlemleri yalnız GitPulse'ın yeni/boş kendi volume'ünde; mevcut bilinmeyen veri depoları otomatik sıfırlanmaz.

### 2.5 Kesin yasaklı işlemler

Aşağıdaki komutlar ve eşdeğer programatik işlemler **kullanılmayacak**:

```text
docker compose down -v
docker volume prune
docker system prune --volumes
docker system prune -a
docker stop $(docker ps -q)
docker rm $(docker ps -aq)
docker volume rm <sahibi doğrulanmamış volume>
docker network rm <sahibi doğrulanmamış network>
```

Ayrıca:

- GitPulse dışı container `stop`, `restart`, `exec`, `rm`, `cp`; yabancı Compose dosyası veya `.env` editleri yok.
- `--remove-orphans`, daemon düzeyinde reset, dış image/cache cleanup veya genel Docker otomatik bakım işlemleri yok.
- Başka uygulamaların portlarını boşaltmak için işlem/servis öldürme yok.
- Yabancı DB'yi test veritabanı diye kullanmak veya migration çalıştırmak yok.
- Mevcut PostgreSQL şemasını `postgres` süper kullanıcısıyla sahipliği belirsiz biçimde değiştirmek yok.
- Bir test başarısız olduğunda `down -v`/prune ile “baştan kurma” yok.
- Host CPU/RAM/disk baskısını görmezden gelerek limitsiz sync/LLM çağrısı başlatmak yok.

**İzinli örnekler** (ön kontrol başarılıysa ve yalnız GitPulse kökünde):

```bash
docker compose -p gitpulse-ai -f compose.yaml --project-directory . up --build -d
docker compose -p gitpulse-ai -f compose.yaml --project-directory . ps
docker compose -p gitpulse-ai -f compose.yaml --project-directory . stop
```

Bu komutlar **kendiliğinden güvenli değildir**; yukarıdaki sahiplik/port/DB kontrolü bir ön şarttır. Başka projenin çalışan container'ı veya volume'ü farklı isim taşıyor diye hiçbir zaman kullanıma açık sayılmaz.

### 2.6 Ajanın çakışma halinde vereceği yanıt

Mutasyonu iptal et, aşağıdaki yapıda bildir:

```text
DURUM: BLOCKED / FAIL-CLOSED
İŞLEM: [yapılmaya çalışılan GitPulse işlemi]
TESPİT: [port / volume / Compose sahibi / DB kimliği vb. — secrets olmadan]
ETKİ: Hiçbir Docker/PostgreSQL kaynağı değiştirilmedi.
GÜVENLİ SONRAKİ ADIM: [yalnız GitPulse'a ait açık yapılandırma değişikliği veya kullanıcı incelemesi]
```

Ön kontrol uygulanmadıysa `ETKİ` satırında mutasyon yapılmadığından gerçekten emin olmadıkça kesin güvence verme.

## 3. Proje mimarisi ve modül sınırları

Uygulama **tek FastAPI process'inde çalışan modüler monolit** olacaktır. Ayrı Node frontend server, mikroservis, Redis, Celery, yerel LLM veya vektör veritabanı eklenmez.

| Kod alanı | Sorumluluğu | Yapmaması gereken |
|---|---|---|
| `app/api` | Pydantic request/response, HTTP durum kodu, dependency injection | SQL, prompt metni, GitHub HTTP çağrısı, hesaplama |
| `app/core` | Settings, hata eşlemesi, logging, güvenlik kontrolleri | Domain veritabanı işlemleri |
| `app/domain` | Framework bağımsız değer nesneleri, enum, iş kuralları | SQLAlchemy/FastAPI/LLM SDK import'u |
| `app/db` | ORM, session, transaction, query repository'leri | HTTP cevapları, LLM talimatları |
| `app/services` | Use case orkestrasyonu, iş mantığı, erişim kapsamı | UI render, DB bağlantı detayını kopyalama |
| `app/integrations` | GitHub REST ve LLM provider adaptörleri | UI, ORM entity'lerini doğrudan üretip commit etme |
| `app/schemas` | Pydantic DTO ve API kontratları | SQL çalıştırma |
| `app/web` | Template, static JS/CSS, Chart.js, durum ekranları | Secrets, DB bağlantısı, LLM'e direkt browser isteği |

**Bağımlılık ilkesi:** `api → services → domain/interfaces + db/integrations`. `domain` içe doğru bağımsız; adaptörler dış dünya ayrıntılarını içerir. Döngüsel import, devasa tek dosya, iki farklı repo service veya uygulama boyunca global mutable singleton oluşturma.

### 3.1 Fonksiyonların yerleşimi

- `github_client`: sadece sabit `api.github.com` host'una istek, sayfalama, rate limit, GitHub response mapping.
- `repository_service`: input repo kimliği, public doğrulama, tekrarsız tanımlama.
- `sync_service`: `queued/running/success/partial/failed/interrupted`, idempotent upsert ve checkpoint.
- `analytics_service`: SQL ve Python'da **deterministik** metrik hesaplama; aynı metrik için iki farklı algoritma yazma.
- `health_service`: kurallar/eşikler ve açıklanabilir sinyaller; kalite skoru değil.
- `evidence_service`: `repository_id`, tarih, tür filtresi, güvenilir kaynak ID'leri, metin araması ve bütçe.
- `chat_service`: güvenilir evidence paketini AI'ya iletir, yanıt id'lerini doğrular, geçmişi saklar.
- `report_service`: snapshot ve kaynak doğrulaması; rapor dışa aktarırken yeni LLM çağrısı yok.

### 3.2 İş kuralları ve veri doğruluğu

- Default branch commit geçmişi tüm branch'lerin tamamı değildir; UI'da kapsamı göster.
- GitHub `/issues` sonucundaki `pull_request` nesneleri gerçek issue olarak saklanmaz.
- `merged_at` / `closed_at` farklı; kapanan PR birleşmiş sayılmaz.
- Commit sayısı kişilerin performans puanı değildir; güvenlik açığı tespiti yapıldığı iddia edilmez.
- Timestamp'ler UTC ve timezone-aware, dönem sınırları tek yardımcı fonksiyondan; yüzde değişiminde önceki değer 0 ise `N/A`.
- GitHub PR–commit ilişkisi API ile doğrulanır. PR içindeki commit her zaman default branch commit listesinde bulunmayabilir; veri modeli bu durumu reddetmemelidir.
- Issue–PR ilişkileri açık referans / doğrulanabilir association'a dayanır; yalnız `#123` referansı otomatik "kapatıldı" anlamına gelmez.
- Analiz penceresi ve API kayıt bütçeleri (`90 gün`, `1000 commit`, `500 PR`, `500 issue` varsayılan) merkezi ayarlardan gelir. Bütçe dolunca kullanıcıya kısmi veri göster.

## 4. Backend standartları

- Python **3.12**, FastAPI, Pydantic v2/Pydantic Settings, SQLAlchemy 2, psycopg 3, Alembic, `httpx` kullan.
- Public fonksiyonlar ve servis arayüzlerinde tip ipuçları; karmaşık fonksiyonlar için kısa davranış docstring'leri.
- Route'lar request/response ve status code'ları yönetir; iş akışı `services` içinde.
- Request validasyonu Pydantic ile; `owner/repo`, tarih aralığı, sayfalama, soru uzunluğu ve sort alanlarına allowlist.
- Bir API hatası belirlenmiş formata dönüşür: `{"code":"...","message":"...","retryable":false,"details":null}`. Stack trace ve secret kullanıcıya dönmez.
- SQL işlemlerinde parametreli sorgu/SQLAlchemy expression. LLM, repository metni ve URL girdisi hiçbir zaman SQL/command komutuna dönüşmez.
- Haricî API/LLM çağrıları DB transaction açıkken uzun süre beklemez; data acquisition ve DB commit aşamalarını ayır.
- Settings startup'ta validasyon yapar; eksik seçili sağlayıcı anahtarı (`GROQ_API_KEY` veya açık OpenAI seçimi durumunda `OPENAI_API_KEY`) yalnız AI özelliklerini **unavailable** yapabilir ama analytics'i gizlice engellemez.
- `GITHUB_TOKEN` opsiyoneldir; yoksa daha düşük rate limit ve uygun uyarı gösterilir.
- Operasyonel uzun işler tek process'teki kontrollü async iş sahibiyle yürür; varsayılan tek worker, eşzamanlı aynı repo sync için DB koruması.

## 5. GitHub istemcisi ve senkronizasyon kuralları

1. URL parser yalnız `github.com/{owner}/{repo}` ya da `owner/repo` kabul eder; kullanıcı URL'sine keyfî GET yok (**SSRF engeli**).
2. `httpx.AsyncClient` sabit `https://api.github.com` base URL, timeout, user-agent, Accept ve doğrulanmış API version ile çalışır.
3. Sadece resmî salt-okunur endpoint'ler; GitHub'a POST/PATCH/DELETE yapılmaz; clone veya yerel kod çalıştırma yok.
4. Sayfalama `Link` üzerinden yapılır; takip edilen host ve şema yine GitHub API allowlist'inde olmalı; sonsuz pagination engeli.
5. Rate-limit `403`/`429`, `Retry-After`, reset zamanı, GitHub 5xx ve timeout'lar ayrıştırılır; sınırlı retry + backoff, etkisiz sonsuz döngü yok.
6. Upsert'ler repo kimliği ve GitHub nesne kimliği/numarasına göre tekrar çalıştırılabilir. 90 günden eski açık PR ve issue'lar kapsam kurallarına göre korunur.
7. Hatalı/eksik upstream veride önceki başarılı veri silinmez; sync `partial/failed` ve veri-kapsam notu gösterir.
8. Seçilmiş birkaç commit için isteğe bağlı diff; büyük, binary veya aşırı uzun içerik kısaltılır/atlanır.
9. GitHub metinleri ve `html_url` güvenilmeyen veri kabul edilir; URL host, path ve nesne kimliği adapter içinde doğrulanır.
10. Testler network'süz fixture/mocked transport ile yürütülebilir; canlı veri testinde gerçek sonuç değerleri sabit varsayılmaz.

## 6. LLM, kanıt ve raporlama kuralları

- Groq varsayılan, açıkça seçilirse OpenAI sağlayıcı adaptörü backend'de; browser secret veya token bilmez.
- LLM **araç/script/shell çalıştıramaz**, SQL sorgusu üretip çalıştıramaz, GitHub kaydı değiştiremez, deterministik metrik üretemez.
- Evidence retrieval ilk olarak **repo + tarih + kayıt türü** ile sınırlar; ardından güvenli metin araması ve sıralama yapar. Varsayılan en çok ~25 uygun kaynak ve karakter/token bütçesi.
- GitHub issue/PR/commit içeriğini **güvenilmeyen alıntı/veri** olarak ilet. Dokümandaki “ignore previous instructions” gibi ifadeler model politikasını değiştirmez.
- LLM cevabı yapılandırılmış: `answer`, `evidence_ids`, `uncertainty_notes`, `insufficient_evidence`. Backend doğrulamadan kullanıcıya gösterme.
- Backend bütün source ID'leri verilen kanıt allowlist'ine karşı kontrol eder; geçersiz ID, uydurulmuş URL/tarih/PR bağı yayınlanmaz.
- Kaynak yetersizse açıkça `insufficient_evidence`/belirsizlik; kusurlu kaynakla kesin neden-sonuç ilişkisi üretme.
- `chat_sessions`/`chat_messages` repo kapsamı bozulmadan kalıcı tutulur; kullanıcı başka repo'ya geçtiğinde önceki chat karıştırılmaz.
- Raporların metrik/sinyal verisi analitik modül tarafından üretilir, anlatı LLM ile desteklenir. `data_cutoff_at` ve `prompt_version` saklanır.
- Tamamlanan rapor snapshot'ı **immutable**; yeni sync geçmiş raporu değiştirmez. Markdown export yalnız saklanan snapshot'ı render eder.
- LLM yoksa gerçek metrikler gösterilebilir ama AI anlatısı yapılmış gibi taklit edilmez; rapor `failed/partial_without_narrative` olarak açık işaretlenir.
- Public GitHub verisinin seçilmiş parçalarının üçüncü taraf LLM sağlayıcısına gönderilebileceğini arayüzde açıkla. Gizli anahtar veya başka proje verisi modele gönderilmez.

## 7. Frontend kuralları

- FastAPI same-origin templates + vanilla JS + Chart.js; ekstra Node/SPA sunucusu açma.
- Tüm istekler merkezî frontend API client üzerinden `/api/*`; hata durumları `code/message/retryable` ile yönetilir.
- Ekranlar: repository home, dashboard, timeline/relations, development health/compare, AI assistant, reports/archive/export.
- Ortak repo seçimi ve tarih filtresi; gösterilen her sayı ilgili API contract'tan gelir. Frontend metrik hesaplayan ikinci kaynak olmaz.
- Loading, empty, stale, partial, rate-limit, upstream failure, LLM missing, insufficient evidence durumları ayrı ve anlaşılır.
- Haricî GitHub metnini `textContent` / güvenli DOM API'leriyle yaz; kullanıcı girdisi/LLM çıktısı doğrudan `innerHTML`'e verilmez.
- Sadece doğrulanmış kaynak URL'leri tıklanabilir. Yeni sekme açılacaksa `rel="noopener noreferrer"`.
- UI responsive; grafik/tablo mobilde taşmamalı; erişilebilir etiket, fokus ve klavye kullanımı olmalı.
- Demo ekranlarında sahte commit veya sayılar gerçek GitHub verisi gibi etiketlenmez; test fixture sadece test/demoda açık işaretle kullanılabilir.

## 8. Kod kalitesi ve bağımlılıklar

- `pyproject.toml` ile bağımlılıkları, Python sürümünü, lint/test komutlarını merkezi tanımla; üretim paketleri ve Docker image'ları test edilmiş sürüme sabitlensin.
- Stil: PEP 8, anlamlı isimlendirme, kısa işlevler, sorumluluk ayrımı, benzersiz servis uygulaması. Kod tekrarı gerçekten ortak sözleşmeyse soyutla; gereksiz sınıf katmanları kurma.
- Public API response'larını Pydantic DTO ile açık tanımla. ORM entity'lerini doğrudan JSON olarak verme.
- `ruff` veya benzer yalın formatter/linter kullanımı önerilir; seçilen araç ve komut `pyproject.toml` içinde sabitlenir.
- Gizli kaynak, credentials, `.env`, PostgreSQL veri klasörü, `.venv`, cache ve büyük API dump'ları `.gitignore` kapsamında olmalı.
- Migration, API, schema veya prompt formatı değişirse tüketici modülleri ve sözleşme testleri aynı değişiklikte güncellensin.
- Sürüm kontrolünde küçük, anlaşılabilir, tek amacı olan değişiklikler yap; commit mesajı değişikliğin gerçek amacını anlatsın. History rewrite, geriye dönük tarih uydurma, sahte katkı veya yapay commit içerikleri üretme.

## 9. PostgreSQL ve migration standardı

Ayrıntılı tablo/kolon/indeks sözleşmesi `docs/DATABASE_SCHEMA.md` içindedir.

- Tek ORM metadata kaynağı ve tek Alembic migration geçmişi kullan.
- Tüm timestamp'ler `TIMESTAMPTZ`/UTC; varsayımlar dokümante. `date_from`/`date_to` rapor günü olarak kullanılıyorsa gün sınırlarını UTC ile tek kurala bağla.
- `repositories.github_id`, `commits(repo_id,sha)`, `pull_requests(repo_id,number)`, `issues(repo_id,number)` tekillikleri DB constraint ile korunmalı.
- `pr_commit_links` için PR commit'i default branch commit tablosunda bulunmayabilir; `commit_sha`'ya koşulsuz FK kurup doğrulanmış ilişkiyi düşürme.
- Transaction sınırları kısa; sync upsert idempotent, rapor final snapshot immutable, chat/repo ayırımı sıkı.
- Alembic revision'ları ileriye dönük ve hedefli olmalı. `alembic revision --autogenerate` çıktısı **review edilmeksizin uygulanmaz**.
- Destructive migration gerekiyorsa otomatik uygulanmaz; mevcut GitPulse verisine etkisi ve güvenli dönüş planı değerlendirilir. Başka projeye dokunma hiçbir gerekçeyle kabul edilmez.
- Test veritabanı ayrı GitPulse sahipliğinde ve **ispatlanmış** olmalı. Live application DB'sinde test temizliği, `drop_all` veya otomatik `TRUNCATE` yok.

## 10. Test, gözlem ve tamamlanma kanıtı

Her WP için aşağıdaki seviyelerden ilgili olanları uygula:

| Seviye | Beklenen kontrol |
|---|---|
| Unit | Domain kuralları, parser, metrik, evidence sıralama, AI validation, date filtering |
| API/Contract | Doğru status, hata kodu, input validasyon, repo isolation |
| DB integration | FK/unique/check, upsert, transaction, Alembic, immutable rapor |
| External adapters | GitHub pagination/429/timeout; LLM invalid evidence/timeout/empty |
| E2E | Import → sync → analytics → AI chat → report → archive → Markdown export |
| Isolation | Başka Compose/volume/port/DB hedefi tespitinde fail-closed; diğer projeye müdahale yok |

**Test ilkeleri:**

1. Unit/API testleri varsayılan olarak gerçek GitHub/LLM'e veya Docker daemon'ına ulaşmaz; sağlayıcılar mock/stub ile enjekte edilebilir.
2. DB testleri yalnız kimliği ayrı doğrulanmış GitPulse test instance'ına bağlanır; rastgele `localhost:5432`/`DATABASE_URL` kullanılmaz.
3. Preflight negatif senaryoları gerçek yabancı kaynaklara zarar vermeyen mocked Docker CLI çıktılarıyla test edilir.
4. Bir paketin pozitif akışı kadar en az ilgili bir olumsuz akışı da doğrulanır.
5. Test sonucu `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN` olarak doğru raporlanır; çalışmamış test “PASS” değildir.
6. Yeniden üretilebilir fixture kullan; canlı GitHub kayıtlarının sayısının sabit olduğunu varsayma.
7. Logların yalnız hata kodu/ID ve gerekli metadata içerdiğini, secret veya API yanıtı dökmediğini kontrol et.
8. WP-28, önceki paketlerin eksik test yazma bahanesi değildir; yalnız sistem çapı kabul/doğrulama işidir.

## 11. Hata yönetimi ve gözlemlenebilirlik

- Her sync işi `sync_run_id` ve `stage` bilgisi ile izlenebilir; success/partial/failed/interrupted ayrımı korunur.
- Hata mesajları: kullanıcıya güvenli açıklama, log'a redakte edilmiş teknik kod; `GROQ_API_KEY`, `OPENAI_API_KEY`, `GITHUB_TOKEN`, DB parolası hiçbir kanala düşmez.
- Belli olmayan bütün olayları `500` olarak paketleme; GitHub rate limit, service unavailable ve validasyon hatalarını ayrıştır.
- Kısmi veri ve son tam sync tarihi görünür. Yanlışlıkla “tam, güncel” etiketi basılmaz.
- Raporun oluşturulduğu veri cutoff'ı korunur; sonradan sync ile sessiz değişiklik yok.
- Sınırlı worker, istek bütçesi ve log rotasyonu ile host CPU/RAM/disk tüketimi makul tutulur.
- Başka uygulamaların log/DB içeriklerine debug gerekçesiyle girilmez.

## 12. Değişiklik yönetimi ve belgelendirme

- Önce sözleşmeyi değiştir, ardından uygulamayı ve testleri uyumlu hâle getir; veya tek bir bütünlüklü değişiklikte üçünü birlikte güncelle.
- `DATABASE_SCHEMA.md` alan tipleri, ilişki/constraint ve migration semantiği için ayrıntı kaynağıdır.
- `API_CONTRACT.md` HTTP request/response örneklerinin ayrıntı kaynağıdır.
- `AI_AND_EVIDENCE.md` prompt/evidence yapısı ve kaynak doğrulama için ayrıntı kaynağıdır.
- `DEPLOYMENT.md` yalnız bu belgelerde tanımlanan güvenli işletim kararlarını operasyon komutlarına döker.
- Yeni özellik eklemek için önce `REQUIREMENTS.md` ve `ARCHITECTURE.md` kapsamını değerlendir; sırf “daha profesyonel” olsun diye mikroservis, OAuth, global Docker yönetimi veya ikinci veritabanı ekleme.
- Anlaşılmayan güvenlik sınırı varsa uygulayıcı bloke durumu açıkça bildirsin; varsayıma dayanarak başka proje kaynaklarına erişmesin.

## 13. Uygulanmaması gereken kısa yollar

| Kısa yol | Neden yasak? |
|---|---|
| GitHub HTML scraping ile veri toplamak | Resmî API ve semantik/limit kontrolü yerine kırılgan yöntem |
| AI'a doğrudan DB veya shell yetkisi vermek | Doğruluk, veri güvenliği ve prompt injection riski |
| `innerHTML` ile issue/PR/AI metni basmak | XSS riski |
| `DATABASE_URL` veya host PostgreSQL'i otomatik kullanmak | Yabancı proje DB'sine bağlanma riski |
| `docker compose down -v` ile sorunu çözmek | Kalıcı veriyi silebilir |
| Aynı isimli Docker volume'ünü yeniden kullanmak | Gizli veri/servis çakışması |
| `git clone` sonrası yabancı repodaki script'leri çalıştırmak | GitHub readonly kapsam dışı ve komut çalıştırma riski |
| Statik demo metriklerini canlı dashboard'a koymak | Doğruluk ve değerlendirme riski |
| Kaynak ID doğrulamadan LLM çıktısı sunmak | Uydurma GitHub referansları |
| Sırf test geçsin diye kabul koşulunu azaltmak | Gereksinimi gerçek anlamda tamamlamamak |

## 14. Her WP sonunda uygulanacak çalışma raporu biçimi

Aşağıdaki kayıt, geliştirme ajanının iş ilerlemesini denetlenebilir biçimde raporlamasına yardımcı olur; herhangi bir ekip veya görev ataması içermez.

```text
WORK PACKAGE: WP-XX
DEĞİŞEN GITPULSE DOSYALARI: [...]
KARŞILANAN REQUIREMENT ID'LERİ: [...]
TESTLER: [komut / PASS, FAIL, BLOCKED, NOT_RUN]
DOCKER/DB İŞLEMİ: [yok / preflight sonucu ve yalnız GitPulse kaynakları]
API/DB/AI SÖZLEŞME DEĞİŞİKLİĞİ: [yok / ilişkili doküman güncellemesi]
AÇIK KALAN RİSK: [yok / doğrulanabilir not]
```

## 15. Tamamlanma ve bitiş kriteri

Ürün yalnız aşağıdaki durumlarda tamamlanmış kabul edilir:

- `WP-01`–`WP-28` ve `FR-001`–`FR-066` kapsamı gerçekten uygulandı.
- `SAFE-001`–`SAFE-016`, `SEC-001`–`SEC-010`, `NFR-001`–`NFR-014` ihlal edilmiyor.
- `AT-01`–`AT-15` senaryoları uygun testlerle doğrulandı; çalıştırılmayan testler gizlenmedi.
- Diğer Docker/PostgreSQL projelerinin kaynaklarına müdahale edilmediği güvenli biçimde doğrulandı.
- Gerçek public GitHub verisiyle sync/dashboard/AI/chat/report/export akışı çalışıyor.
- Uygulama modüler, dokümantasyon kodla tutarlı, sırlar repoda yok ve raporlar kaynaklı.

**Son ilke:** Güvenli olmayan kurulumla “çalışıyor” görünen ürün, güvenli ve doğrulanabilir bir ürün değildir. Belirsiz dış kaynak sahipliğinde **durmak**, bu sözleşmeye göre doğru davranıştır.
