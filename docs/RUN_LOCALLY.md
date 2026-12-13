# Running dev-gmail on your PC

Two ways: the **development setup** (live reload, for working on it) and the **production
image** (exactly what is deployed, with its own PostgreSQL in Docker). To run your own copy on
a server instead, see [SELF_HOSTING.md](SELF_HOSTING.md).

Commands are shown for PowerShell on Windows, where the author works; on macOS or Linux use the
same commands in your shell (`cp` for `Copy-Item`, `/` for `\`).

## Production image (quickest)

Needs Docker (Docker Desktop on Windows or macOS).

```powershell
Copy-Item .env.example .env
# a new ENCRYPTION_KEY: paste it into .env
docker run --rm python:3.12-alpine python -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
docker compose up --build -d                               # http://localhost:8000
docker compose run --rm app python -m app.cli create-admin
```

Gmail on `http://localhost:8000` also needs the Google client ([GOOGLE_SETUP.md](GOOGLE_SETUP.md))
with the redirect URI `http://localhost:8000/api/gmail/oauth/callback`.

Sign in at http://localhost:8000; the first sign-in sets up the authenticator. Stop with
`docker compose down` (add `-v` to delete its database and archive too).

## Development setup

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 24+ and PostgreSQL 15 or newer.

1. **Database and `.env`** (once). On Windows, with PostgreSQL as the service
   `postgresql-x64-15`, this asks for the `postgres` superuser password, creates the
   `dev_gmail` login and the `dev_gmail` and `dev_gmail_test` databases, and writes `.env`:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_database.ps1
   ```

   Anywhere else, create them with [scripts/create_database.sql](../scripts/create_database.sql)
   and write `.env` from `.env.example` (`DATABASE_URL`, `TEST_DATABASE_URL` with that
   password, a new `ENCRYPTION_KEY` as above, `SESSION_COOKIE_SECURE=false`):

   ```bash
   psql -U postgres -h localhost -v pw="'<a password>'" -f scripts/create_database.sql
   cp .env.example .env
   ```

2. **Backend**:

   ```powershell
   cd backend
   uv sync
   uv run alembic upgrade head
   uv run python -m app.cli create-admin
   uv run uvicorn app.main:app --reload --port 8000    # API docs: http://localhost:8000/api/docs
   ```

3. **Frontend**, in a second window:

   ```powershell
   cd frontend
   npm ci
   npm run dev                                          # http://localhost:5173
   ```

Open http://localhost:5173 (it forwards `/api` to port 8000).

## Checks

Everything CI runs, in one go (needs `TEST_DATABASE_URL` in `.env`; PowerShell, so Windows, or
`pwsh` elsewhere):

```powershell
scripts\check.ps1
```

Or run the parts yourself:

| Part | Commands |
|---|---|
| Backend (`backend`) | `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` |
| Frontend (`frontend`) | `npm run lint`, `npm run typecheck`, `npm test`, `npm run format:check`, `npm run build` |

## Troubleshooting

| Problem | Fix |
|---|---|
| `encryption_key ... at least 44 characters` | Set `ENCRYPTION_KEY` in `.env` (`uv run python -m app.cli generate-key`) |
| Signed in, then signed straight out | `SESSION_COOKIE_SECURE=false` in `.env` for plain `http://localhost` |
| `Too many failed attempts` | Wait 15 minutes, or `reset-password` |
| Lost the authenticator | `uv run python -m app.cli reset-totp`, then sign in again |
| Tests: `Set TEST_DATABASE_URL` | Add it to `.env` (a separate database: the tests empty it) |
