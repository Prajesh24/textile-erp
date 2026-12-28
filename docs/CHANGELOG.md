# Changelog

## Unreleased: running, costs and printing

- `scripts/start.sh`, `stop.sh`, `backup.sh`. Database now lives in `.pgdata/` (permanent). A login agent starts the app; a daily 21:00 agent writes `backups/` (keeps 30). Restore: `gunzip -c backups/FILE.sql.gz | psql -h .pgdata -U textile textile_erp`.
- Border tax is paid at the border: setting "Border tax paid" books tax + VAT out of cash/bank (Dr goods-received, Dr input VAT). The supplier invoice no longer bills it.
- Landed cost: transport and border tax are added to the yarn's stock cost (per goods receipt, last receipt takes the remainder).
- Fabric qualities have a yarn recipe (warp/weft yarn, bags per 100 m). Adding rolls uses the yarn up and costs the rolls at the yarn's cost; untick "Use yarn from stock" to skip.
- Invoice "PDF" falls back to the print page (Save as PDF) when WeasyPrint's libraries are not installed.

## Phase 6 - Dashboard and polish (with Phases 3, 4 and 5, delivered together)

**Accounting core (Phase 5, built first)**
- Chart of accounts (44 default accounts for a weaving mill, tree), immutable double-entry `JournalEntry`/`JournalLine` (balanced, DB constraints, blocked update/delete), posting service with period lock and fiscal-year close, reversal, party-aware receivable/payable lines.
- Stock-driven postings: opening stock, goods receipts, production, adjustments, sales and returns all post to the books through one helper, so *Inventory - Raw Material* and *Inventory - Finished Goods* always equal the stock ledger.
- Expense, contra and manual journal vouchers; period lock and fiscal-year close/reopen (Admin); party opening balances.

**Purchases (Phase 3)**: purchase order -> goods receipt (stock in, books GRNI) -> invoice (from a receipt, or standalone expenses; input VAT) -> supplier payment with allocations; cancellation by reversal at every step.

**Sales (Phase 4)**: quotation -> sales order -> delivery challan (reserves rolls) -> invoice (issues rolls, revenue, VAT, COGS) -> receipt; cash sale in one step; credit-limit check (warn/block); sales returns with credit notes; Nepal-format VAT invoice, challan and credit note (BS + AD dates, amount in words, ORIGINAL/COPY marking, logo, PAN); roll picker; customer summary.

**Reports (27 in total)**: sales register, customer-wise, product-wise (margin hidden from Sales), receivables ageing, customer statement; trial balance, general ledger, day/cash/bank book, profit and loss, balance sheet, payables ageing; VAT sales register, purchase register and summary. JSON, Excel and PDF; access by role.

**Dashboard**: role-aware sections (production, stock with top qualities/colors, low stock, sales today/month/fiscal year with BS month chart, receivables and overdue customers, payables due, cash and bank, gross profit).

**Polish**: Settings page (company, PAN, logo, VAT, numbering prefixes, negative-stock and credit-limit rules); audit-log viewer (Admin) with filters and Excel; user management UI; BS/AD toggle and BS date display throughout; query-count tests on list endpoints; `seed_demo` now also creates owner capital, purchases, ~77 invoices (credit, cash, via delivery), receipts, credit notes, expense vouchers and bank transfers.

**Verified**
- Backend: `pytest` **329 passed** (real PostgreSQL 16), ruff clean. Includes hand-worked statements (trial balance, balance sheet, P&L, VAT, ledgers, ageing), books-equal-stock invariants after every operation including cancellations, credit limits, reservations, returns, role matrices, dashboards, settings validation, audit API and query budgets.
- Frontend: typecheck, lint, Prettier and production build clean. BS<->AD conversion checked against the backend library on 4,150 dates (0 mismatches).
- Headless Chrome, three suites: **47** checks for purchases, vouchers, statements, sales (roll picker, invoice, print, receipt, return, quotation, delivery), settings, users, audit, BS/AD toggle and role lockouts; **18** inventory; **17** production. All passing.
- Bugs found by tests and fixed during this work: stale roll status accepted into a second delivery; Excel export crashed on JSON values; expense form posted `lines` instead of `items`; duplicate-seed and rounding slips in `seed_demo`.
- **Not verified:** real PDF generation and `docker compose up` (see docs/ASSUMPTIONS.md).

## Phase 2 - Production

**Added (backend)**
- `production`: `ProductionEntry` (loom, shift, operator, fabric, destination warehouse, efficiency %, downtime), roll lines, yarn lines, `LoomMaintenanceLog`. One entry per loom/date/shift (DB constraint, ignoring cancelled).
- Services: create/edit draft, **confirm** (issues yarn, creates numbered rolls, costs them from the yarn value), **cancel by reversal** (restores yarn, voids rolls, blocked if a roll was sold/moved/written off).
- API: entries (filters, search, Excel), maintenance log (soft delete), loom board with today's output. Cost fields hidden from Production/Sales roles (API, export, reports).
- Reports: daily production per loom, monthly production per loom, loom efficiency and downtime (incl. maintenance), yarn consumption vs output (kg/m), quality grade summary (A/B/Reject %).
- `FabricRoll` now links to its production entry and has a `void` status. `seed_demo` adds ~580 confirmed entries over 30 days plus maintenance history.

**Added (frontend)**
- Production section: loom board (14 tiles, status dropdown, today's meters), entries list with draft/confirm/cancel flow and a line-item form with live totals, maintenance log, five production reports in the report viewer.

**Verified**
- Backend: `pytest` 148 passed (real PostgreSQL 16), ruff clean. Covers costing and value conservation, atomic confirm, reversal, slot uniqueness, permissions, cost hiding, every production report's numbers, seed consistency (no negative stock, cache equals ledger).
- Frontend: typecheck, lint and production build clean.
- Headless Chrome: 17 production checks (board, status change, entry draft -> confirm with roll numbers, cost hidden for Production and visible for Admin, admin reversal, maintenance, reports, role lockout) plus the 18 Phase 1 checks re-run with no regressions.
- **Not verified:** PDF generation and `docker compose up` (as before).
- Bugs found by tests and fixed: DRF's auto-generated uniqueness validator ignored the "cancelled frees the slot" rule; `seed_demo` crashed when other raw materials existed.

## Phase 1 - Masters and inventory

**Added (backend)**
- `masters`: Unit (seeded kg/meter/roll/piece/liter), Warehouse, Loom, FabricQuality, Color, FabricVariant (auto SKU, unique quality x color), RawMaterial, Customer, Supplier, Employee. CRUD with search, filters, sorting, pagination (`page_size`), `?export=xlsx`, soft delete (deactivate), audit log, per-role write permissions.
- `inventory`: immutable `StockMovement` ledger (DB check constraints + blocked update/delete), derived `StockBalance` cache (rebuildable), `FabricRoll`, weighted-average cost, negative-stock guard (setting), `select_for_update` locking, reversal movements.
- Opening stock; stock adjustments (pending -> Admin approve/reject -> cancel by reversal); stock transfers (draft -> post -> cancel by reversal) for raw material and whole rolls.
- `reports`: stock summary (quality x color), roll-wise list with age, raw material stock, stock ledger with running balance, low stock, ageing/slow-moving; JSON, Excel and PDF output; valuation columns hidden from Sales/Production.
- `core`: pagination class, audit mixin, Excel/PDF export helpers, Django-to-HTTP-400 error mapping, money helpers.
- `seed_demo` now creates 14 looms, 3 warehouses, 5 qualities, 8 colors (40 variants), 5 yarns, 5 customers, 3 suppliers, employees and opening stock (re-runnable).

**Added (frontend)**
- Config-driven master pages for all 10 masters (list, search, filters, sort, paging, Excel, create/edit form with Zod validation, deactivate with confirmation).
- Inventory: overview with stock tiles and summary, fabric rolls, stock ledger, opening stock form, adjustments and transfers (line-item forms, detail dialog, approve/reject/post/cancel with confirmation).
- Reports index and a generic report viewer (filters, table, totals, print, Excel, PDF).
- Server-side module guards on pages (404 for roles without access).

**Verified**
- Backend: `pytest` 111 passed (real PostgreSQL 16), ruff clean. Covers weighted-average cost, rounding, negative stock, immutability, reversal, approval flow, transfers, report numbers, role-based value hiding, Excel export.
- Frontend: typecheck, lint and production build clean.
- Headless Chrome end-to-end run (18 checks) across Store, Admin and Sales roles: master create with validation, sorting, adjustment submit and Admin approval, transfer draft and post, ledger, reports, role-based hiding, sign out. It found and fixed one bug (page routes were not module-guarded).
- **Not verified:** PDF generation (needs pango; unavailable here) and `docker compose up`.

## Phase 0 - Setup, auth, roles, layout

**Added**
- Repo structure: `backend/`, `frontend/`, `docker/`, `docs/`; `docker-compose.yml` (db, backend, frontend, nginx, backup); `.env.example`.
- Django 5.2 project with split settings (dev/prod), env-based config, DRF, simplejwt, django-filter, drf-spectacular (`/api/docs/`), WhiteNoise, ruff and pytest config.
- `accounts_users`: custom `User` with 5 roles, module-access matrix, JWT login/refresh/logout/me, admin-only user API (create/update/deactivate, audited), `HasModuleAccess` / `IsAdminRole` permission classes.
- `core`: `AuditLog` (immutable), `FiscalYear` (Shrawan-based, overlap and single-current constraints), `DocumentSequence` + `next_document_number()` (atomic, per fiscal year, configurable prefixes), `AppSetting` singleton, BS/AD helpers, `/api/core/{health,context,settings,fiscal-years}/`.
- Empty app packages for `masters`, `inventory`, `production`, `purchases`, `sales`, `accounting`, `reports`.
- `manage.py seed_demo` (Phase 0 scope: one user per role + current fiscal year; dev only).
- Next.js 15 / TypeScript / Tailwind / shadcn-style UI primitives / TanStack Query / React Hook Form + Zod: login page, cookie-based session via BFF routes, role-aware grouped sidebar, topbar with BS date and fiscal year, dashboard placeholder, module placeholders, read-only users list.
- Daily `pg_dump` backup script (30-day retention) and `backup` compose service.
- README, `docs/ASSUMPTIONS.md`.

**Verified**
- `pytest`: 41 passed (real PostgreSQL 16). `ruff check` and `ruff format --check` clean.
- Frontend: `tsc --noEmit`, `next lint`, `next build` clean.
- End-to-end run (Django + `next start`): unauthenticated redirect, bad login, httpOnly cookies, silent refresh, role-filtered UI, API 403 / page 404 for unauthorized modules, logout revoking the session.
- **Not verified:** `docker compose up` (Docker not available where this was built).
