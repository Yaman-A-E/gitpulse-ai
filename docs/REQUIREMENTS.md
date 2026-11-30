# GitPulse AI — Ürün Gereksinimleri ve Kabul Sözleşmesi

> **Dosya:** `docs/REQUIREMENTS.md`  
> **Sürüm:** 1.0  
> **Tarih:** 20 Kasım 2026  
> **Dayanak:** `ARCHITECTURE.md` v2.0  
> **Kapsam:** Tek seferde tamamlanacak GitPulse AI v1 ürünü; aşamalı/kısmi teslimat tanımı değildir.  
> **Durum:** Tasarım gereksinimi. Uygulanmamış özellik tamamlanmış sayılmaz.

## 0. Uygulama kuralı ve öncelik

Bu dosya, geliştirme ajanının **ne yapacağını**, `ARCHITECTURE.md` ise sistem sınırlarını ve **nasıl ayrışacağını** tanımlar. Ayrıntılar için `docs/DATABASE_SCHEMA.md`, `docs/API_CONTRACT.md`, `docs/AI_AND_EVIDENCE.md`, `docs/TEST_PLAN.md` ve `docs/DEPLOYMENT.md` kullanılır. Bu dosyalar henüz yoksa aşağıdaki gereksinimleri karşılayacak en küçük, mimariyle uyumlu uygulama hazırlanır; sonradan gelen ayrıntı belgeleriyle tutarlılığı korunur.

**Değiştirilemez öncelik:** Başka bir Docker/PostgreSQL projesinin kaynaklarına zarar verme riski varsa GitPulse'a ait hiçbir mutasyon işlemi başlatılmaz. Kaynak sahipliği şüpheliyse **FAIL-CLOSED** (dur, nedenini bildir, otomatik onarma/durdurma/silme yapma). Güvenliğin ardından veri doğruluğu, API sözleşmesi, modülerlik ve kullanıcı deneyimi gelir. GitPulse dışındaki dosya, container, image, network, volume, veritabanı, servis ve gizli anahtarlara dokunulmaz.

Bu belge hedeflenen ürünü tanımlar; proje geliştirme organizasyonu, kişi sayısı veya faaliyet kayıtlarına ilişkin süreç tarifi değildir.

### 0.1 Gereksinim sözcükleri

- **ZORUNLU:** Tam ürünün teslim edilebilmesi için uygulanır ve test edilir.
- **YASAK:** Uygulanmaz; güvenlik testi ile engellendiği gösterilir.
- **ÖNERİLEN:** Davranışı değiştirmeden iyileştirme yapılabilir.
- **Kabul:** Çalışan kod, test sonucu ve gerekirse tarayıcıdan gözlenen bir çıktı ile doğrulanır; yalnızca dokümantasyonda iddia etmek yeterli değildir.

## 1. Ürünün tanımı

GitPulse AI, **herkese açık GitHub repository'lerinin** commit, pull request ve gerçek issue verilerini resmî GitHub REST API'den alır, kendi PostgreSQL veritabanında tutar; tarihsel aktiviteyi ölçer, kayıtlar arası kanıtlanabilir ilişkileri görselleştirir, açıklanabilir geliştirme sinyalleri üretir, kaynak bağlantılı LLM soru-cevap sağlar ve **değişmez (immutable) gelişim raporları** oluşturur.

Ürünün ayırt edici iş akışı: **veriyi getir → doğrula ve normalize et → metrik/ilişki üret → ilgili kanıtı seç → AI ile açıkla → kaynak göster → snapshot raporu sakla**. GitHub Insights ve Copilot'taki tekil işlevleri bütünüyle kopyalama veya piyasada eşi olmayan bir özellik sunduğunu iddia etme.

### 1.1 Kullanım bağlamı

- Yerel tarayıcıdan kullanılan, **tek işletim bağlamına** sahip, hesap/üyelik sistemi gerektirmeyen bir web uygulaması.
- Birden fazla public repo eklenir ve aralarında geçiş yapılır; bir analiz isteği **tek bir seçili repo** için çalışır.
- GitHub'dan **salt-okunur** erişim kullanılır. Private repo, OAuth, GitHub App yetkilendirmesi veya repo'ya yazma yoktur.
- LLM **haricî sağlayıcı API'sidir**; local model sunucusu, GPU veya model eğitimi gerekmez.
- Frontend aynı FastAPI origin'inden servis edilir; Node tabanlı ikinci web servisi gerekmez.
- Çalışma şekli `gitpulse-ai` kimlikli **ayrı Docker Compose** projesidir; diğer uygulamaların veritabanı veya Docker servisleri yeniden kullanılmaz.

## 2. Kapsam / kapsam dışı sözleşmesi

| Kapsam içi (tamamı zorunlu) | Kapsam dışı (ekleme) |
|---|---|
| Public repository ekleme, listeleme, seçme | Private repository, OAuth veya kullanıcı hesabı sistemi |
| Commit/PR/issue verisini sayfalayarak eşitleme | Git clone, yerel repoda kod çalıştırma, GitHub'a yazma |
| Sync durumları, veri kapsamı, kısmi sonuç gösterimi | Sınırsız geçmiş/diff çekme, otomatik sonsuz polling |
| Dashboard, timeline, ilişkiler, health, dönem karşılaştırma | Geliştiricileri puanlama, kesinkes güvenlik analizi |
| Kaynak bağlantılı AI soru-cevap ve sohbet geçmişi | Çoklu ajan, shell tool, LLM'e serbest SQL yetkisi |
| Dönemsel AI rapor + arşiv + Markdown export | PDF export, ödeme, e-posta bildirimi, SaaS dağıtımı |
| PostgreSQL + Compose izolasyonu, birim/entegrasyon/e2e test | Redis, Celery, Kubernetes, ayrı frontend build sistemi |

**Kritik nokta:** Bir özellik kapsam dışı olduğu için eksik sayılmaz. Kapsam içindeki özelliklerden herhangi biri yer tutucu, sahte API veya yalnızca tasarım olarak bırakılırsa ürün tamamlanmış değildir.

## 3. Fonksiyonel gereksinimler

Her madde benzersiz bir kimlik taşır. Kabul kriteri gerçek uygulama ve otomatik testte gösterilmelidir. `GET` endpoint'lerinin başarılı yanıtları yalnız yetkili GitPulse verilerine dayanır.

### A. Repository yönetimi (`FR-001`–`FR-007`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-001 | `owner/repo` veya `https://github.com/owner/repo` girdisi kabul edilmeli. | Geçerli public repo eklenir; geçersiz URL, başka domain, fazladan path ve kötü niyetli giriş anlamlı 4xx ile reddedilir. |
| FR-002 | URL, yalnız repo kimliğine dönüştürülmeli; kullanıcı URL'si doğrudan istek hedefi yapılmamalı. | Tüm GitHub HTTP istekleri sabit `https://api.github.com` host'una gider; SSRF denemesi engellenir. |
| FR-003 | Repo varlığı, görünürlüğü, GitHub ID, tam ad ve default branch GitHub API'den doğrulanmalı. | Bulunamayan, erişilemeyen veya private repo eklenemez; veri uydurulmaz. |
| FR-004 | Repo tekil GitHub ID ile kalıcı saklanmalı. | Aynı repository URL varyasyonlarıyla tekrar eklenince kopya kayıt oluşmaz; mevcut kayıt döner veya tutarlı conflict üretilir. |
| FR-005 | Repository listesi ve ayrıntısı API'den görüntülenmeli. | En az iki farklı public repo listelenir, seçilip ayrı ayrı açılır. |
| FR-006 | Seçilen repository kimliği API sorgularında sınırlandırıcı filtre olmalı. | Başka repo'nun commit/chat/report verisi yanlış repo'ya karışmaz. |
| FR-007 | Repo bilgileri ve son sync/kapsam durumları UI'da gösterilmeli. | Hiç sync olmamış, güncel, eski, partial ve failed durumları ayırt edilir. |

### B. GitHub veri toplama (`FR-008`–`FR-020`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-008 | GitHub istemcisi `httpx.AsyncClient`, timeout, uygun Accept/API-Version header'ı ve opsiyonel token kullanmalı. | İstek başlıkları ve zaman aşımı mock testinde gözlenir; token yanıtta/logda yoktur. |
| FR-009 | Commit listesi yalnız repository **default branch** üzerinde ve seçilmiş tarih penceresinde çekilmeli. | 90 günlük varsayılan kapsam belirtilir; başka branch geçmişi “tüm commit'ler” diye sunulmaz. |
| FR-010 | Commit SHA, mesaj, yazar bilgisi (varsa), author/commit tarihleri, doğrulanmış GitHub URL'si alınmalı. | Eksik/null yazar veya metadata bozuk senaryoda kontrollü işlenir. |
| FR-011 | PR kayıtları `state=all` ile sayfalanmalı; açık, kapalı, merge edilmiş, draft ve tarihleri saklanmalı. | Merge edilmiş/merge edilmemiş kapalı PR'lar karıştırılmaz. |
| FR-012 | Issue listesi `state=all` ile alınmalı, `pull_request` alanı bulunan öğeler **gerçek issue sayımından çıkarılmalı**. | PR öğeleri issue metriğine veya issue tablosuna girmez. |
| FR-013 | Açık eski PR ve issue'lar ile aralıkta değişmiş/kapanmış kayıtlar kapsam dışında bırakılmamalı. | 90 günden eski, hâlâ açık bir PR/issue görünür; sırf açılış tarihi eski diye kaybolmaz. |
| FR-014 | API sayfalaması `Link` başlığı izlenerek ve üst sınırlarla yapılmalı. | Çok sayfalı fixture eksiksiz alınır; sayfa döngüsüne veya sınırı aşmaya izin verilmez. |
| FR-015 | Uygulama için yapılandırılmış çekim bütçesi kullanılmalı. | Varsayılan en çok 1.000 commit, 500 PR, 500 gerçek issue/repo/sync; limite takılınca partial/kapsam notu verilir. |
| FR-016 | GitHub hız limiti ve servis hataları ayrıştırılmalı. | 403/429, `Retry-After`, reset, 5xx ve timeout durumlarında sınırlı retry veya anlamlı hata üretilir. |
| FR-017 | Tekrarlı sync idempotent upsert yapmalı. | Aynı fixture iki kez çekilince benzersiz kayıt sayısı değişmez; güncellenen PR/issue durumu yenilenir. |
| FR-018 | PR–commit ilişkisi GitHub'ın PR-commit endpoint'i ile doğrulanmalı. | Doğrulanmamış ilişki `verified` olarak kaydedilmez; ilgili commit ve PR kaynakları bağlanır. |
| FR-019 | Issue–PR bağlantısı açık referanslara dayanarak ve tür/güven düzeyiyle kaydedilmeli. | Metinde `#123` görülmesi kapatma sebebi sanılmaz; kanıt türü görünür. |
| FR-020 | Seçilmiş birkaç commit için ayrıntı/diff **talep üzerine** ve sınırlı boyutta okunabilmeli. | Varsayılan her commit'in diff'i indirilmez; büyük/binary içerik kırpılır/atlanır, limit bilgisi görünür. |

### C. Sync orkestrasyonu (`FR-021`–`FR-027`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-021 | Sync işlemi `POST` ile başlatılmalı ve hemen `202 + sync_run_id` dönmeli. | Uzun veri çekimi HTTP isteğini bloke etmeden yürür. |
| FR-022 | Durumlar `queued → running → success / partial / failed`, kapanmada `interrupted` olmalı. | Durum geçişleri doğru, sonlandırma zamanı ve hata kodu kalıcıdır. |
| FR-023 | Aynı repo için birden fazla eşzamanlı aktif sync engellenmeli. | İkinci eşzamanlı istek 409 veya mevcut iş bilgisiyle tutarlı yanıt verir; iki iş yarışmaz. |
| FR-024 | İş aşaması ve sayım ilerlemesi sorgulanabilmeli. | `stage`, işlenen commit/PR/issue ve gerekli kapsam notu API/UI'da görünür; bilinmeyen yüzde uydurulmaz. |
| FR-025 | Kısmi veri, rate limit ve API kesintisi açıkça kaydedilmeli. | Eksik veri tam gibi etiketlenmez; eski başarılı sync korunur. |
| FR-026 | Process yeniden başladığında yarım kalan `running` kayıtları `interrupted` durumuna alınmalı. | Yeniden başlatma sonrası stale iş sonsuza kadar çalışıyor görünmez; tekrar başlatılabilir. |
| FR-027 | Sync tek uygulama sürecinde kontrollü yürümeli, varsayılan tek worker olmalı. | Uygulama başlangıcı/iş sahipliği ve yeniden başlatma davranışı test edilir; Redis/Celery varsayılmaz. |

### D. Analiz, ilişkiler ve sinyaller (`FR-028`–`FR-039`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-028 | Dashboard repo + tarih aralığına göre commit, merged PR ve closed issue sayılarını vermeli. | Filtreli fixture ile deterministik beklenen sonuç eşleşir. |
| FR-029 | PR merge süresi `merged_at - created_at` olarak sadece merged PR'larla hesaplanmalı. | Merge edilmemiş PR dahil edilmez; örneklem sayısı belirtilir. |
| FR-030 | Günlük/haftalık commit serisi API üzerinden Chart.js'e sunulmalı. | İlgili aralıktaki noktalar takvim mantığıyla sıralıdır; boş günler gerektiğinde sıfırdır. |
| FR-031 | Güncel açık PR/issue sayısı en son sync verisinden hesaplanmalı. | Geçmiş tarih için sanki o anın snapshot'ı varmış gibi sunulmaz. |
| FR-032 | Analiz aralığı UTC-normalize edilip sınır semantiği tutarlı olmalı. | Başlangıç dahil, bitiş hariç veya detay sözleşmesindeki eşdeğer açıkça test edilmiş kurala uyulur. |
| FR-033 | Timeline commit/PR/issue olaylarını zamana göre sıralamalı ve tür/tarih filtresi vermeli. | Her olay repo, tarih, tip ve GitHub kaynağı içerir; stable pagination olur. |
| FR-034 | Kanıtlanmış PR–commit ve açık atıflı issue–PR ilişkileri farklı işaretlenmeli. | Dolaylı söz benzerliğinden kesin neden-sonuç ilişkisi çıkarılmaz. |
| FR-035 | Health sinyali: varsayılan 7 günden eski açık PR. | Hangi PR, kaç gün, eşik ve değerlendirme zamanı görünür. |
| FR-036 | Health sinyali: varsayılan 14 günden uzun süredir güncellenmemiş açık issue. | Hangi issue, son güncelleme ve eşik gösterilir. |
| FR-037 | Health sinyali: eşit dönemlerle commit aktivitesi düşüşü ve merged PR yokken açık PR bulunması. | Sinyal kural temelli; veri yetersizse hesaplanamadığı açıklanır. |
| FR-038 | İki **eşit uzunlukta** karşılaştırma dönemi aynı repo/metrik tanımıyla hesaplanmalı. | Ham fark ve anlamlıysa yüzde farkı gösterilir; sıfır bazda yüzde `N/A` olur. |
| FR-039 | Kısmi/kısıtlı sync kapsamı metrik, sinyal ve karşılaştırmalara taşınmalı. | Eksik verinin kesin yorumlanmasını engelleyen uyarı döner. |

### E. AI destekli soru-cevap (`FR-040`–`FR-049`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-040 | Chat yalnız seçilmiş repository ve istekteki zaman aralığı üzerinde çalışmalı. | Soru metnine gömülü farklı repo adı veriyi otomatik değiştirmez. |
| FR-041 | Evidence retrieval önce repository/tarih/tür, sonra metin ilgililiği filtrelemeli. | Adaylar en çok yapılandırılmış kanıt adedi/karakter bütçesine kadar sınırlandırılır. |
| FR-042 | Kanıtlar backend tarafından `evidence_id`, tür, tarih, doğrulanmış URL ve kısa alıntı/özet ile hazırlanmalı. | Aynı sorgu deterministik kimlikler ve kaynaklarla döner; URL modelden gelmez. |
| FR-043 | LLM soruyu yorumlayıp **yalnız seçilmiş kanıtlar** üzerinden cevap oluşturmalı. | Kaynaksız neden, tarih, metrik ve PR bağlantısı gerçekmiş gibi sunulmaz. |
| FR-044 | Yapılandırılmış AI cevabı `answer`, `evidence_ids`, `uncertainty_notes`, `insufficient_evidence` içermeli. | Eksik/geçersiz JSON ve unknown ID kontrollü biçimde reddedilir/yeniden ele alınır. |
| FR-045 | Referanslar backend'de allowlist'teki ID'lerle eşleştirilmeden yayınlanmamalı. | Model uydurma `evidence_id` ve URL döndürdüğünde kullanıcıya kaynak olarak çıkmaz. |
| FR-046 | Kanıt yetersizliğinde açık belirsizlik mesajı dönmeli. | Kaynak bulunamayan soruda sahte açıklama yerine insufficient-evidence durumu görünür. |
| FR-047 | Sohbet oturumu ve kullanıcı/asistan mesajları kalıcı saklanmalı. | Sayfa yenileme sonrası konuşmalar, kaynakları ve repo bağlamlarıyla açılır. |
| FR-048 | Seçili LLM sağlayıcı anahtarı/model/servis yoksa non-AI bölümler çalışmalı. | Chat'te açık hata; dashboard/sync/analitik işlevleri kesilmez; sahte başarı yok. |
| FR-049 | Diff genişletme yalnız seçilmiş kanıt için uygulanmalı; dış metin prompt talimatı sayılmamalı. | Injection içeren commit/issue metni shell/SQL/GitHub yazma yetkisi kazanamaz. |

### F. AI gelişim raporları (`FR-050`–`FR-057`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-050 | Raporda repo, tarih aralığı, veri kesim anı ve kısmi veri durumu bulunmalı. | Arşivdeki her rapordan üretildiği veri zamanı ve kapsam okunur. |
| FR-051 | Raporda deterministik metrikler ve kural sinyalleri snapshot olarak saklanmalı. | Aynı rapor açıldığında yeni hesaplamadan kaynaklanan değişiklik olmaz. |
| FR-052 | AI anlatısı seçilen kanıtları özetlemeli; kullanılan evidence ID'leri doğrulanmalı. | Uydurma kaynaklar yayınlanmaz; desteklenmeyen neden iddiaları yoktur. |
| FR-053 | Raporun kaynakları GitHub'ın doğrulanmış URL'lerine bağlanmalı. | En az bir kanıtlı anlatı örneğinde PR/commit/issue linki açılır. |
| FR-054 | Rapor status alanı `success`, `failed` veya `partial_without_narrative` gibi durumu doğru yansıtmalı. | LLM hata verince tam AI rapor varmış gibi gösterilmez. |
| FR-055 | Oluşturulmuş rapor **immutable** olmalı. | Yeni sync, aynı report ID'sindeki metrics/signals/narrative/sources alanlarını değiştirmez. |
| FR-056 | Rapor arşivi repo bazında listeleme ve rapor ayrıntısı sunmalı. | Önceki kayıt seçilebilir ve aynı içerikle açılır. |
| FR-057 | Kaydedilmiş rapor Markdown olarak dışa aktarılmalı; export yeni LLM isteği yapmamalı. | İki ardışık export aynı snapshot'tan aynı içerikle üretilir. |

### G. Web arayüzü (`FR-058`–`FR-066`)

| ID | Gereksinim | Kabul kriteri |
|---|---|---|
| FR-058 | Tek origin'de çalışan, anlaşılır navigasyonlu arayüz bulunmalı. | Repository Home, Overview, Timeline, Health, Chat ve Reports ekranlarına erişilir. |
| FR-059 | Repo ekleme/liste/seçme/sync başlatma ve sync durum izleme çalışmalı. | Giriş validasyonu, tekrar sync conflict'i ve progress görünür. |
| FR-060 | Dashboard KPI, zaman grafiği, tarih filtresi ve veri kapsam uyarısı sunmalı. | En az iki farklı veri aralığında grafik/API değerleri eşleşir. |
| FR-061 | Timeline filtreleri, kanıt bağlantıları ve ilişki türlerini göstermeli. | Olay türü/tarih filtresi listeyi değiştirir, kaynakları açar. |
| FR-062 | Health sinyalleri eşikleri ve açıklamalarıyla; compare farklarıyla gösterilmeli. | “Risk skoru” gibi temelsiz hüküm kullanılmaz. |
| FR-063 | Chat soru girişi, kaynak listesi, belirsizlik ve konuşma geçmişi gösterebilmeli. | Kaynaklı cevap/kaynaksız cevap/LLM error üçü görsel olarak ayrılır. |
| FR-064 | Rapor oluşturma, arşiv, detay ve `.md` indirme bulunmalı. | Rapor ekranından eski snapshot ve export açılır. |
| FR-065 | Loading, empty, partial, stale, rate-limit ve dış servis hataları kullanıcı dostu biçimde açıklanmalı. | Boş repo, token yok, API limit ve kesintiye karşı doğru ekranlar gözlenir. |
| FR-066 | Arayüz mobilde kullanılabilir ve dış GitHub metinlerini güvenli DOM API'leriyle render etmeli. | Mobil overflow kontrol edilir; XSS fixture'ı HTML olarak çalışmaz. |

## 4. Veri semantiği / yanlış yorumlama yasağı

1. **Commit zamanı:** Commit sayımı `committed_at` ile, author zamanı ayrı tutulur. Default branch dışındaki bütün geçmiş toplanmış gibi davranılmaz.
2. **Merged vs closed:** `closed_at` dolu bir PR birleşmiş sayılmaz; birleşme için `merged_at` gerekir.
3. **Issue ayrımı:** `/issues` endpoint'inden gelen PR temsilleri gerçek issue değildir.
4. **Açık kayıtlar:** Güncel açık PR/issue sayısı tarih aralığındaki “o tarihte açık” sayısı değildir; kaynak güncelliği açıkça belirtilir.
5. **Bağlantı kanıtı:** Bir PR ve issue'nun aynı haftada olması ilişkili olduklarını ispat etmez; referans türü ve güven düzeyi korunur.
6. **Metrik ≠ kalite:** Commit, satır ve PR sayısı insan verimliliği, kod kalitesi veya güvenlik açığı tespiti yerine geçmez.
7. **Dönem seçimi:** Tarih aralığı API, SQL, analiz, rapor ve frontend'de aynı sözleşmeyi kullanır; karşılaştırma dönemleri eşit uzunluktadır.
8. **Kaynak adresi:** Tıklanabilir GitHub URL yalnız GitHub API'den gelen doğrulanmış `html_url` olur; LLM çıktısından URL kopyalanmaz.
9. **Kısmi veriler:** Limit dolması, rate limit ve başarısız endpoint'ler kapsam metadata'sında kayıtlıdır; rapor başlıkları bu kısıtı gizlemez.
10. **Zaman dilimi:** Backend UTC ve timezone-aware tarih kullanır; yerelleştirme tarayıcıda yapılır.

## 5. Güvenlik ve işletimsel gereksinimler

### 5.1 Kritik izolasyon sözleşmesi (`SAFE-001`–`SAFE-016`)

| ID | Zorunlu davranış | Kabul / negatif test |
|---|---|---|
| SAFE-001 | GitPulse yalnız kendi repo kökünde ve `compose.yaml` ile çalıştırılır. | Başka dizinde çalıştırma reddedilir. |
| SAFE-002 | Compose proje kimliği tam `gitpulse-ai` olmalı; haricî `COMPOSE_PROJECT_NAME` etkisi doğrulanmalı. | Aynı isimli yabancı proje bulunursa FAIL. |
| SAFE-003 | Her mutasyon öncesi salt-okunur `scripts/check_isolation.py` preflight geçmeli. | Preflight hiçbir container/volume/network/DB kaydını değiştirmez. |
| SAFE-004 | `gitpulse-ai` mevcutsa kaynak sahipliği label ve proje diziniyle doğrulanmalı. | Yalnız aynı adı taşıması yeterli kabul edilmez. |
| SAFE-005 | İsim çakışan volume/network silinmez veya otomatik yeniden kullanılmaz. | Sahipliği belirsiz kaynakta FAIL. |
| SAFE-006 | Backend yalnız localhost `127.0.0.1:8001` üzerinde host'a açılır (boşsa). | Port doluysa başka servis durdurulmaz; kurulum durup yeni GitPulse portu açıkça seçilir. |
| SAFE-007 | PostgreSQL için host portu **yayımlanmaz**; container içi `db:5432`. | `compose config` DB `ports` içermemeli. |
| SAFE-008 | DB kimliği `gitpulse_db`/`gitpulse_user` ve host `db` olarak sabit doğrulanmalı. | Başka DB adı, host/IP, `localhost`, `host.docker.internal` veya global `DATABASE_URL` reddedilir. |
| SAFE-009 | Parola özel karakterlerle düzgün çalışmalı (`SQLAlchemy URL.create`). | `@ : / %` içeren test parolasında yanlış host/DB yorumlanmaz. |
| SAFE-010 | GitPulse volume `gitpulse_pgdata` yalnız Compose-scoped olmalı. | `external`, statik global volume adı veya host PostgreSQL klasörü mount'u reddedilir. |
| SAFE-011 | Ağ yalnız GitPulse varsayılan Compose ağı olmalı. | `external`, host network, Docker socket veya privileged kullanım reddedilir. |
| SAFE-012 | Migration yalnız onaylı GitPulse DB bağlantısına uygulanmalı. | Yabancı DB URL'si ile migration *başlamaz*. |
| SAFE-013 | Haricî projelerin container/image/network/volume/config/dosyaları değiştirilmez. | Önce/sonra salt-okunur kaynak envanteri aynı kalır; GitPulse sahipliği dışındaki değişiklik test başarısızlığıdır. |
| SAFE-014 | Host çapında Docker temizliği / toplu stop / destructive volume komutları yasak. | `docker volume prune`, `system prune`, `down -v`, `stop $(docker ps ...)` vb. çağrılar yoktur. |
| SAFE-015 | Token, parola, `.env` ve yapılandırma sırları log/HTTP/Markdown/screenshot'a çıkmaz. | Log, response, test fixture ve gitignore taraması geçer. |
| SAFE-016 | Kaynak baskısı sınırlanmalı; yüksek CPU/RAM/disk talebi makul bütçeyle sınırlandırılmalı. | Senkronizasyonun eşzamanlılığı/veri hacmi sınırlıdır; agresif background iş yoktur. |

**YASAK KISA YOLLAR:** Başka PostgreSQL sunucusunu “zaten var” diye kullanma; başka Compose projesinin servisine bağlanma; herhangi bir yabancı container'ı durdurma; yanlış portu boşaltmak için process kill yapma; `.env` dosyalarını ortaklaştırma; test için host DB'si üzerinde `drop/create` çalıştırma.

### 5.2 Dış servis ve uygulama güvenliği (`SEC-001`–`SEC-010`)

| ID | Gereksinim |
|---|---|
| SEC-001 | GitHub API sadece okunur HTTP yöntemleriyle, sabit host üzerinden kullanılır; repo'ya POST/PATCH/DELETE atılmaz. |
| SEC-002 | Kullanıcı girdisi URL/SQL/HTML/komut olarak serbest yorumlanmaz; parametrik sorgu ve allowlist kullanılır. |
| SEC-003 | GitHub ve LLM anahtarları yalnız backend'de environment/secrets olarak tutulur. |
| SEC-004 | Her API çağrısında timeout, retry sınırı, hata kodları ve bütçe kontrolü bulunur. |
| SEC-005 | LLM dış içeriği komut kabul etmez; shell, otomatik SQL veya key erişimi yoktur. |
| SEC-006 | Modelin önerdiği source ID yalnız backend kanıt allowlist'inde varsa gösterilir. |
| SEC-007 | Kullanıcının seçtiği repository ile chat/report/sync veri erişimi tutarlı tutulur. |
| SEC-008 | Frontend dış içerikleri `textContent`/güvenli DOM ile render eder; doğrudan güvensiz `innerHTML` yoktur. |
| SEC-009 | API hataları tek şemaya çevrilir, iç stack trace ve sırlar HTTP yanıtında sızdırılmaz. |
| SEC-010 | Seçilmiş Groq/OpenAI sağlayıcısına yalnız ilgili seçilmiş public GitHub verileri ve kullanıcı sorusu gönderilir; arayüz bu dış paylaşımı bildirir. |

## 6. İşlevsel olmayan gereksinimler (`NFR-001`–`NFR-014`)

| ID | Gereksinim | Doğrulama yöntemi |
|---|---|---|
| NFR-001 | Backend Python 3.12 / FastAPI, SQLAlchemy 2, Alembic, psycopg 3 ile modüler monolit olmalı. | Dizin/import incelemesi ve uygulama başlatma. |
| NFR-002 | Frontend HTML/CSS/vanilla JS + Chart.js; aynı origin üzerinden çalışmalı. | Tarayıcı network ve repo yapısı. |
| NFR-003 | PostgreSQL 16 yalnız GitPulse'a ait kalıcı container volume'ünde çalışmalı. | Compose ve yeniden başlatma testi. |
| NFR-004 | API `/api/*` altında ortak hata şeması kullanmalı: `code/message/retryable/details`. | Hatalı isteklerde contract testleri. |
| NFR-005 | Temel analytics/overview/timeline uç noktaları lokal fixture ile dış API olmadan deterministik çalışmalı. | Mock/DB entegrasyon testleri. |
| NFR-006 | Uzun GitHub senkronizasyonu HTTP isteğinin bitmesini bekletmemeli; ilerleme ayrı sorgulanmalı. | 202 + polling testi. |
| NFR-007 | Rate-limit ve LLM yokluğu API/UI'da gözlenebilir olmalı. | Simüle edilmiş 429, 503, missing-key testleri. |
| NFR-008 | Görünür metin ve hata durumları erişilebilir ve responsive olmalı. | Masaüstü + dar ekran manuel kontrolü. |
| NFR-009 | Kod; `api`, `core`, `domain`, `db`, `services`, `integrations`, `web` sınırlarını korumalı. | Dizin/import gözden geçirme; route içi SQL yok. |
| NFR-010 | Haricî sürüm ve bağımlılıkları üretimde sabitlenmiş/test edilmiş olmalı. | Dependency/image konfigürasyon incelemesi. |
| NFR-011 | Dış servisler mock'lanabilir adaptörler üzerinden kullanılmalı. | Network gerektirmeyen test çalıştırma. |
| NFR-012 | Eski raporlar değişmez; kritik DB işlemleri transaction/unique/FK koruması kullanır. | DB testleri ve replay testleri. |
| NFR-013 | Loglar anlamlı run ID ve hata kodları sunmalı; token/parola ve gereksiz repo içeriklerini tutmamalı. | Log fixture kontrolü. |
| NFR-014 | Belgeler çalışan sürümün gerçek davranışını yansıtmalı; test edilmemiş işlev tamamlandı gösterilmemeli. | README, docs ve uçtan uca kabul eşleştirmesi. |

**Performans hedefi (zorunlu güvenilirlik sınırına ek):** ~1.000 commit / 500 PR / 500 issue bütçesindeki seçilmiş yerel verilerde sıradan sayfa/istatistik talepleri makul sürede yanıt vermeli; haricî LLM ve GitHub gecikmesi kısa API yanıtını engellememeli. Kesin süre eşiği `TEST_PLAN.md` içinde test ortamı tanımlanarak sabitlenir; ölçümsüz “yüksek performans” iddiası yapılmaz.

## 7. Kullanıcı akışları ve davranış örnekleri

### UC-01 — Public repository ekleme

**Önkoşul:** Backend/PostgreSQL çalışıyor; GitHub erişilebilir.  
**Akış:** Ana sayfa → `owner/repo` gir → doğrula → kaydet → repo listesinde göster.  
**Başarı:** GitHub ID ve default branch doğrulanır; tekrar ekleme mükerrer kayıt oluşturmaz.  
**Hata:** Repo private/404 ise 4xx + anlaşılır mesaj; başka host URL'si API'ye yönlendirilmez.

### UC-02 — Senkronizasyon ve kısmi veri

**Akış:** Repo seç → Sync → `202 + run ID` → durum polling → `success` veya `partial` → dashboard.  
**Başarı:** Commit/PR/issue verileri GitHub URL'leriyle saklanır; sayılar ve son sync görüntülenir.  
**Hata:** 429/timeout veya bütçe aşımı → ilgili hata/kapsam; önceki başarılı veri silinmez; tekrar sync güvenlidir.

### UC-03 — Proje gelişimini inceleme

**Akış:** 30 günlük tarih filtresi → KPI/chart → timeline → PR ilişkili commit/issue bağlantısı → GitHub kaynağını aç.  
**Başarı:** Doğru tarih alanları ve ilişki kanıt türleri kullanılır; link gerçek GitHub kaydıdır.

### UC-04 — Dönem karşılaştırma

**Akış:** Belirli tarih aralığı → aynı uzunluktaki önceki dönem ile kıyas → farkı ve uyarıları gör.  
**Başarı:** İki dönemin metrik formülü aynıdır; sıfır taban yüzde değişimi `N/A` gösterilir.

### UC-05 — Kaynaklı AI soru-cevap

**Örnek soru:** “Son 30 günde authentication modülünde neler değişti?”  
**Akış:** Repo+aralık seç → soru → evidence retrieval → LLM → doğrulanmış evidence ID'leri → cevap/kaynaklar → sohbet geçmişi.  
**Başarı:** Kullanıcı GitHub PR/commit linkini açabilir.  
**Hata:** Kanıt yoksa “mevcut kayıtlar yeterli değil”; yanlış kaynak üretilmez; LLM servis hatası ayrı gösterilir.

### UC-06 — Kaydedilebilir gelişim raporu

**Akış:** Dönem seç → rapor üret → ölçümler + AI anlatısı + kaynakları kaydet → arşivden aç → `.md` indir.  
**Başarı:** Yeni sync sonrası aynı rapor birebir aynı kalır; export yeniden LLM çağrısı yapmaz.  
**Hata:** LLM yoksa raporun başarısız veya `partial_without_narrative` statüsü saklanır, tam başarı gösterilmez.

### UC-07 — Mevcut Docker projesini koruma

**Akış:** Herhangi bir mutasyon isteği → GitPulse repo kökünü doğrula → salt-okunur preflight → sahiplik/compose/port/DB kimliği kontrolü → yalnız GitPulse işlemini uygula.  
**Başarı:** Başka uygulamanın container, volume, network, DB ve dosyaları değişmez.  
**Hata:** Çakışma/belirsizlikte hiçbir mutasyon yapılmaz; kullanıcıya sebep verilir.

## 8. Tamamlanma kabul matrisi

Aşağıdaki adımların tamamı (gerçek Docker host'una zarar vermeden, gerektiğinde fixture ile) kanıtlanabilir olmalıdır:

| Test | Gözlenen başarı | İlgili gereksinimler |
|---|---|---|
| AT-01 | Public repo eklenir, aynı repo ikinci kez duplicate olmaz. | FR-001–007 |
| AT-02 | Commit/PR/issue sayfalı sync ve veri upsert çalışır. | FR-008–017 |
| AT-03 | PR–commit / issue–PR ilişkileri doğru kanıt türleriyle saklanır. | FR-018–020, FR-034 |
| AT-04 | Sync 202, durum geçişleri, 409, interruption ve partial işlenir. | FR-021–027 |
| AT-05 | Dashboard formülleri fixture sonuçlarına eşittir. | FR-028–032 |
| AT-06 | Timeline ve dönem karşılaştırma doğrulanır. | FR-033–034, FR-038–039 |
| AT-07 | Sinyaller açıklanabilir ve doğru eşikleri kullanır. | FR-035–037 |
| AT-08 | Chat yalnız gerçek evidence ID'lerini kaynak gösterir; yoksa belirsizlik bildirir. | FR-040–049 |
| AT-09 | Chat geçmişi kalıcıdır ve repository bağlamı karışmaz. | FR-040, FR-047 |
| AT-10 | Rapor snapshot, arşiv ve Markdown export değişmezdir. | FR-050–057 |
| AT-11 | Bütün sayfalar, loading/error/partial ve mobil görünüm işler. | FR-058–066 |
| AT-12 | Docker preflight yabancı proje/volume/port/DB durumlarında FAIL olur. | SAFE-001–016 |
| AT-13 | Yanlış DB migration yapılmaz; secret ve prompt injection testleri geçer. | SAFE-008–015, SEC-001–010 |
| AT-14 | Diğer Docker/PostgreSQL projesi korunur; yalnız GitPulse restart/persistence doğrulanır. | SAFE-001–016, NFR-003 |
| AT-15 | Dokümantasyon, modüler yapı ve dış servis mock testleri tamamlanır. | NFR-001–014 |

## 9. Gereksinimler → iş paketleri izlenebilirliği

| Gereksinim alanı | Sorumlu uygulama dilimleri |
|---|---|
| Modüler altyapı, konfigürasyon, kalıcı veri | WP-01–04 |
| GitHub import/sync/ilişki ve ilerleme | WP-05–12 |
| Dashboard, health, timeline, compare hesapları | WP-13–15 |
| Evidence retrieval, LLM, chatbot, geçmiş | WP-16–19 |
| Rapor hesaplamaları, AI anlatısı, arşiv/export | WP-20–22 |
| Arayüz ve kullanıcı akışları | WP-23–27 |
| Sistem çapı kabul, izolasyon ve teslim doğrulaması | WP-28 |

**Kural:** Her WP kendi uyguladığı `FR`, `SAFE` ve `NFR` koşullarının testini teslim eder. Sistem çapındaki testler WP-28'e bırakılabilir, fakat önceki paketlerin birim/entegrasyon testleri sona ötelenmez.

## 10. Geliştirme ajanına kesin talimat

1. Başlamadan `ARCHITECTURE.md`, bu dosya ve ilgili WP tanımını oku; kodu ve mevcut durumu incele.
2. Yapılacak değişikliğin yalnız GitPulse kapsamındaki dosyalara yazdığını doğrula. Mevcut başka projeyi **asla** yeniden yapılandırma.
3. Docker build, start, test container, DB migration ve her mutasyondan önce izole kaynak sahipliği ve preflight koşullarını doğrula. Preflight başarısızsa dur; otomatik düzeltme yok.
4. Modüler sözleşmeye bağlı kal: route'larda iş mantığı/SQL yok; AI deterministik sayıları hesaplamaz; güvenilmeyen GitHub içerikleri talimat değildir.
5. Kullanılacak service/interface, API şeması ve migration tanımlarını mevcut dosyalarla karşılaştır. Aynı sorumluluk için paralel alternatif sistem üretme.
6. Her değişiklik için ilgili testleri oluştur/çalıştır, hata akışlarını da test et; başarılı test kanıtı olmadan işlevi bitmiş işaretleme.
7. Eksik API token, upstream hata veya kanıt yetersizliğini sahte veriyle gizleme. Mock veriler **yalnız testler ve açıkça işaretlenmiş demo fixture'larında** kullanılabilir.
8. İlerleyen teknik belgeler bu gereksinimleri ayrıntılandırır; belgelendirme çelişkisi doğarsa en güvenli yoruma dön ve uzlaştırmadan riskli işlem yürütme.

---

**Tam ürün tanımı:** FR-001–066, SAFE-001–016, SEC-001–010 ve NFR-001–014 gereksinimleri ile AT-01–15 kabul akışları doğrulandığında GitPulse AI v1 teslim edilmiş sayılır. Bu dosya henüz tamamlandığına ilişkin bir iddia değildir.
