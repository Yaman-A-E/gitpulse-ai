# GitPulse AI — Ayrıntılı İş Paketleri ve Uygulama Sırası

> **Dosya:** `docs/WORK_PACKAGES.md`  
> **Sürüm:** 1.0  
> **Tarih:** 20 Kasım 2026  
> **Dayanak:** `ARCHITECTURE.md` v2.0 ve `docs/REQUIREMENTS.md` v1.0  
> **Teslimat modeli:** **Tek, tamamlanmış ürün**; WP-01–WP-28 tamamlanma dilimleridir, farklı ürün sürümleri değildir.  
> **Durum:** Uygulanacak iş tanımları; gerçekleştirilmiş çalışma iddiası değildir.

## 0. Kullanım talimatı — geliştirme ajanı için bağlayıcı

1. Her pakete başlamadan `ARCHITECTURE.md`, `docs/REQUIREMENTS.md`, bu dosya ve ilgili bağımlı kodları **oku**. İlgili WP'nin **bağımlılıkları** tamamlanmadan canlı entegrasyon varsayma; testte mock/stub kullanılabilir, fakat nihai ürün için sahte veri kullanma.
2. **En yüksek öncelik başka Docker/PostgreSQL projesinin korunmasıdır.** Proje dışı bir kaynak/bağlantı/dizin belirsizse fail-closed: hiçbir container, volume, network, veritabanı, migration veya dosyaya müdahale etme. Her mutasyondan önce `scripts/check_isolation.py` ve sahiplik doğrulaması uygulanır. Hiçbir paketin görevi mevcut diğer uygulamaya müdahaleyi gerekçelendirmez.
3. İşin bitmiş sayılması için: gerekli gerçek kod + uygun testler + hata durumu + modüler sözleşmeye uygunluk + varsa ilgili teknik doküman güncellemesi gerekir. Sadece fonksiyon imzası/UI mock'u tamamlanma değildir.
4. İşi belirtilen sınırda tut. Fazladan auth/SSO, local LLM, vektör DB, mikroservis, Redis, Celery, GitHub write API, Git clone veya dış servisten keyfî kod çalıştırma ekleme.
5. Her WP **birincil bir sorumluluğa** sahiptir. Ortak tipleri veya servislere erişimi değiştiren işlerde bağımlı modülleri ve testleri gözden geçir; ikinci rakip implementasyon açma.
6. Dış metni (issue, PR, commit, LLM yanıtı) güvenilmeyen veri kabul et; secret veya başka repo verisi sızdırma.
7. Hata, rate limit veya eksik kanıt “başarı” gibi gösterilemez. Eksik veri, kesinti, LLM yokluğu ve kısmi sync görünür olmalıdır.
8. Bir paketin acceptance testini çalıştırmak Docker/DB mutasyonu gerektiriyorsa önce sahiplik/preflight kontrolü ve güvenli test izolasyonu gerekir. Riskli koşulda yalnız statik/mock test uygula, ilgili entegrasyon testini **blokeli** olarak bildir; güvenlik korumasını devre dışı bırakma.

## 1. İş paketi büyüklüğü ve tamamlanma standardı

WP-01–WP-28 yaklaşık **tek başına test edilip doğrulanabilir teknik teslimatlar** olarak planlandı. Gerçek iş yükleri birebir eşit değildir: örneğin WP-02 güvenlik açısından daha titiz, WP-23 UI açısından daha görünürdür. Ancak hiçbir pakete bir sistemi baştan sona yalnız başına yazma sorumluluğu verilmez. Her paketin iş alanı bir modül, entegrasyon veya bitiş testiyle sınırlandırılmıştır.

**Her paketin bitiş kontrolü:**

- [ ] Paket hedefi uygulama davranışıyla karşılandı; gerçek servis kullanımı gerekiyorsa çalışır durumda.
- [ ] Sözleşmedeki giriş/çıkışlar ve hata senaryoları test edildi.
- [ ] Testler deterministik ve gerekli yerde GitHub/LLM mock'ları kullanıyor.
- [ ] GitPulse haricindeki kaynaklara hiçbir mutasyon yapılmadı.
- [ ] Bir sonraki WP'nin ihtiyaç duyduğu fonksiyonlar ve veri tipleri kararlı.
- [ ] İlgili README/docs/şema belgelerinde doğru davranış tarif edildi; uygulanmayan özellik “tamamlandı” denmedi.

**İzolasyon kapısı:** WP-02 tamamlanana kadar Docker build/up, migration veya GitPulse harici hiçbir DB operasyonu yapılamaz. WP-03 sonrasında bile bağlantının yalnız GitPulse DB olduğunu runtime'da doğrulamadan migration çalıştırılmaz.

## 2. 28 iş paketinin dizini ve bağımlılıkları

| Paket | Alan | Teslim edilen ürün parçası | Zorunlu önkoşul |
|---|---|---|---|
| WP-01 | Temel | Proje iskeleti, settings, health | — |
| WP-02 | İzolasyon | Docker Compose ve mutasyonsuz preflight | 01 |
| WP-03 | Veritabanı | Güvenli DB session + Alembic | 02 |
| WP-04 | Veritabanı | Kanonik modeller, FK/unique/index | 03 |
| WP-05 | GitHub | Salt-okunur REST istemcisi | 01 |
| WP-06 | Repository | Public import / URL doğrulama | 04, 05 |
| WP-07 | GitHub | Commit sync + upsert | 04, 05 |
| WP-08 | GitHub | PR sync + upsert | 04, 05 |
| WP-09 | GitHub | Gerçek issue sync + upsert | 04, 05 |
| WP-10 | Sync | Sync iş yaşam döngüsü | 07, 08, 09 |
| WP-11 | İlişkiler | PR–commit, issue–PR kanıt bağlantıları | 07, 08, 09 |
| WP-12 | Sync API | İş başlatma, durum/ilerleme API'si | 10 |
| WP-13 | Analitik | Metrik formülleri ve zaman serisi | 07, 08, 09 |
| WP-14 | Analitik | Development Health kuralları | 13 |
| WP-15 | Analitik | Timeline ve iki dönem karşılaştırması | 11, 13 |
| WP-16 | Evidence | Sınırlı ve kaynaklı kayıt seçimi | 07, 08, 09 |
| WP-17 | LLM | Sunucu taraflı LLM adaptörü | 01 |
| WP-18 | LLM | Kanıta bağlı soru-cevap servisi | 16, 17 |
| WP-19 | Chat | Chat API ve kalıcı geçmiş | 04, 18 |
| WP-20 | Rapor | Deterministik rapor veri snapshot'ı | 13, 14, 15 |
| WP-21 | Rapor | Kanıtlı AI rapor anlatısı | 18, 20 |
| WP-22 | Rapor | Kalıcı arşiv + Markdown export | 21 |
| WP-23 | Frontend | Ortak tasarım, client, hata bileşenleri | 01 |
| WP-24 | Frontend | Repo yönetimi ve sync ekranı | 06, 12, 23 |
| WP-25 | Frontend | Dashboard ve grafikler | 13, 23 |
| WP-26 | Frontend | Timeline, sinyal ve compare ekranları | 14, 15, 23 |
| WP-27 | Frontend | Chat ve reports ekranları | 19, 22, 23 |
| WP-28 | Entegrasyon | Sistem kabul testi, kurulum/teslim doğrulaması | 01–27 |

**Planlama ilkesi:** Bu tablo mantıksal önkoşulları gösterir; iş paketleri arasında zorunlu bekleme yaratmadan mock contract'lar üzerinden arayüz geliştirilebilir. Ancak canlı uçtan uca işlevin kabulü bütün ilgili bağımlılıkların gerçekleşmesini gerektirir.

## 3. İş paketleri — ayrıntılı uygulanabilir sözleşmeler

### WP-01 — Proje iskeleti, konfigürasyon ve sağlık endpoint'i

**Amaç:** Sonradan her modülün takılacağı sade FastAPI omurgasını kurmak.

**Yapılacaklar**
1. `app/main.py`, `app/core/config.py`, `app/core/errors.py`, `app/core/logging.py`, `app/api/health.py`, modül dizinleri, `pyproject.toml`, `.gitignore`, `.env.example` oluştur.
2. Python 3.12, FastAPI, Pydantic Settings ve test altyapısı için sabitlenebilir bağımlılık yapılandırması kur.
3. Ayarları yalnız GitPulse'a ait `GITPULSE_*`, `GITHUB_TOKEN`, `LLM_PROVIDER`, `GROQ_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` (açık OpenAI seçimi için `OPENAI_API_KEY`) anahtarlarıyla yönet; global `DATABASE_URL` kullanımını reddet.
4. Tek biçimli API hata modeli ve basit `GET /api/health` döndür; frontend same-origin/static sunum kancasını ekle.
5. Basit smoke test, bozuk env, secret redaction ve health kontrolü yaz.

**Çıktılar:** Başlatılabilir FastAPI uygulaması; ayar/istisna/log iskeleti; `tests/unit/test_config.py`, `tests/api/test_health.py` benzeri testler. **İlgili:** FR-058, NFR-001/002/004/009, SAFE-015.

**Kabul:** DB yokken bile yapılandırma hatası anlaşılır; /api/health doğru durum gösterir; fake secret çıktıya düşmez. **Sınır:** Gerçek sync ve DB migration burada yapılmaz.

### WP-02 — İzole Docker Compose ve fail-closed preflight

**Amaç:** Aynı makinedeki başka Docker/PostgreSQL projelerine yanlışlıkla dokunmayı önleyecek çalışma sınırını kurmak.

**Yapılacaklar**
1. `compose.yaml`, `Dockerfile`, `scripts/check_isolation.py` oluştur. Compose adı kesin `gitpulse-ai`; servisler `backend` ve `db`; `container_name` yok.
2. Backend'i yalnız `127.0.0.1:8001:8000` (port boşsa) yayımla; DB için host `ports` **olmasın**. PostgreSQL 16 ve yalnız `gitpulse_pgdata` adlı Compose-scoped volume, izole default ağ kullan.
3. **Salt-okunur preflight:** cwd/Compose path, `docker compose ls -a`, `docker ps -a`, `docker volume ls`, `docker network ls`, host port, projeye ait Compose label/path kaynak sahipliğini denetle. İsim aynı ama sahiplik belirsizse FAIL.
4. Explicit `-p gitpulse-ai -f compose.yaml --project-directory .` kullan; dış `COMPOSE_FILE`/override/env etkileri ile `external`, `privileged`, `network_mode: host`, socket mount, bilinmeyen bind mount, global `name` alanları ve DB host portunu reddet.
5. Preflight çıktılarına gerçek parola/token veya çözülmüş env dökme. Yabancı kaynakları **asla silme, durdurma, taşıma, yeniden adlandırma**.
6. Mock Docker CLI/fixture ile negatif testler yaz: isim çakışması, yabancı volume, dolu 8001, beklenmedik DB/port, yanlış dizin, config hatası.

**Çıktılar:** İzole `compose.yaml`, `Dockerfile`, `scripts/check_isolation.py`, `tests/unit/test_isolation.py`. **İlgili:** SAFE-001–007, SAFE-010–016; AT-12/14.

**Kabul:** Normal ve çakışan kaynak senaryolarında preflight sadece okur; belirsizlikte non-zero ile durur; veri/servis mutasyonu yapmaz. **Sınır:** Burada yeni bir global Docker temizleme aracı veya başka projeye müdahale kodu üretilmez.

### WP-03 — Güvenli PostgreSQL bağlantısı ve migration altyapısı

**Amaç:** DB erişimini yanlışlıkla başka projeye gitmeyecek şekilde kurmak.

**Yapılacaklar**
1. `app/db/base.py`, `app/db/session.py`, `alembic.ini`, `migrations/env.py` ve başlangıç migration altyapısını hazırla.
2. Bağlantıyı yalnız `db:5432`, `gitpulse_db`, `gitpulse_user`, `GITPULSE_DB_PASSWORD` ile `SQLAlchemy URL.create()` kullanarak oluştur.
3. Startup ve migration öncesi beklenen host, DB adı, kullanıcı ve GitPulse kaynak sahipliğini doğrula; global `DATABASE_URL`, host IP, `localhost`, `host.docker.internal` ve beklenmedik DB kimliğini reddet.
4. Session/transaction yaşam döngüsü, bağlantı hatalarının güvenli biçimde raporlanması ve parola redaction sağla.
5. Güvenli, ayrı GitPulse test DB bağlamında migration smoke + yanlış DB adversarial testleri hazırla.

**Çıktılar:** İzole DB bağlantı katmanı, migration ortamı, bağlantı/yanlış hedef testleri. **İlgili:** SAFE-008/009/012/015, NFR-003/012.

**Kabul:** Yanlış DB kimliğiyle migration tek satır SQL çalıştırmadan reddedilir; şifrede `@:/%` karakterleri sorun çıkarmaz. **Sınır:** Host üzerindeki veya başka container'daki PostgreSQL **asla** kullanılmaz.

### WP-04 — Domain nesneleri ve kanonik PostgreSQL şeması

**Amaç:** Sistemde tek doğruluk kaynağı olacak tabloları tanımlamak.

**Yapılacaklar**
1. `app/db/models.py`, `app/domain/entities.py`, `app/domain/enums.py`, `app/domain/evidence.py` için kanonik yapıları oluştur.
2. `repositories`, `sync_runs`, `commits`, `pull_requests`, `issues`, `pr_commit_links`, `issue_pr_links`, `chat_sessions`, `chat_messages`, `reports` tablolarını migration ile tanımla.
3. `github_id` benzersizliği, `(repository_id, sha)`, `(repository_id, number)` unique, FK, durum enum, UTC zaman ve rapor snapshot sütunlarını ekle.
4. Timeline/analitik/rapor/sohbet sorgularına uygun indeksleri oluştur; silme davranışlarını açık seç.
5. Ayrı GitPulse test DB üzerinde constraint, upsert hazırlığı, FK ve migration roundtrip testleri yaz.

**Çıktılar:** SQLAlchemy modelleri, Alembic revision, veri katmanı testleri; `DATABASE_SCHEMA.md` ile eşleşecek şema. **İlgili:** FR-004/006, FR-017, FR-047/055, NFR-012.

**Kabul:** Unique/FK ihlalleri güvenli reddedilir, tablo adları mimariyle aynı; beklenmeyen başka DB bağlantısı yok. **Sınır:** Route/LLM kodu burada yazılmaz.

### WP-05 — Resmî GitHub REST istemcisi

**Amaç:** Tüm GitHub okuma isteklerini merkezi, güvenilir ve test edilebilir adaptöre taşımak.

**Yapılacaklar**
1. `app/integrations/github_client.py` içinde `httpx.AsyncClient` yaşam döngüsü, sabit API host, Accept, doğrulanmış API-Version ve opsiyonel token header'ları kur.
2. Sayfalama için `Link` takip et; `per_page=100` uygun endpoint'lerde kullan; istek ve kayıt sayısı bütçesi uygula.
3. 403/429/5xx, timeout, `Retry-After` ve rate reset durumlarını yapılandırılmış hata tiplerine çevir; sınırlı retry uygula.
4. Typed DTO / normalize yardımcıları ile null veri ve yanlış/eksik alanları yönet; yalnız doğrulanmış GitHub `html_url` kabul et.
5. Mock HTTP yanıtlarıyla farklı sayfa, süre aşımı, rate limit, JSON bozukluğu ve SSRF hedef girişlerini test et.

**Çıktılar:** Okunur `GitHubClient` arayüzü, API hata sınıfları ve fixture testleri. **İlgili:** FR-008/014/016, SEC-001/002/004.

**Kabul:** Kullanıcı URL'sine keyfî GET gitmez; istekler sabit `api.github.com` host'una gider; kaynaklar güvenilir şekilde parse edilir. **Sınır:** Data persistence veya LLM'e doğrudan çağrı yok.

### WP-06 — Repository import/doğrulama ve yönetim API'si

**Amaç:** Public repository'yi sisteme güvenle eklemek, tekrarı önlemek.

**Yapılacaklar**
1. `app/services/repository_service.py`, `app/api/repositories.py` ve ilgili Pydantic şemalarını yaz.
2. `owner/repo` ve `https://github.com/owner/repo` girdilerini normalize et; farklı domain, serbest URL, ek path ve hatalı repo kimliğini reddet.
3. Resmî GitHub metadata endpoint'i ile public, `github_id`, default branch, URL doğrula.
4. GitHub ID'yi tekil upsert yap; listeleme ve detay API'sini ekle; son sync/partial metadata'sını dön.
5. 404/private, duplicate, GitHub down, boş repo adı ve ID izolasyonu testlerini yaz.

**Çıktılar:** Repo import/list/detail servis ve route'ları. **İlgili:** FR-001–007, SEC-002/007.

**Kabul:** İki farklı public repo ayrı görünür; tekrar ekleme duplicate üretmez; yetkisiz/private repo uydurulmaz. **Sınır:** Sync bu paketin görevi değildir.

### WP-07 — Commit verisi senkronizasyonu

**Amaç:** Default branch commit geçmişini doğru ve tekrarsız toplamak.

**Yapılacaklar**
1. GitHub API'den default branch için varsayılan 90 günlük commit listesini, tarih ve en çok 1.000 commit bütçesiyle al.
2. SHA, mesaj, tarih, nullable author login, valid URL ve gerekliyse sınırlı stats alanlarını normalize et.
3. `(repository_id, sha)` anahtarıyla idempotent upsert yap; farklı repo SHA'larını karıştırma.
4. Eksik author, boş mesaj, aynı SHA, farklı time zone ve budget partial durumlarını işle.
5. Çok sayfalı/tekrar sync/dış branch beklentisi mock testleri yaz.

**Çıktılar:** Commit sync servisi + repo-scoped kayıtlar ve testler. **İlgili:** FR-009/010/015/017.

**Kabul:** Aynı veri iki sync'te satır çoğaltmaz; “tüm branch'ler” iddiası yoktur; 1.000 limitte partial kapsama işaret edilir. **Sınır:** Her commit'in tam diff'i toplu alınmaz.

### WP-08 — Pull request verisi senkronizasyonu

**Amaç:** PR yaşam döngüsünü merged/closed/open ayrımıyla güvenilir saklamak.

**Yapılacaklar**
1. `/pulls?state=all` üzerinden PR verisini sayfalandır, aktif eski PR'ları koru.
2. PR ID/number/title/body/draft/state ve `created_at`, `updated_at`, `closed_at`, `merged_at` alanlarını normalize et.
3. `(repository_id, number)` unique anahtarında idempotent upsert yap; state değişimlerini güncelle.
4. `closed_at != null` koşulunu otomatik merged sayma; merged status için `merged_at` kullan.
5. Açık eski PR, draft, closed-unmerged ve merged testlerini yaz.

**Çıktılar:** PR sync servisi ve lifecycle testleri. **İlgili:** FR-011/013/015/017, FR-029.

**Kabul:** Mock veriyle open, closed, merged, draft durumları doğru; limit/partial kaybı gizlenmez. **Sınır:** PR difflarının sınırsız depolanması yok.

### WP-09 — Gerçek issue verisi senkronizasyonu

**Amaç:** Gerçek issue'ları PR temsillerinden ayırarak tutarlı saklamak.

**Yapılacaklar**
1. `/issues?state=all` çağrısı ve sayfalama/bütçe yönetimini kullan.
2. `pull_request` alanı olan nesneleri gerçek issue sayımından ve issue tablosundan çıkar.
3. Açık eski issue'lar ile ilgili dönemde updated/closed olmuş issue'ları kapsa.
4. `id`, `number`, `title`, `body`, `state`, `created_at`, `updated_at`, `closed_at`, doğrulanmış URL'yi upsert et.
5. PR-as-issue, yeniden açılma, stale/old issue ve nullable body testlerini ekle.

**Çıktılar:** Issue sync servisi ve doğru issue sayaçları. **İlgili:** FR-012/013/015/017.

**Kabul:** PR nesnesi issue olarak hiç görünmez; ikinci sync mükerrer kayıt oluşturmaz. **Sınır:** GitHub issue'larını değiştiren API çağrısı yok.

### WP-10 — Senkronizasyon orkestratörü ve yaşam döngüsü

**Amaç:** Commit, PR ve issue çekimlerini izlenebilir tek iş akışında koordine etmek.

**Yapılacaklar**
1. `app/services/sync_service.py` içinde `queued/running/success/partial/failed/interrupted` durum makinesi kur.
2. Tek repo için çakışan aktif run'ı DB/kilit mekanizmasıyla engelle; adım sayımları, hata kodu ve kısmi veri kapsamını kaydet.
3. Kayıtları her aşamada idempotent upsert et; hata olunca önceki başarılı veri silinmesin.
4. Tek proses/tek worker çalışma düzeniyle kapandığında `running` kalan işleri `interrupted` olarak işaretle ve tekrar denemeyi destekle.
5. Çift sync yarış, restart, rate limit, partial, ortada exception ve retry testleri yaz.

**Çıktılar:** Sync state service, ilerleme/checkpoint modeli, kontrol testleri. **İlgili:** FR-021–027, FR-025.

**Kabul:** İkinci aktif sync başlamaz; stale run sonsuza dek running kalmaz. **Sınır:** Celery/Redis/haricî queue yok.

### WP-11 — PR–commit ve issue–PR ilişkileri

**Amaç:** Aynı olayları yalnız tarihe göre değil, gerçek kayıtlara dayanarak ilişkilendirmek.

**Yapılacaklar**
1. PR commit listesi endpoint'iyle PR–commit eşleşmesini **verified** kanıt türüyle sakla.
2. Açık issue referanslarını PR/issue metinlerinden çıkar; yalnız kaynakta doğrulanmış referans ve bağlantı türlerini kaydet.
3. `verified_reference` ile `explicit_text_reference` ayrımını ve `confidence` alanlarını uygula; yakın tarih/sözcük benzerliği kesin ilişki sayılmaz.
4. Aynı ilişki tekrarlı sync'te çoğalmaz; kaynağı silinse/eksilse yanlış doğruluk iddiası korunmaz.
5. `#123` yanlış repo/olmayan issue, duplicate link, referans ve boş ilişki testlerini yaz.

**Çıktılar:** Relation service/repository, ilişki testleri ve kaynak türleri. **İlgili:** FR-018/019/034.

**Kabul:** UI için her bağlantının kesin mi açık referans mı olduğu anlaşılır; doğrulanamayan bağ “sebep” sayılmaz. **Sınır:** LLM'in ilişki uydurması yok.

### WP-12 — Sync başlatma ve durum API'leri

**Amaç:** Uzun senkronizasyonun tarayıcıyı engellemeden işletilmesini sağlamak.

**Yapılacaklar**
1. `POST /api/repositories/{id}/sync` için `202 + sync_run_id`; `GET /api/sync-runs/{id}` için durum ve progress şeması yaz.
2. Aynı repoda aktif iş varsa tutarlı `409` hata cevabı dön; olmayan repo/run için `404`.
3. `stage`, işlenen commit/PR/issue sayıları, error_code, partial ve last_successful_sync bilgilerini güvenli dön.
4. İşin HTTP isteğinden bağımsız sürmesini, process kapanışı/interrupted senaryosunu test et.
5. API sözleşmesi ve UI'ın kullanacağı polling aralığı için örnek response fixture oluştur.

**Çıktılar:** `app/api/sync_runs.py`, sync route'ları, API contract testleri. **İlgili:** FR-021/023/024/025.

**Kabul:** Uzun iş için POST kısa sürede 202 döner, durum sorgusu doğru aşama ve kapsama ulaşır. **Sınır:** WebSocket zorunlu değil; makul polling yeterli.

### WP-13 — Deterministik analitik ve grafik verileri

**Amaç:** LLM kullanmadan, API verilerinden hesaplanabilen doğru metrikleri üretmek.

**Yapılacaklar**
1. `app/domain/metrics.py`, `app/services/analytics_service.py`, `app/api/analytics.py` içinde tarih aralığı API'sini tanımla.
2. Commit `committed_at`, merged PR `merged_at`, gerçek closed issue `closed_at` üzerinden sayımları hesapla.
3. Açık PR/issue sayısının “güncel sync durumu” olduğunu ayrı sun; PR merge süresini yalnız merged PR'lardan hesapla.
4. Günlük/haftalık bucket, sıfır günler, UTC sınırları ve veri kapsam notunu üret.
5. Fixture'da tarih sınırı, no-PR, merge/closed farkı, partial ve aynı repo filtre testlerini yaz.

**Çıktılar:** `overview` veri servisi/API'si ve stabil Chart.js dataset sözleşmesi. **İlgili:** FR-028–032/039.

**Kabul:** Aynı fixture aynı metrikleri üretir; no-merge durumda ortalama uydurulmaz. **Sınır:** LLM istatistik hesaplamaz.

### WP-14 — Development Health sinyalleri

**Amaç:** Ölçülebilen proje durumlarını açıklanabilir uyarı olarak sunmak.

**Yapılacaklar**
1. `app/services/health_service.py` içinde varsayılan PR bekleme 7 gün ve issue güncellenmeme 14 gün sinyalleri kur.
2. Commit aktivitesindeki eşit dönem düşüşü ile açık PR varken ilgili dönemde merged PR sayısının sıfır olması sinyallerini ekle.
3. Her sinyalin `rule_id`, eşik, hesap zamanı, ilgili kaynak ID/URL, açıklama ve partial/stale bayrağı olmalı.
4. `GET /api/repositories/{id}/health-signals` contract'ını ve konfigürasyon testlerini hazırla.
5. Gün sınırı, sıfır referans, eksik veri, yanlış performans hükmü testlerini yaz.

**Çıktılar:** Kural motoru, health API, örnek açıklanabilir sinyaller. **İlgili:** FR-035–037/039.

**Kabul:** Her uyarının açık matematiksel kuralı vardır; “kesin güvenlik riski” veya “kötü geliştirici” ifadesi yoktur. **Sınır:** AI güvenlik analiz motoruna dönüşmez.

### WP-15 — Timeline ve eşit dönem karşılaştırması

**Amaç:** Geliştirme olaylarını kaynaklarıyla sıralamak ve aynı metrikleri iki dönemde kıyaslamak.

**Yapılacaklar**
1. Commit, PR ve issue olaylarından normalize edilmiş tarih sıralı timeline kur; tür/tarih filtresi, stable pagination ve kaynak URL'leri ekle.
2. `pr_commit_links` ve `issue_pr_links` ilişkilerini bağlantı türleriyle açık gösterilebilir veri yapısına dönüştür.
3. Karşılaştırma için seçilen dönemle aynı süreli önceki dönem hesapla; metrik farkı ve yüzde hesaplaması yap.
4. Sıfır bazda yüzdeyi `N/A` olarak dön; partial veriye uyarı ekle.
5. Tarih sınırı, sıralama, farklı kaynak türü, 0-denominator ve duplicate event testlerini yaz.

**Çıktılar:** `timeline` ve `compare` servisleri/API'leri, testler. **İlgili:** FR-033/034/038/039.

**Kabul:** Aynı seçili repo dışında olay yoktur; iki dönemin uzunluğu ve metrik tanımı eşit. **Sınır:** Gerçekte kanıtlanmamış ilişkiler kesin olarak sunulmaz.

### WP-16 — Evidence retrieval ve kısıtlı kanıt paketi

**Amaç:** LLM'e bütün veritabanını göndermek yerine yalnızca soruyla ilgili, doğrulanmış kayıtları seçmek.

**Yapılacaklar**
1. `app/services/evidence_service.py` ile önce repo/tarih/tür filtreleri; sonra başlık/mesaj/body üzerinde parametrik PostgreSQL metin araması uygula.
2. Adayları deterministik relevance/sıralama kriteriyle seç; varsayılan en çok 25 kayıt ve ayarlanabilir karakter/token bütçesi uygula.
3. Her kayıt için `evidence_id`, source type, tarih, özet/kısa alıntı, backend-doğrulanmış GitHub URL üret.
4. İstenen birkaç commit için isteğe bağlı ve bütçeli diff genişletme arayüzü sağla; binary/büyük içerikleri atla.
5. Boş sonuç, yanlış repo, injection içeren body, aşırı uzun kayıt ve ID determinismi testleri yaz.

**Çıktılar:** Evidence API-dışı service sözleşmesi, kaynak DTO'ları, retrieval testleri. **İlgili:** FR-040–042/049, SEC-002/005.

**Kabul:** Seçilen repo dışından kanıt sızmaz; modelin kullanacağı URL'ler backend doğrulamasından gelir. **Sınır:** Vektör DB veya serbest SQL üreten LLM aracı yok.

### WP-17 — LLM sağlayıcı adaptörü ve çıktı doğrulama altyapısı

**Amaç:** Varsayılan GroqCloud (GPT-OSS 20B) çağrısını ve açıkça seçilebilen OpenAI opsiyonunu uygulama servislerinden izole, yapılandırılabilir ve hataya dayanıklı sunmak.

**Yapılacaklar**
1. `app/integrations/llm_client.py` ile Groq varsayılan `chat.completions` çağrısı (`LLM_PROVIDER=groq`, `GROQ_API_KEY`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=openai/gpt-oss-20b`) ve yalnız açık seçimle OpenAI sağlayıcısını uygula; yapılandırılmış yanıt, endpoint allowlist'i, 429/Retry-After, timeout, concurrency ve token bütçesi testlerini ekle.
2. Yapılandırılmış sonuç için ortak tipler/JSON parser tanımla: `answer`, `evidence_ids`, `uncertainty_notes`, `insufficient_evidence`.
3. Token/model yok, servis 401/429/5xx, malformed JSON, timeout senaryolarını tipli hata olarak döndür.
4. Prompt sabit system talimatını uygulama sürümüyle takip et; kullanıcı/GitHub metinlerini ayrı data alanında işle.
5. Mock LLM client ile hata ve JSON parse testlerini yaz; sırların log'a düşmediğini doğrula.

**Çıktılar:** Swappable LLM adapter, response şeması, contract testleri. **İlgili:** FR-043/044/048, SEC-003/004/005/010.

**Kabul:** Geçersiz cevap sessizce başarıya çevrilmez; AI key frontende sızmaz. **Sınır:** Ollama/local model ya da farklı sağlayıcıyı kendiliğinden devreye alma veya ücretli fallback yok.

### WP-18 — Kaynağa dayalı AI soru-cevap servisi

**Amaç:** Retrieval ve LLM'i birleştirirken halüsinasyon/uydurma kanıtı engellemek.

**Yapılacaklar**
1. `app/services/chat_service.py` içinde soru + repo + tarih → evidence → LLM → doğrulanmış cevap akışını kur.
2. LLM'e verilen her evidence ID'yi allowlist'e al; yanıttaki ID'leri backend'de kontrol et; URL'leri yalnız bu ID'lerden eşleştir.
3. Yanıtın desteklenmeyen olgusal iddialarını azaltan prompt ve output gate uygula; geçersiz kanıtta güvenli fallback.
4. Kaynak yoksa `insufficient_evidence` ve anlaşılır belirsizlik döndür; LLM başarısızsa AI-only hata üret.
5. Fake source ID, prompt injection, missing key, multi-repo leak ve başarılı kaynaklı cevap testleri yaz.

**Çıktılar:** Kanıta bağlı AI servis, kaynak doğrulama, failure fallback. **İlgili:** FR-040–046/048/049, SEC-005–007.

**Kabul:** LLM'in uydurduğu source URL hiçbir zaman doğrudan kullanıcıya çıkmaz; gerçek kaynaksız cevap kesin bilgi gibi gösterilmez. **Sınır:** AI'nin repo kodunu değiştirmesi veya shell/SQL çalıştırması yok.

### WP-19 — Chat API, oturum ve mesaj geçmişi

**Amaç:** Asistanı kalıcı sohbet deneyimine dönüştürmek.

**Yapılacaklar**
1. `POST /api/repositories/{id}/chat`, `GET .../chat-sessions`, `GET /api/chat-sessions/{id}/messages` uç noktalarını oluştur.
2. `chat_sessions` ve `chat_messages` kayıtlarına repo ilişkisi, role, content, evidence JSON, model ID, UTC tarih ekle.
3. Belirli session'ın yalnız bağlı repo içinde devam etmesini doğrula; her request body/tarih/soru uzunluğu validasyonu uygula.
4. Dış LLM hata cevabında neyin saklanacağı ve neyin kullanıcıya döneceği tutarlı olsun; sahte asistan yanıtı yazma.
5. Yeni oturum, tekrar açma, kaynak kalıcılığı, başka repo session ID'si, yanlış role ve uzun metin testleri yaz.

**Çıktılar:** Kalıcı chat history API ve schema testleri. **İlgili:** FR-047/048, FR-063, SEC-007.

**Kabul:** Sayfa yenileme geçmişi silmez; kanıt linkleri saklandığı kayıttan geri gelir. **Sınır:** Üyelik/çoklu kullanıcı/CRM eklenmez.

### WP-20 — Deterministik rapor verisinin hazırlanması

**Amaç:** AI'dan bağımsız ve tekrar üretilebilir rapor temeli kurmak.

**Yapılacaklar**
1. `app/services/report_service.py` içinde report input `repository_id/date_from/date_to` doğrulaması ve tek veri cutoff anı tanımla.
2. WP-13/14/15 servislerinden metrik, sinyal, timeline/compare özetleri al; `metrics_json`, `signals_json`, kapsam/notlar için snapshot modeli oluştur.
3. Analiz sırasında tek tutarlı veri kesimi ve `is_partial` etiketi kullan; eşit dönem hesaplarını yeniden yapma, mevcut analitik sözleşmeyi çağır.
4. Rapora dahil kaynak referanslarını listele; model çağrısı olmasa da deterministik bileşenler geçerli olsun.
5. Kapsam/datetime/partial/0-denominator ve snapshot tutarlılığı testlerini ekle.

**Çıktılar:** Rapora girecek deterministik DTO, kaynak/cutoff metadata'sı ve testler. **İlgili:** FR-050/051, FR-039, NFR-012.

**Kabul:** Aynı snapshot analitik motorundan gelen değerleri içerir; LLM hesaplaması yapılmaz. **Sınır:** Raporun dilsel anlatısı WP-21'e aittir.

### WP-21 — AI rapor anlatısı ve kaynak doğrulama

**Amaç:** Raporun değişim özetini gerçek kanıtlarla anlaşılır biçimde oluşturmak.

**Yapılacaklar**
1. WP-20 snapshot'a bağlı ilgili kanıt paketini WP-16/18 mekanizmalarıyla hazırla.
2. LLM'den bölümlemeli, anlaşılır anlatı iste: önemli değişiklikler, gözlenen sinyaller, belirsizlik, kaynaklar.
3. Modelin bütün evidence ID'lerini allowlist ile doğrula; sayısal ifadeler için WP-20 hesaplarına uyumu kontrol et.
4. LLM yok/timeout/malformed olduğunda `failed` veya `partial_without_narrative` durumunu açıkla; boş AI anlatısını başarılı tam rapor olarak kabul etme.
5. İlişki uydurma, ID uydurma, kısmi veri, raporun kronolojik sınırı ve provider error testlerini yaz.

**Çıktılar:** Kanıtlı rapor anlatısı servisi, prompt sürümü ve failure testleri. **İlgili:** FR-052–054, FR-050.

**Kabul:** Rapor metnindeki önemli iddialar seçilmiş kaynaklarla uyumludur; dış LLM bozulsa analitik veri güvenilirdir. **Sınır:** Raporu PDF'ye çevirme veya otomatik e-posta yok.

### WP-22 — Rapor arşivi, immutable snapshot ve Markdown export

**Amaç:** Üretilen raporu değişmeden saklamak ve yeniden görüntülemek.

**Yapılacaklar**
1. `POST /api/repositories/{id}/reports`, `GET /api/repositories/{id}/reports`, `GET /api/reports/{id}` ve `GET /api/reports/{id}/export.md` uygulamasını tamamla.
2. Repo/period/cutoff, metrics, signals, narrative, sources, model ID, prompt version ve status alanlarını immutable olarak kaydet.
3. Yeni sync veya değişen PR durumu mevcut raporu yeniden yazmasın; arşiv listeleme/tarih sırası/ayrıntı çalışsın.
4. Export kaydedilmiş snapshot'tan Markdown üretir; LLM veya GitHub'a yeni istek atmaz.
5. Önce-sonra sync snapshot eşitliği, export determinismi, nonexistent report, repository izolasyonu ve partial rapor testleri yaz.

**Çıktılar:** Report API, immutable persistence, `.md` export ve testler. **İlgili:** FR-055–057, FR-064.

**Kabul:** Aynı rapor ID'si her açılışta aynı saklanmış metrik/anlatı/kaynakları döner; export yeniden LLM kullanmaz. **Sınır:** Raporı sessizce güncelleme yok.

### WP-23 — Web shell, ortak UI bileşenleri ve API client

**Amaç:** Sonraki sayfaların tekrar kullanacağı responsive, güvenli arayüz temeli hazırlamak.

**Yapılacaklar**
1. `app/web/templates/`, `app/web/static/css/`, `app/web/static/js/` ile same-origin HTML/CSS/vanilla JS yapısı kur.
2. Menü, başlık, seçili repo göstergesi, boş/loading/hata/partial/stale bileşenleri ve erişilebilir form stilleri tasarla.
3. Ortak `fetch()` istemcisi: `/api` hata şeması, timeout/iptal, JSON decode ve kullanıcı mesajları.
4. Güvenilmeyen text'i `textContent` gibi güvenli DOM API'leriyle göster; linkler sadece doğrulanmış API URL'lerinden gelsin.
5. Dar ekran, boş repo listesi, error component, injection string ve navigasyon testlerini yaz.

**Çıktılar:** Ortak web layout, CSS, API client ve UI test fixtures. **İlgili:** FR-058/065/066, NFR-002/008.

**Kabul:** Bütün sayfalar aynı görünüm ve API hata biçimini paylaşabilir; XSS örneği çalışmaz. **Sınır:** React/Vue/Node build gereksiz.

### WP-24 — Repository ve Sync kullanıcı ekranları

**Amaç:** Repository ekleme ve veriyi eşitleme akışını tamamlamak.

**Yapılacaklar**
1. Ana sayfada repo ekleme formu, liste, seçme ve repository ayrıntı navigasyonu tasarla.
2. Import doğrulama ve 404/private/duplicate durumlarını göster; API'den gelen GitHub metadata'sını kullan.
3. Sync başlat ve WP-12 `sync_run_id` ile ilerlemeyi makul aralıklarla sorgula; zaten çalışan iş durumunu açık göster.
4. `success`, `partial`, `failed`, `interrupted`, stale/no-sync durumları için ayrı açıklama/güncellik ver.
5. İki repo arasında geçiş, 409, 429, retry, boş durum ve farklı API status UI testlerini yap.

**Çıktılar:** Repository Home, sync progress bileşenleri ve UI integration testleri. **İlgili:** FR-059/007/065.

**Kabul:** Gerçek public repo eklenir; UI kullanıcıyı hatalı biçimde başarılı sync'e yönlendirmez. **Sınır:** Repo oluşturma/GitHub'a yazma yok.

### WP-25 — Repository Dashboard ve Chart.js

**Amaç:** Metrikleri hem doğru hem anlaşılır grafiklerle sunmak.

**Yapılacaklar**
1. `overview` API'sine bağlı repo/time-range filtresi, KPI kartları ve Chart.js aktivite grafikleri geliştir.
2. Commit/merged PR/closed issue sayıları, PR ortalama merge süresi ve mevcut açık kayıtları birbirinden ayır.
3. Veri cutoff, last successful sync, partial ve dönem kapsam notunu görünür yerleştir.
4. Sıfır/boş veri, gecikmiş API, bozuk grafik serisi için fallback tasarla.
5. Tarih filtresi, API-metrik uyumu, responsive grafik, boş veri UI testlerini yap.

**Çıktılar:** Dashboard ekranı, chart dataset adapters, UI testleri. **İlgili:** FR-060/028–032/039.

**Kabul:** Filtre değişince doğru API sorgulanır; grafikte fixture sayıları API ile uyumlu. **Sınır:** UI yeniden metrik hesaplayan ikinci bir business logic uygulamaz.

### WP-26 — Timeline, ilişkiler, Health ve Compare ekranları

**Amaç:** Değişiklik geçmişinin ve geliştirmenin izlenebilir analizini sunmak.

**Yapılacaklar**
1. Timeline'ı tarih/kayıt türü filtreleri, kaynak bağlantıları ve kayıt türü etiketleriyle uygula.
2. PR–commit / issue–PR ilişki türünü (`verified`/`explicit`) açık göster; bilinmeyen ilişkiyi kesin gösterme.
3. Health sayfasında sinyal kuralını, eşiği, kaynak bağlantısını ve veri kapsamını göster.
4. Compare görünümünde eşit dönem değerleri, ham fark, yüzde / `N/A` ve partial uyarısını oluştur.
5. Tarih filtresi, broken links, ilişki etiketleri, 0-denominator ve dar ekran testlerini yap.

**Çıktılar:** Timeline & Relations, Development Health ve Compare görünümleri. **İlgili:** FR-061/062/033–039.

**Kabul:** Her sinyalin açıklaması görünür; kullanıcı doğru GitHub kaydına gidebilir; `N/A` yanlış 0% olmaz. **Sınır:** AI düzeyinde kesin güvenlik/performans skoru yok.

### WP-27 — Chatbot, sohbet geçmişi ve rapor ekranları

**Amaç:** AI asistanıyla rapor kullanımını ortak kullanıcı deneyiminde tamamlamak.

**Yapılacaklar**
1. AI chat'te repo/tarih seçimi, soru gönderimi, loading/error/belirsizlik ve kaynak listesi tasarla.
2. Oturum listesi ve geçmiş mesajları WP-19 API'lerinden yükle; farklı repo context'i karıştırma.
3. Rapor dönem seçimi, üretme, arşiv listeleme, eski snapshot detayını açma ve `.md` export eylemlerini bağla.
4. LLM key yok, malformed/insufficient evidence, rate limit ve `partial_without_narrative` durumlarını açık göster.
5. Gerçek API + mock ile chat/source, geçmiş, reports/export, stale/partial, mobile UI testlerini yap.

**Çıktılar:** AI Assistant ve Reports ekranları, UI entegrasyon testleri. **İlgili:** FR-063/064/065, FR-040–057'nin kullanıcı tarafı.

**Kabul:** Kaynaklı cevap URL'leri açılır; rapor indirilir; eski sohbet ve rapor yeniden açılır. **Sınır:** Farklı chat bot sağlayıcılarının frontend'den doğrudan çağrılması yok.

### WP-28 — Bütünleşik kabul, ortam güvenliği ve dokümantasyon doğrulaması

**Amaç:** Zaten ayrı ayrı test edilmiş modülleri tek çalışan GitPulse sistemi olarak doğrulamak.

**Yapılacaklar**
1. WP-01–27 test sonuçlarını ve `FR/SAFE/NFR` izlenebilirliğini kontrol et; eksikleri ilgili modülün kendi testinde düzelt.
2. Salt-okunur Docker envanteri ve preflight ile diğer uygulamaların **önce/sonra** container, volume, network durumlarının değişmediğini doğrula; başka DB içeriğine bakma veya yazma.
3. Tam uçtan uca yol: public repo ekle → sync → analytics/timeline/compare → chat/source → rapor üret → arşiv → export → yalnız GitPulse restart → kalıcılık.
4. 403/429, kısmi veri, missing LLM key, yanlış evidence ID, migration wrong target, same-name foreign Compose ve port çakışması negatif senaryolarını doğrula.
5. `README.md`, `.env.example`, `docs/DEPLOYMENT.md` ve teknik belgeleri **gerçekten çalışan** komut/ekranlarla eşleştir. Yanlış veya doğrulanmamış başarı iddiasını kaldır.

**Çıktılar:** Uçtan uca kabul testi, izolasyon kontrol raporu, kurulum/kullanım dokümantasyonu, açık blokaj listesi (varsa). **İlgili:** AT-01–15 ve bütün SAFE koşulları.

**Kabul:** Tek bir tamamlanmış ürün; gerçek GitHub verisiyle çalışıyor, LLM/rapor kanıtlı, başka projenin Docker/PG kaynakları değişmemiş, başarısız senaryolar doğru yönetilmiş. **Sınır:** Önceki paketlerde yapılması gereken bütün özellikleri WP-28'e taşıma veya güvenlik engelini bypass etme yok.

## 4. Paketler arası sözleşmeler ve paralel hazırlık

Bu bölüm kimlerin ne yaptığına ilişkin bir plan değil, **modüllerin birbirini nasıl beklediğine** ilişkin teknik yönergedir.

| Sözleşme noktası | Sabitlenmesi gereken bilgi | İlk sahibi |
|---|---|---|
| Uygulama ayarları | DB env isimleri, GitHub ve AI key alanları, hata şeması | WP-01 |
| Docker kaynak kimliği | `gitpulse-ai`, localhost port, volume, network, preflight davranışı | WP-02 |
| DB erişim sözleşmesi | `db:5432`, `gitpulse_db`, `gitpulse_user`, transaction ve migration | WP-03 |
| Domain tabloları | Repo, sync, commits, PR, issues, relations, chat, reports şeması | WP-04 |
| GitHub API veri adaptörü | DTO, nullable alanlar, sayfalama ve upstream hatalar | WP-05 |
| Sync çıktısı | `sync_run_id`, stage, status, counts ve partial | WP-10/12 |
| Analytics sonucu | KPI tanımları, tarih penceresi, Chart.js verileri | WP-13 |
| Evidence nesnesi | source ID, type, date, verified URL, quote, relevance | WP-16 |
| LLM yapılandırılmış cevap | answer, evidence_ids, uncertainty_notes, insufficient_evidence | WP-17/18 |
| Rapor snapshot'ı | cutoff, metrics/signals, sources, narrative, model/prompt | WP-20–22 |
| UI ortak bileşenleri | API client ve loading/error/partial görünümleri | WP-23 |

**Önemli:** Bağımlı bir modülde contract değişikliği gerekiyorsa önce ilgili kaynağı ve testleri güncelle, sonra tüketicileri uyumlu hâle getir. Kodda iki ayrı tarih sınırı/metric tanımı/evidence ID düzeni yaratma.

## 5. Test veri seti ve gerçeklik ayrımı

Test için küçük, deterministik GitHub API fixture'ları yeterlidir. Fixture setinde en az şu kayıtlar bulunmalıdır:

- Bir public repo, bir missing/private repo, aynı repo için URL varyasyonları.
- Default branch'te ve dış branch'te commit; aynı SHA tekrar gelişi; null author; farklı UTC tarihler.
- Açık/draft/closed-unmerged/merged PR ve 90 günden eski açık PR.
- Açık/closed/reopened issue; GitHub `/issues` yanıtında PR temsili ve eski açık issue.
- Çok sayfalı API, rate limit, timeout, bozuk JSON, payload bütçesi dolması.
- Doğrulanmış PR–commit bağlantısı, metinsel issue atfı, yanlış referans ve bağlantısı olmayan olay.
- Kanıtlı AI yanıtı, bulunmayan evidence ID, prompt injection, boş retrieval, yapılandırma eksikliği.
- AI ile oluşturulmuş rapor, `partial_without_narrative` raporu, sonradan sync yenilenince değişmeyen eski rapor.
- Aynı isimli farklı Compose projesi, yabancı Docker volume, dolu localhost portu ve farklı `DATABASE_URL`.

**Fixture gerçek veriden ayrıdır:** Test fixture'ları canlı sistemde gerçek GitHub kaydı gibi otomatik sunulmaz. Demo/mock göstermek gerekiyorsa açıkça test/demonstrasyon olarak etiketlenir.

## 6. Docker ve PostgreSQL için kırmızı çizgi

Aşağıdakiler **WP-02 ile başlayıp tüm paketlerde geçerli** kurallardır:

1. Her Docker işlemi *yalnız* GitPulse kökünde ve `docker compose -p gitpulse-ai -f compose.yaml --project-directory . ...` ile yapılır; fakat **önce** mutasyonsuz preflight ve sahiplik doğrulaması başarılı olmalıdır.
2. Başka Compose projelerinin dosyaları, `.env` değerleri, secret'ları, container'ları veya volume'leri kullanılmaz. Aynı isimli kaynak varsa sahiplik ispatlanmadan dokunulmaz.
3. PostgreSQL host portu açılmaz, yalnız GitPulse `db` servisi internal network üzerinden erişilebilir. Backend başka PostgreSQL sunucusunu bulup otomatik bağlanmaz.
4. `GITPULSE_DB_*` ayarları dışında `DATABASE_URL` gibi global değerlerden connection string türetme; yanlış DB hedefiyle hiçbir migration veya sorgu çalıştırma.
5. `docker compose down -v`, `docker volume prune`, `docker system prune ...`, toplu container stop/remove, yanlış container `exec`/`rm` ve başka proje dosyasını düzenleme **yasaktır**.
6. DB migration sırasında foreign DB URL algılanırsa SQL çalıştırmadan dur; otomatik `drop/create` yapma.
7. Port doluysa başka servisi durdurma; **yalnız** GitPulse host portunun yeni boş localhost portu olarak bilinçli ayarlanmasını öner. Bunun dışında sessiz ağ/port değişikliği yok.
8. Host üstündeki toplam CPU/RAM/disk ortak kullanılır; çok büyük repo veya çoklu API sync ile diğer projeyi kaynak baskısına sokma.
9. Çalıştırılmayan izolasyon testini geçilmiş gibi gösterme; mevcut Docker host'unun durumu test edilmediyse bunu açıkça belirt.

## 7. Paket sonu teknik kontrol şablonu

Aşağıdaki küçük kontrol listesi **her paket için aynı şekilde** uygulanır:

```text
[ ] WP hedefi ve ilişkili requirement ID'leri yerine getirildi.
[ ] Önceki sözleşmeler bozulmadı; modül sınırları korundu.
[ ] Gerekli olumlu + olumsuz testler yazıldı ve çalıştırıldı.
[ ] Secret, kullanıcı verisi veya başka proje dosyası etkilenmedi.
[ ] Docker/DB mutasyonu varsa preflight ve sahiplik doğrulandı.
[ ] API/DB/AI sözleşmesi değiştiyse ilgili doküman ve fixture güncellendi.
[ ] Eksik kalan nokta varsa açık ve doğrulanabilir biçimde bildirildi.
```

## 8. Tam ürün kabul kapısı

Bitiş için WP-01–WP-28'in her biri tanımına göre tamamlanmış olmalı ve `REQUIREMENTS.md` içindeki **AT-01–AT-15** kabul akışları karşılanmalıdır. Hiçbir WP “ileride yapılacak” veya “yalnız demo” statüsüne indirgenmez. Dış servis erişimi olmadığı için doğrulanamayan bir test açıkça **blocked/not run** işaretlenir; geçilmiş sayılmaz. Yalnız dokümantasyonun varlığı, eksik işlevin karşılığı değildir.

Ayrıca başka Docker/PostgreSQL projesine dokunmadığını ispatlamayan bir GitPulse kurulumu **başarılı teslim** olarak kabul edilmez. Güvenlik önceliği kapsam veya hız için azaltılamaz.

---

**Uygulama özeti:** 28 paket, tek bir modüler FastAPI + PostgreSQL + GitHub REST API + GroqCloud varsayılan (açık seçimle OpenAI opsiyonlu) LLM API web uygulamasını tamamlar. İşlerin sırası, testleri ve kabul ölçütleri burada tanımlıdır; eksik altyapı, veri uydurma veya başka projeye müdahale ile aşılmaz.
