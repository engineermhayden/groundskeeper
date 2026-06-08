# Groundskeeper™ (v2)

Real-time, multi-tenant SaaS property management & maintenance operations
platform, a Hayden-Fisher Technologies Inc. product. Greenfield rebuild;
does **not** modify the `v1/` prototype.

## Stack
- Django 5.x + Django REST Framework + Django Channels (ASGI / Daphne)
- PostgreSQL 16 + PostGIS (GeoDjango)
- Redis (Channels layer + Celery broker/result)
- Celery + Celery Beat
- MinIO (S3-compatible object storage; AWS S3 in prod)
- Nginx gateway (the **only** exposed service)
- Tailwind CSS via CLI build (no CDN)

## Quick start (dev)
```bash
cp .env.example .env          # already provided for local dev
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```
Then open:
- App / landing: http://localhost:8080/
- Django admin:  http://localhost:8080/admin/  (admin@groundskeeper.test / changeme-admin)
- Health:        http://localhost:8080/healthz/

Only Nginx publishes a host port (`NGINX_PORT`, default `8080`). The database,
Redis, and MinIO are **not** exposed to the host. All persistent state uses
bind mounts under `./data/` (no named volumes).

## Production
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

## Entrypoint
`entrypoint.sh` runs on every web container start:
`makemigrations → migrate → collectstatic → seed_reference_data → seed_accounts`.

## Tailwind build
```bash
cd tailwind
npm install
npm run build      # outputs ../static/css/app.css
```

## Layout
- `groundskeeper/`, Django project (settings, asgi, wsgi, celery, urls)
- `core/`, `SoftDeleteModel` base, `NoCacheHTMLMiddleware`, seed commands, views
- `accounts/`, `Organization` (tenant), custom `User`, `Membership`
- `nginx/`, gateway config
- `tailwind/`, Tailwind CLI source + config
- `static/`, `templates/`, built assets + HTML shells
