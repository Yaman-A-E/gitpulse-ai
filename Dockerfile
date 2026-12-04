# GitPulse AI backend imajı.
#
# - Taban imaj sürüm + digest ile sabittir (sessizce değişemez; çok mimarili: amd64/arm64).
# - Bağımlılıklar yalnız hash'li requirements.lock dosyasından kurulur.
# - Uygulama ayrıcalıksız kullanıcıyla çalışır; .env ve yerel dosyalar imaja girmez
#   (.dockerignore yalnız app/, migrations/, alembic.ini ve requirements.lock'a izin verir).
# - Açılışta veritabanı migration'ı ÇALIŞTIRILMAZ (docs/DEPLOYMENT.md §4.1). Migration,
#   ön kontrol PASS olduktan sonra elle ve yalnız geçici bir GitPulse backend
#   container'ında çalıştırılır: "... run --rm --no-deps backend python -m alembic upgrade head".
FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app

RUN groupadd --system --gid 10001 gitpulse \
    && useradd --system --uid 10001 --gid gitpulse --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin gitpulse

COPY requirements.lock ./
RUN python -m pip install --no-deps --require-hashes -r requirements.lock

COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations

USER 10001:10001

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
