# CatchLedger

**A Catch Recording and Sales Management System for a Fishermen's Cooperative**

**Live deployment:** https://catchledger-bucton-jacob-g2.onrender.com *(fill in with your actual Render URL once deployed)*

Full-stack Django (templates + Bootstrap 5) with PostgreSQL / Supabase.
This repository contains **Phase 1: the Account feature**, **Phase 2: Catch Delivery Recording** (the core
feature), **Phase 3: hardening**, and **Phase 4: deployment**.

## Test accounts (deployed site)

| Role | Username | Password |
|---|---|---|
| Manager | `demo_manager` | `Demo-Pass-12345` |
| Cashier | `demo_cashier` | `Demo-Pass-12345` |
| Recorder | `demo_recorder` | `Demo-Pass-12345` |

Sample fishers, boats, species, and price rates are already seeded so the core feature (Catch Delivery Recording)
can be tried immediately after logging in as `demo_recorder` or `demo_manager`.

## Deployment (Render)

Deployed from the `main` branch. Steps followed:

1. Created a free **Web Service** on [Render](https://render.com), connected to this GitHub repository, branch `main`.
2. **Build Command:** `./build.sh` (installs dependencies, runs `collectstatic`, runs `migrate`).
3. **Start Command:** `gunicorn config.wsgi:application --log-file -` (same as the `Procfile`).
4. Set these **Environment Variables** on Render (never committed to git):
   - `DJANGO_SECRET_KEY` - a fresh random value, different from the one in local `.env`
   - `DJANGO_DEBUG` = `False`
   - `DJANGO_ALLOWED_HOSTS` = the Render-assigned domain, e.g. `catchledger-bucton-jacob-g2.onrender.com`
   - `DJANGO_CSRF_TRUSTED_ORIGINS` = `https://catchledger-bucton-jacob-g2.onrender.com` (same host, with scheme)
   - `DATABASE_URL` = the Supabase **session pooler** connection string (port 5432)
   - `DATABASE_SSLMODE` = `require`
5. Deployed. Render runs the build command (migrations included), then starts gunicorn.
6. One-time only: opened Render's **Shell** tab for the service and ran
   `DJANGO_ALLOW_SEED_DEMO_USERS=true python manage.py seed_demo_users` followed by
   `python manage.py seed_catch_data`, to create the three test accounts and sample data above. This
   override variable was only set for that one command and is not part of the service's standing environment
   variables.
7. Verified on the live URL: HTTPS loads with no login wall, all three test accounts work, the core feature
   (recording/viewing/editing/voiding a delivery) works end to end, and an invalid URL shows the custom 404
   page, not a Django debug page.

### Known limitation of this free-tier deployment

Render's free web-service filesystem is **ephemeral**: anything written to disk after a deploy (specifically,
profile photos uploaded through the User Profile feature) is lost on the next redeploy or restart. This does not
affect the core feature, since delivery data lives in Supabase/PostgreSQL, not on Render's filesystem. A real
production deployment would point `MEDIA_ROOT` at object storage (e.g. Supabase Storage or S3) instead; this is
noted as future work in the Final SRS.

## Phase 2 - Core Feature: Catch Delivery Recording

Every landing is logged once, as a **Delivery** (fisher, boat, date/time) with one or more **DeliveryItem** lines
(species, grade, weight). The price per kilogram is looked up automatically from the price rate in effect on the
landing date and copied onto the item, so later price changes never alter past records (SDD BR-15, BR-16).

| Requirement | Where |
|---|---|
| Models with real relationships (Fisher, Boat, Species, PriceRate, Delivery, DeliveryItem, AuditLog) | `deliveries/models.py` |
| Create a delivery with one or more items, through the UI | `/deliveries/new/` - Recorder or Manager only (BR-06) |
| Read / search deliveries | `/deliveries/` - all three roles can view (filter by fisher name and date range) |
| Update a delivery | `/deliveries/<id>/edit/` - Recorder same calendar day only, Manager any time (BR-07) |
| Delete (as Void, never hard-deleted) | `/deliveries/<id>/void/` - Manager only, reason required, kept for audit (BR-25) |
| Validation | No future landing date (BR-18); weight 0-5,000 kg (BR-19); no duplicate species+grade in one delivery (BR-20); a price rate must exist for the species/grade/date or the item is rejected (BR-15) |
| Tied to Account feature | Every delivery stores `recorded_by` (FK to User); only logged-in Recorders/Managers can create one |
| Role-based access | Enforced with the same `@role_required` decorator from Phase 1; Cashiers can view but not create/edit |
| Auto-generated delivery number | `DLV-YYYYMMDD-NNN`, unique, never reused (BR-21) |
| Audit trail | Create/Update/Void actions on a delivery are written to `AuditLog` (BR-50) |

Master data (Fisher, Boat, Species, PriceRate) can be entered and maintained at `/admin/` for now, by any Manager
account including `demo_manager` (fixed in PD3, ISS-02); a dedicated
Manager-facing UI for these is planned for the next increment (see completion report, Remaining Tasks).

To try it with sample data:

```bash
python manage.py seed_demo_users    # demo_manager / demo_cashier / demo_recorder
python manage.py seed_catch_data    # sample fishers, boats, species and price rates
```

## Phase 1 - Account feature

| Requirement | Where |
|---|---|
| Registration with validation (required fields, email format, unique username **and** email, password confirmation) | `accounts/forms.py` (`RegistrationForm`), `accounts/views.py` (`register`) |
| Passwords hashed with Django's built-in auth (PBKDF2-SHA256) | `AUTH_USER_MODEL = accounts.User`, never stored in plain text |
| Login / logout with messages; invalid credentials show an error | `CatchLedgerLoginView`, `CatchLedgerLogoutView` (logout is POST-only) |
| Protected pages -> redirect to login | `@login_required` / `@role_required` in `accounts/decorators.py` |
| Role-based dashboards (Recorder, Cashier, Manager) | `dashboard_recorder`, `dashboard_cashier`, `dashboard_manager` |
| A user cannot open another role's dashboard by URL | `@role_required` returns **403 Access denied** |
| Profile: view and update own details (name, email, contact number, photo) | `/accounts/profile/`, `/accounts/profile/edit/` - no user id in the URL, so only your own profile is reachable |
| Change password | `/accounts/password/change/` |
| Manager user management (change role, deactivate) | `/accounts/manage/users/` (Manager only) |

### Roles (from the SDD)

| Role | Dashboard | Notes |
|---|---|---|
| **Recorder** | `/accounts/dashboard/recorder/` | Landing-site encoder |
| **Cashier** | `/accounts/dashboard/cashier/` | Sales, payments, advances, payouts |
| **Manager** | `/accounts/dashboard/manager/` | Also manages users |

* After login, `/accounts/dashboard/` sends each user to the dashboard for their role.
* **Registration** offers *Recorder* or *Cashier* only. The **Manager** role can never be self-assigned (SDD rule BR-03): it is given by an existing Manager on the *Manage users* page, or by `createsuperuser` for the first Manager.
* A Manager cannot demote or deactivate their own account (prevents lock-out).

## Setup

Requirements: Python 3.11+ and a PostgreSQL database (local or Supabase).

```bash
# 1. Clone and enter the project
git clone <your-repo-url>
cd <your-repo-folder>

# 2. Virtual environment + dependencies
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 3. Configure the environment
cp .env.example .env              # Windows: copy .env.example .env
#    then edit .env: DJANGO_SECRET_KEY and DATABASE_URL

# 4. Create the database tables
python manage.py migrate

# 5. Create the first Manager (superuser accounts get the Manager role)
python manage.py createsuperuser

#    ...or create one demo account per role for testing (DEBUG only):
python manage.py seed_demo_users   # demo_manager / demo_cashier / demo_recorder

# 6. Run
python manage.py runserver
```

Open <http://127.0.0.1:8000/>.

### Local PostgreSQL

```sql
CREATE USER catchledger WITH PASSWORD 'your_password' CREATEDB;
CREATE DATABASE catchledger OWNER catchledger;
```

`.env`: `DATABASE_URL=postgres://catchledger:your_password@localhost:5432/catchledger`

### Supabase

Supabase is PostgreSQL. In the dashboard open *Project Settings -> Database -> Connection string (URI)* and put it in `.env`:

```
DATABASE_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
DATABASE_SSLMODE=require
```

The project **refuses to start without `DATABASE_URL`** and rejects non-PostgreSQL URLs: there is no SQLite fallback.

## Tests (PD3 hardening)

Run the whole suite with:

```bash
python manage.py test
```

or just one app at a time:

```bash
python manage.py test accounts
python manage.py test deliveries
```

66 tests total: 41 for the `accounts` app (registration validation, password hashing, login/logout, protected
pages, role isolation, user management, and profile editing, including the rule that a user cannot view or edit
another user's account by changing the ID in the URL), and 25 for the `deliveries` core feature, covering:

- **Valid input** - creating a delivery, voiding one, editing any time as Manager, viewing the list as every role
- **Invalid input** - future landing dates, out-of-range weight, zero weight, a missing price rate, duplicate
  species/grade in one delivery, a delivery with no items, a reason under 5 characters when voiding
- **Login required** - every core-feature view redirects an anonymous user to the login page
- **Blocked access by ID/role** - a Recorder cannot edit past the same-day window by typing another delivery's ID
  in the URL; a Cashier cannot create, edit, or void a delivery by posting straight to the URL, even though the
  buttons are hidden from them in the template
- **Regression tests for every PD2 fix** - ISS-01 (editing a delivery no longer re-prices unchanged items), ISS-02
  (a Manager account has staff + scoped admin permissions, not a full superuser), ISS-04 (searching a fisher's
  full name matches), ISS-05 (the same-day edit check uses local time, not UTC), and ISS-06 (edits write
  field-level audit entries with old/new values)
- An invalid or nonexistent ID returns a clean 404 instead of crashing (`get_object_or_404` throughout)

These run against PostgreSQL; the database user needs the `CREATEDB` privilege so Django can create `test_<name>`.
If you're on Supabase and the pooler user lacks that privilege, see `ALTER USER ... CREATEDB;` in the
troubleshooting notes further down, or run the tests against a local PostgreSQL instance instead.

### Custom error pages

With `DJANGO_DEBUG=False` in `.env`, an invalid URL or a bad/missing record ID shows a styled 404 or 500 page
(`templates/404.html`, `templates/500.html`) instead of Django's debug traceback. This was verified directly
against `DEBUG=False`, not just assumed from the templates existing.

## Project structure

```
config/                 Django settings (env-driven), root URLs
accounts/               Account feature: User model, forms, views, tests
  management/commands/  seed_demo_users
deliveries/              Core feature: Fisher, Boat, Species, PriceRate, Delivery, DeliveryItem, AuditLog
  management/commands/  seed_catch_data
templates/              base layout, partials, account pages, delivery pages, 403 page
static/css/             Theme (navy/teal)
requirements.txt        Pinned dependencies
.env.example            Template for secrets (copy to .env; .env is git-ignored)
```

## Security notes

* Secrets and DB credentials live only in `.env` (git-ignored). Never commit it.
* CSRF protection on every form; logout requires POST.
* Profile photo uploads must be real images up to 2 MB.
* With `DJANGO_DEBUG=False`, session and CSRF cookies are marked Secure.
