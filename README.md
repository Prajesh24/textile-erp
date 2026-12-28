# Textile Mill ERP

Inventory, production, sales and accounting for a Nepal weaving mill (14 looms, VAT 13%, AD + BS dates).
Django 5 + DRF + PostgreSQL 16 backend, Next.js (App Router) + TypeScript frontend.

> Status: **All six phases complete**: masters, inventory ledger, production, purchases, sales, accounting, reports, dashboard, settings. See [docs/CHANGELOG.md](docs/CHANGELOG.md) and [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md). See [docs/CHANGELOG.md](docs/CHANGELOG.md).

## Layout

```
backend/    Django project (config/, apps/*)
frontend/   Next.js app
docker/     nginx config, backup script
docs/       ASSUMPTIONS.md, CHANGELOG.md
```

## Run with Docker (recommended)

```bash
cp .env.example .env
# edit .env: set DJANGO_SECRET_KEY and POSTGRES_PASSWORD (never commit .env)
docker compose up --build -d
docker compose exec backend python manage.py createsuperuser   # creates an Admin
```

Open <http://localhost> and sign in. API docs: <http://localhost/api/docs/>. Django admin: `/django-admin/`.

Optional demo data (users per role, masters, opening stock, 30 days of production, purchases, ~77 invoices with receipts and returns, expenses; **development only**, needs `DJANGO_DEBUG=1` or `--force`; safe to re-run):

```bash
docker compose exec backend python manage.py seed_demo --force
```

Services: `db` (Postgres 16), `backend` (gunicorn), `frontend` (Next standalone), `nginx` (port 80),
`backup` (daily `pg_dump` into `./backups`, keeps 30 days).

## Run without Docker (development)

Requirements: Python 3.12, Node 22, a local PostgreSQL 16.

```bash
# backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export POSTGRES_HOST=localhost POSTGRES_PASSWORD=... POSTGRES_USER=... POSTGRES_DB=...
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 8000

# frontend (second terminal)
cd frontend
npm install
BACKEND_URL=http://localhost:8000 npm run dev      # http://localhost:3000
```

## Tests and checks

```bash
cd backend  && pytest && ruff check . && ruff format --check .
cd frontend && npm run typecheck && npm run lint && npm run build
```

Backend tests need a reachable PostgreSQL (the `POSTGRES_*` variables above; the test database is created automatically).

## How authentication works

Django issues JWTs (`/api/auth/login|refresh|logout|me/`). The Next.js server acts as a backend-for-frontend:
it stores the tokens in **httpOnly cookies** and forwards browser calls from `/proxy/*` to Django with the
`Authorization` header, refreshing the access token transparently. Browser JavaScript never sees a token.
Permissions are enforced by DRF permission classes (`apps/accounts_users/permissions.py`); the role-to-module
matrix lives in `apps/accounts_users/roles.py` and the UI reads it from `/api/auth/me/`.

## Deploy

1. Provision a Linux VPS with Docker and the compose plugin.
2. Copy the repo, create `.env` from `.env.example` with strong secrets, set `DJANGO_ALLOWED_HOSTS` and
   `DJANGO_CSRF_TRUSTED_ORIGINS` to your domain.
3. Put TLS in front (e.g. Caddy/Certbot terminating HTTPS and proxying to nginx on port 80), then set
   `COOKIE_SECURE=1` so auth cookies are marked Secure.
4. `docker compose up --build -d`, then create the admin user as above.
5. Backups land in `./backups` (30 days kept). Copy them off the server regularly. To restore:
   `gunzip -c backups/<file>.sql.gz | docker compose exec -T db psql -U $POSTGRES_USER $POSTGRES_DB`.

## What is in the box

| Module | Highlights |
|---|---|
| Masters | Looms, fabric qualities/colors/variants, yarns, customers, suppliers, warehouses; deactivate, never delete |
| Inventory | Immutable stock ledger, weighted-average cost, opening stock, approved adjustments, transfers |
| Production | Loom board, shift entries that issue yarn and create costed rolls, maintenance log |
| Purchases | PO -> goods receipt -> invoice -> payment, all cancellable by reversal |
| Sales | Quotation -> order -> challan -> VAT invoice -> receipt, returns, credit-limit check, roll picker |
| Accounting | Double-entry journal, chart of accounts, vouchers, period lock, statements, VAT reports |
| Reports | 27 reports, each exportable to Excel and PDF; access by role |
| Admin | Settings (company, PAN, logo, numbering, rules), users, audit log |

Dates are shown in Bikram Sambat or AD (switch in the top bar). Money uses Nepali digit grouping (1,00,000.00).

## Demo logins (after `seed_demo`)

`demo_admin`, `demo_accountant`, `demo_sales`, `demo_store`, `demo_production`, all with password `Demo-pass-12345` (development only).

## Performance and integrity notes

* Every stock and money change is an append-only row; balances are derived and can be rebuilt (`rebuild_balances`).
* List endpoints are covered by query-count tests so they stay free of per-row queries.
* Daily database backups run in the `backup` service (30 days kept).
