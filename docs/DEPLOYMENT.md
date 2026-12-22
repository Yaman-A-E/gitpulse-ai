# GitPulse AI — Güvenli Kurulum, Docker İzolasyonu, İşletim ve Kurtarma Rehberi

> **Hedef dosya:** `docs/DEPLOYMENT.md`  
> **Sürüm:** 1.0  
> **Tarih:** 20 Kasım 2026  
> **Durum:** Geliştirme ajanı için kurulum/işletim sözleşmesi; mevcut makinede komutların çalıştırıldığı veya servislerin kurulduğu iddia edilmez.  
> **Esas:** `ARCHITECTURE.md` v2.0 §14, `docs/DEVELOPMENT_RULES.md` §2, `docs/REQUIREMENTS.md` SAFE-001–016, `docs/DATABASE_SCHEMA.md`, `docs/API_CONTRACT.md`, `docs/TEST_PLAN.md`, `docs/WORK_PACKAGES.md` WP-01–04/28.

## 0. En önemli kural: başka projelere dokunma

**Bu bilgisayarda GitPulse'tan farklı, çalışır durumda bir Docker ve PostgreSQL uygulaması bulunmaktadır.** GitPulse onunla kaynak, isim, bağlantı veya yapılandırma paylaşmamalıdır. Başka uygulamanın veritabanını “kolaylık olsun” diye kullanmak, container'ını durdurmak, volume'ünü temizlemek, portunu boşaltmak, compose dosyasını değiştirmek ve `.env` dosyasını okumak/değiştirmek **kesin olarak yasaktır**.

**FAIL-CLOSED:** Proje dizini, Docker context, Compose kimliği, image/container/volume/network sahipliği, host port veya PostgreSQL hedefi kesin doğrulanamıyorsa **işlemi yapma**. Riskli bir işlem yapılmadan önce sorunu raporla; başka projede otomatik düzeltme yapma. Bu belge güvenlik kontrollerini bypass etmek için yetki değildir.

**İzolasyonun sınırı:** Aynı host/daemon içindeki Compose projeleri mantıksal olarak ayrılabilir. Fiziksel CPU, RAM, disk ve Docker daemon'u ortak kalır. Kesin host/VM yalıtımı garanti edilmez; yönetilebilir çalışma sınırları ve veri erişimi sağlanır.

### 0.1 Yasak işlemler

Aşağıdakileri (ve programatik eşdeğerlerini) **asla kullanma**:

```text
docker compose down -v
docker compose down --remove-orphans
docker volume prune
docker system prune --volumes
docker system prune -a
docker stop $(docker ps -q)
docker rm $(docker ps -aq)
docker volume rm <sahibi doğrulanmamış-volume>
docker network rm <sahibi doğrulanmamış-network>
DROP DATABASE ...           # yabancı/kimliği doğrulanmamış DB
TRUNCATE ...                # yabancı/gerçek kullanıcı DB'sinde test amacıyla
```

- GitPulse dışı container'a `docker exec`, `stop`, `restart`, `rm`, `cp` gönderme.
- Aynı isimli belirsiz container/volume/network gördüğünde yeniden adlandırma veya silme yapma.
- Mevcut farklı projenin Postgres volume'ünü `external: true`, global volume `name:` veya host bind mount ile GitPulse'a bağlama.
- Global `DATABASE_URL`, `PGHOST` veya farklı projeye ait `.env` ile otomatik bağlantı kurma.
- Portu işgal eden servisi `kill` etme; GitPulse için ayrı boş localhost portu planla.
- `.env`/Authorization/DB DSN/parolayı terminal, README, log, test çıktısı veya ekran görüntüsüne dökme.
- Docker daemon reset veya geniş kapsamlı bakım komutlarıyla “temiz kurulum” deneme.

## 1. Kapsam ve hedef topoloji

Tek tamamlanmış v1 ürün: public GitHub repository import ve senkronizasyon, dashboard/timeline/health/compare, kaynaklı AI soru-cevap, sohbet geçmişi, kaynaklı dönem raporu, arşiv ve Markdown export.

```mermaid
flowchart TB
    U[Browser: localhost:8001] --> W[GitPulse backend: FastAPI 8000]
    subgraph P[Docker Compose project: gitpulse-ai]
      W -->|db:5432; internal network only| DB[(PostgreSQL 16: gitpulse_db)]
      DB --> V[(gitpulse-ai_gitpulse_pgdata)]
    end
    W -->|HTTPS, read only| GH[api.github.com]
    W -->|HTTPS, selected public evidence| AI[GroqCloud API (varsayılan)]
    O[Other Docker/PostgreSQL projects] -. NO shared volumes/networks/DB .- P
```

| Bileşen | Kesin seçim | Gerekçe / kısıt |
|---|---|---|
| Repo kökü | GitPulse repository'sinin **gerçek** kökü | Başka proje dizininde komut yok |
| Compose proje ID | `gitpulse-ai` | `-p` ile açıkça verilir |
| Compose dosyası | Sadece GitPulse `compose.yaml` | Dış override, COMPOSE_FILE birleştirmesi yok |
| Servis adları | `backend`, `db` | Başka servisleri Compose'a katma |
| Container isimleri | Compose otomatik | `container_name:` **kullanma** |
| Backend portu | `127.0.0.1:8001:8000` | Yalnız 8001 boşsa; dış dünyaya açma |
| PostgreSQL portu | `db:5432` Docker iç ağ | Host port **yayımlanmaz** |
| DB adı/kullanıcı | `gitpulse_db` / `gitpulse_user` | Varsayılan `postgres` veya yabancı DB değil |
| PostgreSQL image | `postgres:16` | Test edilmeden major update yok |
| Veri volume'ü | `gitpulse_pgdata` (Compose-scoped) | Etkin ad: `gitpulse-ai_gitpulse_pgdata` |
| Ağ | `gitpulse-ai_default` | `external` ve `host` network yok |
| LLM | Haricî GroqCloud API (varsayılan), açıkça seçilmiş OpenAI opsiyonel | Docker içinde local model sunucusu yok |
| Backend kodu | Python 3.12 + FastAPI | Same-origin frontend ve API |
| DB yönetimi | SQLAlchemy 2 + Alembic | Başka DB migration yok |

### 1.1 Ortamlar

- **Yerel uygulama:** `gitpulse-ai`, `gitpulse_db`, localhost frontend, kalıcı GitPulse volume.
- **Otomatik unit/API test:** Ağsız mock/fake; Docker/DB gerekmez.
- **DB entegrasyon testi:** Ayrı, açıkça sahipliği doğrulanmış GitPulse test instance ve `gitpulse_test_db`; normal GitPulse DB'sini sıfırlayarak test etme.
- **Canlı public GitHub/LLM smoke:** Yalnız GitPulse kaynakları ön kontrolü geçtiğinde, uygulama gerçekten çalışıyorsa ve API key/harcama bütçesi uygunsa.
- **Genel internete deployment yok:** Bu sürüm localhost içindir. Kimlik doğrulama içermediğinden `0.0.0.0`, public reverse proxy veya herkesin erişeceği cloud URL'si **açma**.

## 2. Başlamadan önce yalnız okuma kontrolü

### 2.1 İşletim ortamını tanı

Aşağıdaki komutlar **durum okur; hiçbir servisi durdurmaz**. GitPulse repo kökünde çalıştır:

```bash
pwd
git rev-parse --show-toplevel
docker version
docker compose version
docker context show
docker compose ls -a
docker ps -a --format 'table {{.Names}}\t{{.Label "com.docker.compose.project"}}\t{{.Status}}\t{{.Ports}}'
docker volume ls
docker network ls
```

- Gerçek repository köküne göre `pwd` ve `git rev-parse --show-toplevel` uyumlu olmalı.
- Docker mevcut değilse ya da daemon'a erişilemiyorsa **Docker kurulumu/daemon reset** gibi global bir düzeltme otomatik yapılmaz; statik geliştirmenin dışındaki adımlar `BLOCKED` olur.
- Mevcut başka container'ın **env/secrets**, DB verisi veya volume dosya içeriğini alma. Yalnız gerekli sahiplik etiketleri, isim, durum ve port meta bilgisini oku.
- Port `127.0.0.1:8001` doluysa başka servise dokunma. Yalnız GitPulse compose + docs içinde güvenli localhost portunu açıkça yeniden seç; preflight'ı yeniden çalıştır.

### 2.2 Değişken ve dosya riski

- LLM sağlayıcısı için yalnız `groq` veya kullanıcının açıkça seçtiği `openai` kabul edilir. `LLM_BASE_URL` sağlayıcıya göre tam host/path allowlist ile doğrulanır. Groq anahtarı OpenAI endpoint'ine (ya da tersi) asla gönderilmez; farklı ücretli servise sessiz fallback yasaktır. `429` ve `Retry-After` için sınırlı backoff, token bütçesi ve non-AI arayüzün ayakta kalması zorunludur.
- Shell'de beklenmedik `COMPOSE_FILE`, `COMPOSE_PROJECT_NAME`, `DOCKER_HOST`, `DOCKER_CONTEXT`, `DATABASE_URL`, `PGHOST`/`PGPORT` varsa bunların varlığını **değerlerini sızdırmadan** algıla; otomatik yabancı bağlantıya yönelme.
- GitPulse dışındaki `.env` dosyalarını arama/okuma/kopyalama; GitPulse'ın kendi `.env` ve `.env.example` dosyaları repo kökünde olsun.
- `compose.override.yaml` veya ekstra `-f` dosyasını sessiz yükleme; yalnız `-f compose.yaml` geçerli.
- `Dockerfile`, `compose.yaml`, `scripts/check_isolation.py` ve kaynak yolu symlink/bind mount ile yabancı repo dışına çıkmamalı.
- Docker context'in yanlış sunucuya yönlenme ihtimali varsa işlem **BLOCKED**. Komutla uzaktaki daemon'u değiştirmek bu planın dışında.

## 3. Zorunlu salt-okunur preflight tasarımı

### 3.1 Uygulama arayüzü

`scripts/check_isolation.py` (WP-02) salt-okunur ön kontroldür. Görevi **doğrulamak ve ihlalde durmak**; container oluşturmak, cleanup yapmak veya config onarmak değildir.

Çağrı:

```bash
python scripts/check_isolation.py
```

**Ön şart:** Her `docker build/up/run/stop/restart`, migration ve gerçek Docker/DB entegrasyon testinden önce preflight geçmeli. Script mevcut değilse veya `PASS` sonucu veremiyorsa mutasyon yok. Scriptin kendisi salt-okunur olduğu için canlı Docker'a erişim mümkün değilse `BLOCKED` dönebilir.

### 3.2 Ne kontrol etmeli?

| Kod | Koşul | FAIL/BLOCKED davranışı |
|---|---|---|
| PRE-01 | Gerçek çalışma dizini GitPulse repo kökü | Yabancı dizinde FAIL |
| PRE-02 | Compose proje adı tam `gitpulse-ai` | Env/config override'da FAIL |
| PRE-03 | Docker context/daemon beklenen ve tutarlı | Belirsiz remote daemon'da BLOCKED |
| PRE-04 | Tek etkin Compose dosyası `compose.yaml` | Beklenmeyen override'da FAIL |
| PRE-05 | Yalnız `backend` ve `db` servisleri | Yabancı serviste FAIL |
| PRE-06 | Aynı isimli mevcut proje varsa label ve project working_dir sahipliği doğru | Yabancı `gitpulse-ai` projesinde FAIL |
| PRE-07 | Etkin volume adı ve Compose label'ları GitPulse'a ait | Belirsiz/eski volume'de FAIL |
| PRE-08 | Network label/kimliği GitPulse'a ait | Yabancı/haricî ağda FAIL |
| PRE-09 | `127.0.0.1:8001` veya açıkça seçilen alternatif localhost portu kullanılabilir ya da mevcut GitPulse-owned backend'e ait | Yabancı işgalde FAIL |
| PRE-10 | DB `ports` yayımlanmıyor | Her host DB bind'inde FAIL |
| PRE-11 | Compose `external` volume/network, `container_name`, `privileged`, `network_mode: host`, docker.sock mount içermiyor | İhlalde FAIL |
| PRE-12 | Compose bind mount ile yabancı repo yollarına erişmiyor | Bilinmeyen path/symlink'de FAIL |
| PRE-13 | DB host/user/ad yalnız `db:5432`, `gitpulse_user`, `gitpulse_db` | Yanlış hedefte FAIL |
| PRE-14 | `DATABASE_URL`, dış PG/Compose env fallback'leri aktif değil | Şüpheli inheritance'da FAIL |
| PRE-15 | `compose config` doğrulandı, yapı dışında secrets log'a çıkmıyor | Parser/log riski varsa FAIL |
| PRE-16 | Kaynak bütçesi kontrolü ve yazılacak dosyaların yalnız GitPulse sahipliğinde olması | Riskte FAIL |

`docker compose -p gitpulse-ai -f compose.yaml --project-directory . config` içerik doğrulaması için kullanılabilir, **ancak çıktısı çözümlenmiş sırları içerebilir**. Script çıktı metnini bellekte yapılandırılmış olarak kontrol etmeli, maskelenmemiş raw çıktıyı ekrana, log'a veya rapora basmamalıdır. Sadece `PASS`, redakte edilmiş ihlal kodları veya eksik izin bilgisi gösterilir. `docker compose ... config -q` yapı doğrulama için ek kontrol olabilir; tek başına yapısal izolasyon kanıtı değildir.

**Sahiplik ilkesi:** Kaynak adının `gitpulse-ai` ile başlaması tek başına yeterli değildir. Compose `com.docker.compose.project` label'ı, proje dizini ve beklenen Compose config'i doğrulanmalı. Label/working-dir belirsizse otomatik reuse/cleanup yok.

## 4. Başlatma dosyalarının hedef sözleşmesi

### 4.1 Referans `compose.yaml`

Aşağıdaki **örnek mimari iskelet** `ARCHITECTURE.md` §14.3 ile aynı kimlikleri kullanır. Geliştirme ajanı gerçek Dockerfile, healthcheck, `.env` ve testlerle tamamlamadan “hazır ve çalışıyor” iddiasında bulunmaz.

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
      GITHUB_API_VERSION: "${GITHUB_API_VERSION:?required}"
    depends_on:
      db:
        condition: service_healthy
    restart: unless-stopped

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

volumes:
  gitpulse_pgdata: {}
```

**Zorunlu düzeltmelerle gerçek uygulamaya çevir:**

- Yukarıdaki yapı backend'i ayrı network'e otomatik bağlıyor; DB host portu açmıyor. Aynı-origin FastAPI uygulaması container 8000'de dinlemeli.
- Compose `container_name`, `volumes: external`, global `name`, `network_mode: host`, `privileged` veya host Docker socket mount'u kullanma.
- `Dockerfile` içinde Python 3.12 imajını test edilmiş belirli alt sürüme/digest'e sabitle; uygulama ve pip bağımlılıkları pin/lock olsun; çalıştırma komutu unprivileged user ile yürütülsün.
- Yalnız uygulamanın container dosya sistemi ve kendi volume'ü kullanılmalı. Başka proje dizinini, PGDATA'sını veya ortak host dizinini bind etme.
- PostgreSQL için resmi `postgres:16` imajının storage path'i `/var/lib/postgresql/data` olmalı. Major upgrade için mevcut volume otomatik yeni major imaja bağlanmaz; ayrık upgrade prosedürü gerekir.
- Backend önce veritabanı identity guard'ını tamamlamalı; DB yok/yanlış ise hata kodu ve secret redaction ile fail-fast olmalı.
- `GITPULSE_DB_PASSWORD` `.env` dosyasından okunabilir; başka projenin `.env`'ine asla başvurulmaz.
- Servis başlangıcında otomatik `alembic upgrade head` çalıştırma: migration bilinçli ve izolasyon kontrolü sonrasında başlatılır.
- Container image/tag başka yerel projenin image adını overwrite etmemeli. Unbounded `build` cache cleanup yok.
- Hızlı AI/GitHub işlemlerinde timeout, eşzamanlılık ve kaynak limitleri kod seviyesinde zorunlu; başka uygulamanın performansı izinsiz etki altında bırakılmamalı.

### 4.2 Referans `.env.example`

```dotenv
# Sadece GitPulse içindir. .env dosyasının kendisini commit etme.
GITPULSE_DB_PASSWORD=REPLACE_WITH_UNIQUE_SECRET
GITHUB_TOKEN=
LLM_PROVIDER=groq
GROQ_API_KEY=
# OPENAI_API_KEY only for explicitly chosen LLM_PROVIDER=openai
OPENAI_API_KEY=
LLM_BASE_URL=https://api.groq.com/openai/v1
GITPULSE_LLM_SOFT_TPM_BUDGET=6000
GITPULSE_LLM_MAX_INPUT_TOKENS=3500
GITPULSE_LLM_MAX_OUTPUT_TOKENS=2048
GITPULSE_LLM_REPORT_MAX_OUTPUT_TOKENS=1500
LLM_MODEL=openai/gpt-oss-20b
GITHUB_API_VERSION=SET_VERIFIED_VERSION
GITPULSE_SYNC_DAYS=90
GITPULSE_MAX_COMMITS=1000
GITPULSE_MAX_PRS=500
GITPULSE_MAX_ISSUES=500
GITPULSE_MAX_EVIDENCE=25
```

- `.env` GitPulse kökünde; `.gitignore` en az `.env`, `.env.*` (gerekli `.env.example` istisnası), `backups/`, local Python caches, secrets ve test çıktısını kapsamlı şekilde hariç tutmalı.
- OpenAI alternatifini açıkça seçersen ayrıca `LLM_BASE_URL=https://api.openai.com/v1`, uygun OpenAI model kimliği ve yalnız `OPENAI_API_KEY` gerekir. Geçiş otomatik değildir.
- `LLM_MODEL` gerçekten erişilebilen bir model kimliği olmalı; hayalî model ismiyle prod kurulum “başarılı” sayılmasın.
- `GITHUB_API_VERSION` GitHub'ın resmî desteklediği güncel/sabitlemek istediğiniz tarih biçimindeki sürüm olmalı; doğrulanmadan rastgele değer yazma.
- GitHub public repository'leri token olmadan da sınırlı ölçüde okunabilir; entegrasyon sınırlarını ve hata durumlarını `API_CONTRACT.md` uyarınca uygula.
- API anahtarlarının frontend JS/HTML'e derlenmesi, endpoint response'unda döndürülmesi veya curl örneğinde açıklanması yasak.
- Seçili Groq/OpenAI API yoksa dashboard/timeline/analytics ve eski rapor okuma çalışmalı; yeni AI chat uygun `503`, rapor `partial_without_narrative` durumunu desteklemeli.

### 4.3 Veritabanı DSN: yalnız beklenen hedef

Normal çalışma modunda backend bağlantı URL'sini **sadece** şu parçalardan oluşturur:

```python
from sqlalchemy.engine import URL

url = URL.create(
    "postgresql+psycopg",
    username="gitpulse_user",
    password=settings.GITPULSE_DB_PASSWORD,
    host="db",
    port=5432,
    database="gitpulse_db",
)
```

**Önemli:** `URL.create()` paroladaki `@:/%` gibi karakterleri güvenle ele alır. `postgres://user:password@host` şeklinde elle dize birleştirmesi yapılmaz. `DATABASE_URL`, `PGHOST`, `host.docker.internal`, `localhost`, farklı IP, farklı kullanıcı ya da yabancı container otomatik fallback olamaz.

**İkinci koruma kapısı:** DB'ye bağlantı kurulduğunda, **her migration öncesi** ve startup'ta `SELECT current_database(), current_user` salt-okunur olarak doğrulanmalı. Bunların eşleşmesi **tek başına sahiplik ispatı değildir**: ilgili Compose `db` servis/network/volume label'ları da önceden doğrulanmış olmalı. Yanlışsa hiçbir DDL/DML yapılmadan dur.

**Postgres init uyarısı:** `POSTGRES_DB/USER/PASSWORD` ortam değişkenleri sadece **boş/veri klasörü ilk kurulumunda** inisyalizasyon amacıyla kullanılır. Var olan volume'ün `.env` parolasını değiştirmek, mevcut PostgreSQL rol parolasını otomatik değiştirmez. Böyle bir durumda `down -v` veya volume silme ile düzeltme yapılmaz; önce yalnız GitPulse sahipliği kontrol edilerek güvenli parola rotasyonu tasarlanır.

## 5. Operasyon akışı — ön kontrol olmadan komut çalıştırma

Aşağıdaki komutlar yalnız **uygulanmış `check_isolation.py` script'i PASS verdiğinde**, repo kökünde, sahipliği doğrulanmış GitPulse resources üzerinde ve gerekli konfigürasyonlar gerçek değerlerle doldurulduğunda uygulanır. Aşağıdaki sıra bu sürümde Windows 11 + Docker Desktop üzerinde çalıştırılarak doğrulanmıştır; macOS üzerinde ayrıca doğrulanmamıştır.

### 5.1 Güvenli ilk kurulum

1. GitPulse repository kökünü doğrula; farklı proje dosyalarına geçme.
2. `.env.example` dosyasından **GitPulse içinde** `.env` oluştur; benzersiz DB parolası, GitHub token (kullanılacaksa), Groq anahtarı (AI testinde kullanılacaksa; OpenAI yalnız açık seçilmişse), doğrulanmış `LLM_MODEL` ve `GITHUB_API_VERSION` gir. `.env`'in Git'e dahil olmadığını doğrula.
3. Kaynak durumunu bölüm 2'deki komutlarla oku. Port çakışması varsa GitPulse portunu **bilinçli ve yalnız GitPulse config'inde** değiştir.
4. `python scripts/check_isolation.py` çalıştır; `PASS` değilse **dur**.
5. Compose yapısını secret yazdırmadan programatik doğrula (`check_isolation.py`); `config -q` yalnız syntax kontrolünü destekler.
6. Preflight başarıyla tamamlandığında yalnız GitPulse `db` servisini başlat; health durumunu doğrula.
7. Migration'dan önce **preflight'ı yeniden çalıştır**; backend'in DB target guard'ı ve Alembic env.py hedefi doğruysa yalnız GitPulse backend context'i ile migration uygula.
8. Migration tamamlandığında **preflight'ı yeniden çalıştır**, yalnız backend'i başlat; local `/api/health` kontrol et.
9. Public repo ekleme → sync → dashboard → kaynaklı chat (API anahtarı varsa) → rapor → arşiv/export akışını dene.
10. Uygulama çalışırken diğer uygulamaların kaynaklarına hiçbir mutasyon yapılmadığını salt-okunur kaynak listesi ile karşılaştır; özel DB verilerini okuyarak kıyaslama yapma.

**Örnek komutlar** (her **mutasyon adımı öncesi** PASS zorunlu):

```bash
# Salt okunur; önce repo kökünü ve doğru Docker context'i doğrula:
python scripts/check_isolation.py

# PASS sonrası yalnız GitPulse backend imajı:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . build backend

# Yeniden preflight, sonra yalnız GitPulse veritabanı:
python scripts/check_isolation.py
docker compose -p gitpulse-ai -f compose.yaml --project-directory . up -d db

# Yeniden preflight: sahiplik/port/DB hedefi her adımda kontrol edilir.
python scripts/check_isolation.py

# Migration yalnız GitPulse backend imajından, DB kimlik denetimiyle:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . run --rm --no-deps backend python -m alembic upgrade head

# Yeniden preflight:
python scripts/check_isolation.py

# Yalnız GitPulse backend:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . up -d backend
```

**Not:** `docker compose run --rm --no-deps backend ...` yalnız GitPulse'a ait geçici **backend** container'ı oluşturabilir; `--no-deps` yabancı servisi başlatmak için değildir. Migration sadece doğrulanmış `gitpulse_db` üzerinde yapılır; Alembic ortamı bağlanmadan önce hedefi ve veritabanı kimliğini denetler, yanlış hedefte hiçbir şey değiştirmeden durur. `--rm` yalnız bu tek ephemeral GitPulse container'ını temizler; DB volume'üne dokunmaz.

### 5.2 Kontrol ve durum okuma

```bash
docker compose -p gitpulse-ai -f compose.yaml --project-directory . ps
docker compose -p gitpulse-ai -f compose.yaml --project-directory . logs --tail=100 backend
docker compose -p gitpulse-ai -f compose.yaml --project-directory . logs --tail=100 db
```

Loglar varsayılan olarak secret içermez; yine de paylaşmadan önce kontrol et. Uygulama `http://127.0.0.1:8001/` üzerinden frontend, `http://127.0.0.1:8001/api/health` üzerinden sağlık durumu sunmalıdır (güvenli alternatif port seçildiyse onu kullan).

### 5.3 Yalnız GitPulse servislerini durdurma ve yeniden başlatma

Sadece `scripts/check_isolation.py` başarılı ve kaynak sahipliği doğrulanmışsa:

```bash
docker compose -p gitpulse-ai -f compose.yaml --project-directory . stop
# Gerekli ise aynı ön kontrollerle yalnız GitPulse:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . start
```

- `stop` GitPulse'ın Compose servislerini durdurur; volume silmez. Bu komut **varsayılan olarak güvenli** değildir: proje adı doğru olsa bile kaynak sahipliği kontrolü şarttır.
- Backend yeniden başlatılırsa `sync_runs` içindeki sahipsiz `queued/running` kayıtları `interrupted` olarak güvenli işlenir; diğer projeler yeniden başlatılmaz.
- `restart: unless-stopped` Docker daemon yeniden başlarken yalnız kendi servisi için davranış tanımlar; paylaşımlı host kaynak tüketimini yine izle.
- Yabancı uygulama kaynaklarına müdahale etmeyi gerektiren hiçbir “repair” adımı otomatik çalışmaz.

## 6. Migration, şema ve veri kalıcılığı

### 6.1 Migration yaşam döngüsü

1. İlgili revision dosyasını ve planlanan DDL'yi oku; beklenmeyen `drop/rename`, veri silme veya rol değişimi var mı kontrol et.
2. `check_isolation.py` PASS; Compose, volume/network sahipliği doğru.
3. `GITPULSE_DB_*` kimlikleri ve runtime `current_database/current_user` doğrulansın.
4. Yalnız GitPulse `backend` container'ında `alembic upgrade head` uygulanır.
5. Revision, beklenen **10 tablo**, FK/UNIQUE/CHECK/indeksler ve `reports` immutable trigger'ı salt-okunur sorgularla doğrulanır.
6. Migration hatasında otomatik `alembic downgrade -1`, `DROP`, `TRUNCATE` veya DB/volume reset yok. Hata sebebini raporla; yalnız kontrollü GitPulse kurtarma planıyla ilerle.

### 6.2 Kalıcılık doğrulaması

- Public repo ekle → sync → kaynaklı rapor üret → kaydın `id` ve `data_cutoff_at` alanlarını doğrula.
- **Sadece GitPulse** backend/db stop/start et; veri ve eski raporların aynı kaldığını doğrula.
- Aynı raporu iki kez Markdown export et; byte-identical olmalı.
- Başka projelerin container durumunu ve volume/network listesini salt-okunur önce/sonra kıyasla; onların DB tablolarına bakma.
- PostgreSQL verileri `gitpulse-ai_gitpulse_pgdata` named volume'de saklanır; Compose uygulaması kapatılsa bile `stop` veri silmez.

### 6.3 Yedekleme

**Yalnız GitPulse DB, salt-okunur döküm.** Docker kaynak sahipliği doğrulandıktan sonra `pg_dump` normalde DB içeriğini değiştirmez. Yedek dosyası GitPulse'a ait yerel `backups/` klasöründe olmalı ve `.gitignore` ile hariç tutulmalı. Örnek:

```bash
# Repo kökünde; önce preflight PASS; backup klasörü GitPulse içinde.
# Bash kullanıldığında; mevcut dosyanın üzerine yazmayı engelle.
mkdir -p backups
umask 077
set -o noclobber
BACKUP="backups/gitpulse-$(date -u +%Y%m%dT%H%M%SZ).dump"
# Sadece doğrulanmış GitPulse db container'ından çıktı alınır:
docker compose -p gitpulse-ai -f compose.yaml --project-directory . exec -T db \
  pg_dump -U gitpulse_user -d gitpulse_db -Fc > "$BACKUP"
```

- Her yedek için yeni dosya adı kullan, komutun çıkış kodunu kontrol et; kısmi veya başarısız dökümü kullanılabilir yedek sayma. `noclobber` aynı isimde mevcut yedeğin üzerine yazmayı engeller. İçeriği gizli kabul et; gerçek test verilerini veya özel sohbetleri repoya commit etme.
- **Geri yükleme otomatik değil:** `pg_restore --clean` gibi destructive komutları mevcut projelerin DB'sine uygulama; restore yalnız önce sahipliği doğrulanmış **yeni veya boş GitPulse hedefi** ve gözden geçirilmiş kurtarma planı üzerinden yapılır.
- Başka bir uygulamaya ait backup, volume veya DB rolünü kaynak olarak kullanma.

## 7. İşletimsel sınırlar, çevre güvenliği ve gözlemlenebilirlik

### 7.1 Erişim yüzeyi

- Web API yalnız `127.0.0.1` üzerinde dinlenir; başka ağdan erişime açma. Container içinde server `0.0.0.0:8000` dinleyebilir; host bind **yalnız localhost** olmalıdır.
- Frontend aynı-origin; CORS genel olarak açılmaz. `POST` işlemleri same-origin `Origin` doğrulamasından geçer.
- GitHub upstream host `https://api.github.com`; yalnız okunur HTTP. Kullanıcı URL'sinden serbest host'a istek atma.
- LLM upstream yalnız yapılandırılmış sağlayıcı; modelin keyfî URL/socket/shell/SQL aracı çalıştırmasına izin verilmez.
- Secret'lar sadece backend environment; browser response/JS/static/log/Markdown export'ta gösterilmez.

### 7.2 Haricî servis arızası

| Hata | Doğru işletim davranışı |
|---|---|
| GitHub API 403/429 | Sınırlı retry/`Retry-After`, sync partial/failed, önceki veri kalıcı |
| GitHub timeout/5xx | Uygun hata kodu, aynı veri üzerinden sahte güncellik yok |
| Çok büyük repo/cap | `data_partial=true`, `missing_sections`/notes; sınırsız çekim yok |
| Seçili sağlayıcının anahtarı yok | Chat 503 `LLM_NOT_CONFIGURED`; diğer non-AI ekranlar çalışır |
| LLM başarısız rapor | Metrikler mevcutsa `partial_without_narrative`; tam AI raporu sanılmasın |
| Hatalı evidence | Backend doğrulamayı reddeder, uydurma kaynak linki yayınlanmaz |
| DB erişilemiyor/yanlış | `/api/health` 503; **yabancı DB'ye fallback yok** |
| Sync sırasında restart | Eski iş `interrupted`, mevcut veriler silinmez, yeni run ile tekrar |

### 7.3 Kaynak baskısı ve log bütçesi

- GitHub sync `GITPULSE_MAX_COMMITS=1000`, `GITPULSE_MAX_PRS=500`, `GITPULSE_MAX_ISSUES=500`, varsayılan 90 gün penceresi ile sınırlandırılır. Cap aşılırsa kapsam eksikliği ilan edilir.
- LLM'e en fazla `GITPULSE_MAX_EVIDENCE=25` kaynak; diff/token, request, concurrency, retry bütçeleri kod seviyesinde ayrı sınırlandırılır.
- Aynı anda makul sayıda sync/LLM çağrısı; agresif tarama veya limitsiz background iş yasak.
- Uygulama logları redakte, kısa ve yapılandırılmış; request ID/sync run ID gibi tanımlayıcı içerir. Token/DB bağlantı dizesi veya ham prompt log'u yok.
- Paylaşımlı host'un CPU/RAM/disk kullanımını gözlemle; GitPulse kaynak tüketimi diğer projeleri etkiliyorsa GitPulse iş yükünü azalt veya **yalnız GitPulse** servisini durdur. Yabancı projeye müdahale etme.

## 8. Hata giderme — güvenli karar ağacı

| Belirti | Önce salt-okunur kontrol | Güvenli sonraki adım | Yapılmayacak |
|---|---|---|---|
| Backend 8001 portu dolu | Port sahibi/meta kontrolü | GitPulse için boş başka `127.0.0.1` portu seç, preflight tekrar | Servisi kill/stop |
| `gitpulse-ai` projesi zaten var | Compose label + working dir kontrolü | Yalnız GitPulse sahipliği kanıtlanırsa devam | Mevcut projeyi overwrite |
| Volume aynı isimle var | Volume label ve beklenen owner | Belirsizse BLOCKED, raporla | Volume sil/rename |
| PostgreSQL bağlantısı reddedildi | GitPulse db health; user/DB adı kontrolü | Kendi container bağlantısını düzelt; identity guard | Host postgres'e fallback |
| `.env` parolası değiştirilmiş | Secret değerini ifşa etmeden config/DB auth kontrolü | Sahipliği doğrulanmış GitPulse rolünde planlı rotasyon | `down -v` |
| Migration hata verdi | Alembic revision ve DB hedefinin salt-okunur durumu | DDL'yi gözden geçir ve kontrollü düzelt | Drop/truncate/downgrade otomatiği |
| GitHub rate limit | `sync_runs` hata kodu / response headers | GitPulse sync'i beklet ve sınırlı retry | Global API spam |
| LLM yanıtı eksik/bozuk | Typed error, evidence validation sonucu | Güvenli fallback; model ayarlarını doğrula | Sahte kaynak üret |
| Eski rapor güncellendi | `reports` immutable trigger ve snapshot kontrolü | FAIL kabul, yalnız GitPulse kaynaklı düzeltme | Eski raporu otomatik yeniden yaz |
| Başka proje yavaşladı | GitPulse kaynak tüketimi gözlemi | Sadece GitPulse işini azalt/durdur | Yabancı container restart |
| Docker erişilemiyor | Socket/context erişim hatası | `BLOCKED`, statik/mock testlere dön | Global daemon reset |

## 9. Kullanıcıya gösterilecek kurulum ve çalışır durum doğrulaması

Sistemin gerçekten kurulduğu iddiası için aşağıdakilerin **uygulanmış ve doğrulanmış** olması gerekir:

- [ ] `gitpulse-ai` izolasyon script'i **PASS**; yalnız sahipliği doğrulanmış GitPulse kaynakları kullanılıyor.
- [ ] Docker context, Compose proje adı, port, volume/network ve DB hedefi doğrulanmış.
- [ ] PostgreSQL 16 ayrı internal `db:5432`, host DB portu **kapalı**.
- [ ] `gitpulse_db`/`gitpulse_user` ve `current_database()`/`current_user` kontrolleri geçiyor.
- [ ] Alembic migration 10 tablo ve immutable report kuralını yalnız kendi DB'sinde kuruyor.
- [ ] `/api/health` 200; frontend localhost üzerinden erişilebilir.
- [ ] Public repo import, sync, dashboard, timeline, compare, health çalışıyor.
- [ ] Chat kaynak ID doğrulaması ve geçmiş kaydı çalışıyor; model yoksa doğru hata.
- [ ] Rapor arşivi ve Markdown export değişmez; model yoksa doğru partial semantiği.
- [ ] Önce/sonra başka projelerin container/volume/network durumlarına GitPulse tarafından mutasyon yapılmadı.
- [ ] Test çıktıları `TEST_PLAN.md` uyarınca PASS/FAIL/BLOCKED/NOT_RUN ayrımıyla kaydedildi.
- [ ] README ve `.env.example` gerçek ortamla tutarlı, test edilmemiş komut “çalışıyor” diye yazılmıyor.

## 10. Geliştirme ajanının yürütme protokolü

1. Önce `ARCHITECTURE.md` → `docs/REQUIREMENTS.md` → `docs/DEVELOPMENT_RULES.md` → bu belgeyi oku; ilgili WP için ek sözleşmeleri incele.
2. Mevcut kodu, Docker kaynaklarını **yalnız gereken kadar ve salt-okunur** denetle; başka projenin sırlarını veya verisini inceleme.
3. Mutasyon gerektirmeyen uygulama kodu, DTO, fixture ve unit testleri preflight henüz yokken yazılabilir; **Docker start/build, migration veya canlı DB testi yapılmaz**.
4. `scripts/check_isolation.py` tasarla ve sahte Docker CLI yanıtlarıyla negatif testleri çalıştır; başka proje kaynaklarının tamamı için fail-closed olmalı.
5. Preflight script'i PASS + sahiplik doğrulaması olmadan GitPulse container/DB üzerinde bile çalıştırma, migration, yapılandırma veya test yazımı dışındaki mutasyon yok.
6. Kimliği doğrulanmış GitPulse kendi kaynaklarında kontrollü kurulum; gerçek API çağrı ve DB işlemlerini yalnız modüler servislerden yap.
7. `TEST_PLAN.md` ISO, DB, AI, API, E2E senaryolarını uygula; test edilmemiş şeyleri başarı gibi göstermeden raporla.
8. Her WP sonunda test/güvenlik durumunu ve değişen sözleşme dosyalarını kaydet; başka dosyalarda sessiz mimari sapma oluşturma.
9. Çakışan veya doğrulanamayan sahiplikte iş durumu `BLOCKED`; yabancı servise müdahale edip kendi işini bitirmeye çalışma.

## 11. Örnek güvenli işletim sonucu kaydı

```text
Target repository root: <verified GitPulse path>
Docker context: <verified local context identifier>
Compose project: gitpulse-ai
Compose file: compose.yaml
Ownership check: PASS|FAIL|BLOCKED
Port: 127.0.0.1:8001 (or documented free localhost alternative)
PostgreSQL: db:5432 / gitpulse_db / gitpulse_user
Database identity guard: PASS|FAIL|BLOCKED
Migration revision: <revision or NOT_RUN>
Health: PASS|FAIL|NOT_RUN
GitHub sync smoke: PASS|FAIL|BLOCKED|NOT_RUN
AI smoke: PASS|FAIL|BLOCKED|NOT_RUN
Other project mutation: NONE|DETECTED|UNKNOWN
Notes: <redacted, no secret values>
```

Kayıt, sahiplik/sağlık doğrulamasını anlatır; **başka projenin gizli servis veya veritabanı bilgilerini içermemelidir**. `UNKNOWN` sonucunda “hiçbir şeye dokunulmadı” garantisi verilmez; durum incelenmeden devam edilmez.

## 12. Resmî kaynaklar

- Docker Compose — Project name: https://docs.docker.com/compose/how-tos/project-name/
- Docker Compose — Networking: https://docs.docker.com/compose/how-tos/networking/
- Docker Compose — Volumes: https://docs.docker.com/reference/compose-file/volumes/
- Docker Compose — CLI: https://docs.docker.com/reference/cli/docker/compose/
- Docker Official PostgreSQL Image: https://hub.docker.com/_/postgres
- PostgreSQL 16 — `pg_dump`: https://www.postgresql.org/docs/16/app-pgdump.html
- SQLAlchemy 2 — `URL.create`: https://docs.sqlalchemy.org/en/20/core/engines.html#sqlalchemy.engine.URL.create
- Alembic documentation: https://alembic.sqlalchemy.org/en/latest/
- GitHub REST API: https://docs.github.com/en/rest
- FastAPI: https://fastapi.tiangolo.com/

> **Sabit ilke:** GitPulse AI'ı çalıştırmanın hiçbir aşaması, başka bir Docker/PostgreSQL projesinin servislerini veya verilerini değiştirmeye yetki vermez. Belirsizlikte dur, açıklama üret ve yalnız GitPulse'a ait güvenli düzeltmeyi öner.
