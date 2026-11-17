# Running dev-gmail on your PC

Two ways: the **development setup** (live reload, for working on it) and the **production
image** (exactly what is deployed, with its own PostgreSQL in Docker).

## Production image (quickest)

Needs Docker Desktop.

```powershell
Copy-Item .env.example .env
cd backend; uv run python -m app.cli generate-key; cd ..   # paste it as ENCRYPTION_KEY in .env
docker compose up --build -d                               # http://localhost:8000
docker compose run --rm app python -m app.cli create-admin
```

Sign in at http://localhost:8000; the first sign-in sets up the authenticator. Stop with
`docker compose down` (add `-v` to delete its database and archive too).

## Development setup

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 24+ (at `C:\Program Files\nodejs`)
and PostgreSQL 15 running as the Windows service `postgresql-x64-15`.

1. **Database and `.env`** (once; asks for the `postgres` superuser password, creates the
   `dev_gmail` login and the `dev_gmail` and `dev_gmail_test` databases, writes `.env`):

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_database.ps1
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

Everything CI runs, in one go (needs `TEST_DATABASE_URL` in `.env`):

```powershell
scripts\check.ps1
```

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
