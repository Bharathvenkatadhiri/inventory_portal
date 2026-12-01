# --- The signed-in app (frontend/), built once into static files -----------------
FROM node:20-alpine AS frontend
WORKDIR /frontend
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
COPY frontend/apps/web/package.json apps/web/
COPY frontend/packages/api/package.json packages/api/
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# --- Django ------------------------------------------------------------------------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# postgresql-client-16 from the PostgreSQL project's own repository: pg_dump and
# pg_restore must match the server's major version (backup_database, restore_database).
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev curl ca-certificates \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

# Production images get the app's packages only; the dev stack builds with
# REQUIREMENTS=requirements-dev.txt (docker-compose.override.yml) for pytest and linters.
ARG REQUIREMENTS=requirements.txt
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY . .
# Served at /app/ (organizations.views.app_shell) and /static/app/.
COPY --from=frontend /frontend/apps/web/dist /app/frontend/apps/web/dist

# Run as an unprivileged user. media/ and staticfiles/ belong to it, so a named
# volume mounted there starts out writable by it.
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin makesetu \
    && mkdir -p /app/media /app/staticfiles \
    && chown -R makesetu:makesetu /app/media /app/staticfiles
USER makesetu

EXPOSE 8000

# For plain `docker run`; the compose files set their own.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# Workers, threads and bind address: see gunicorn.conf.py.
CMD ["gunicorn", "core.wsgi:application"]
