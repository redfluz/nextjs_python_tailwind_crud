# Redfluz CRUD - Python (FastAPI)

Admin panel with a Next.js frontend in `web/` and a FastAPI API in `api/`, backed by MariaDB/MySQL.

Same interface and API contract as the other Next.js samples (`nextjs-admin-csharp-tailwinds`, `nextjs-admin-go-tailwinds`, `nextjs-admin-js-tailwinds`, `nextjs-admin-kotlin-tailwinds`).

## Project structure

- `api/app/` - FastAPI application. Routers live in `api/app/routers/` (`auth.py`, `admin.py`, `messages.py`); shared auth, database, security and WebSocket code lives beside them.
- `api/Database/schema.sql` - database schema.
- `api/Seeding/seed.py` - demo roles, users and pages.
- `web/app/` - Next.js App Router pages (`users/`, `roles/`, `pages/`, `page-permissions/`, `messages/`, `activity/`, `profile/`, `login/`).
- `web/app/lib/` - API client and shared helpers.

## Local setup

Requirements: Python 3, Node.js 22+, and a MariaDB/MySQL database.

### macOS / Linux

```sh
# API
cd api
cp .env.example .env            # set DB_* and APP_KEY
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mysql -u USER -p DATABASE < Database/schema.sql
.venv/bin/python Seeding/seed.py
.venv/bin/uvicorn app.main:app --port 8000

# Web
cd ../web
npm install
npm run dev                    # http://localhost:3000
```

### Windows (PowerShell)

```powershell
# API
cd api
Copy-Item .env.example .env     # set DB_* and APP_KEY
py -3 -m venv .venv             # or: python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
Get-Content Database\schema.sql | mysql -u USER -p DATABASE
.venv\Scripts\python Seeding\seed.py
.venv\Scripts\uvicorn app.main:app --port 8000

# Web
cd ..\web
npm install
npm run dev                    # http://localhost:3000
```

Windows notes:

- PowerShell does not support `<` input redirection; `Get-Content ... | mysql ...` (above) imports the schema. In `cmd.exe` you can use `mysql -u USER -p DATABASE < Database\schema.sql`.
- If `mysql` is not on `PATH`, add the MySQL `bin` directory or import `Database/schema.sql` with a GUI client such as MySQL Workbench or HeidiSQL.
- Activate the virtualenv with `.venv\Scripts\Activate.ps1` if you prefer plain `pip`/`python`/`uvicorn` commands.

Environment variables:

- API (`api/.env`): `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASS`, `DB_NAME`, `APP_KEY`, `MESSAGE_UPLOAD_DIR`.
- Web (`web/.env.local`, optional): `FASTAPI_URL` (default `http://localhost:8000`) and `NEXT_PUBLIC_REALTIME_URL` (for example `ws://localhost:8000/ws/messages`).

Set `FASTAPI_URL` when the API runs elsewhere, and `NEXT_PUBLIC_REALTIME_URL` so the browser
opens the realtime sockets against FastAPI instead of a separate realtime server.

Seeded accounts use the password `password`:

| Role | Email |
| --- | --- |
| Administrator | `admin@example.com` |
| Content Manager | `manager@example.com` |
| Read Only | `viewer@example.com` |

The API also serves `GET /api/users/export/pdf` (reportlab) and the
`/ws/notifications` and `/ws/messages` WebSocket endpoints.

## Checks

```sh
# macOS / Linux
cd api && .venv/bin/python -m compileall app Seeding
cd web && npm run build
```

```powershell
# Windows (PowerShell)
cd api; .venv\Scripts\python -m compileall app Seeding
cd ..\web; npm run build
```
