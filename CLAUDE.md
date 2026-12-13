# dev-gmail (Mail Tidy)

A private website for the owner's one Gmail mailbox: analyse it, tidy it with rules (move to
Bin, archive, label), and archive chosen emails with their attachments on the owner's server.
Repository `glitchau/dev-gmail` (MIT; anyone may run their own copy: docs/SELF_HOSTING.md);
the author's copy is deployed as https://gmail.mattclout.dev.

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 (sync, psycopg 3), Alembic, PostgreSQL; uv.
  Frontend: React 19 + TypeScript + Vite + Tailwind 4, TanStack Query, React Router, lucide icons.
  One Docker image serves both (D-003).
- Status: phases 1 to 6 done (foundation; Gmail connect, sync, analysis; rules and
  activity; the archive; AI categories and polish; Mail page, reader, one-off actions, charts
  and rule ideas), then background jobs with Stop, the Stats page, one task queue, sync
  frequency in Settings, pausing the AI categories, rule run progress and the analysis of
  sent mail, rule previews in the background, "All except" for a sender, and a rule for every sender, kept senders in their Keep rule only, Reconnect Gmail, public privacy and terms pages, the PC worker restarting itself, Sync and run rules, ready for a public repository (D-032 to D-047). Next work is whatever
  the owner asks for.
- This repository works on its own: it never refers to the deployment repository in code, build
  or configuration (D-001).

## Start of every session

1. Read this file, [docs/ROADMAP.md](docs/ROADMAP.md) and [docs/DECISIONS.md](docs/DECISIONS.md).
2. Then what the task needs: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (sign-in, Gmail API
   use, rules, archive, AI categories, tables), [docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md),
   [docs/AI_CATEGORIES.md](docs/AI_CATEGORIES.md) (the worker on the owner's PC),
   [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md), [docs/DEPLOY.md](docs/DEPLOY.md).

## Commands

Node is at `C:\Program Files\nodejs` (Git Bash: `export PATH="/c/Program Files/nodejs:$PATH"`).

| Task | Command (from the folder shown) |
|---|---|
| Every check (as CI) | repo root: `scripts\check.ps1` |
| Backend tests | `backend`: `uv run pytest` (needs `TEST_DATABASE_URL`; the tests empty that database) |
| Backend lint / format | `backend`: `uv run ruff check .` / `uv run ruff format .` |
| Run API (dev) | `backend`: `uv run uvicorn app.main:app --reload --port 8000` |
| New migration | `backend`: `uv run alembic revision --autogenerate -m "<what>"`, review it, `uv run alembic upgrade head`; `uv run alembic check` must then say nothing to do |
| Frontend checks | `frontend`: `npm run lint`, `npm run typecheck`, `npm test`, `npm run format:check`, `npm run build` |
| Run UI (dev) | `frontend`: `npm run dev` (http://localhost:5173, forwards `/api` to :8000) |
| Production image | repo root: `docker compose up --build` (its own PostgreSQL; http://localhost:8000) |
| Gmail in tests | `backend/tests/fake_gmail.py`: `FakeGmail` has `GmailClient`'s methods; patch `app.gmail.sync.make_client`. Tests never call Google |
| Admin commands | `backend`: `uv run python -m app.cli create-admin` / `reset-password` / `reset-totp` / `generate-key` |

All checks pass before a commit. Tests without a local database: start a throwaway
`postgres:17-alpine` container and point `TEST_DATABASE_URL` at it.

## Conventions

- **Every protected route depends on `require_admin`** (`app/security/sessions.py`), which also
  checks the CSRF header on writes. Only `/api/health`, the sign-in routes and the plain pages `/about`, `/privacy` and `/terms`
  (D-044; keep the privacy policy true to what the app does with Gmail data) are public. The
  exception is `/api/worker/*`, for the AI worker on the owner's PC: `require_worker`
  (`app/api/categories.py`), a bearer key stored hashed; never the admin cookie (D-022).
- **The worker (`app/worker/`) runs on the owner's PC, not the server**: it must not import
  `app.config` or anything needing the database. Email text it receives is never stored; only
  the category, confidence and model are (D-021).
- **The server calls no one but Google**, except the RFC 8058 one-click unsubscribe POST, which
  goes only through `app/unsubscribe.py` (https, public addresses, no redirects; D-024).
- **Gmail:** scope `gmail.modify` only. Deleting is always `trash` (move to Bin), never
  `messages.delete` (D-004). Sync metadata, not bodies, unless a feature needs the body.
- **Rules never act without a preview and approval** (a Keep rule never acts, so needs
  neither, D-041) of their exact definition (D-006,
  D-014), never on starred mail, and never on more than 500 emails without asking. Every
  run is logged in `rule_runs` / `rule_run_items` and `audit_events`. Rules match with
  Gmail's search (D-013): extend `app/rules/definition.py` and `tests/fake_gmail.py`
  together.
- **Archive files are written once and never changed** (D-007, D-017): `app/archive/store.py`
  saves, re-reads and hashes the copy before the Gmail copy is binned or labelled, and checks
  an already-saved file's hash instead of writing it again. Only finished files are under
  `DATA_DIR/archive/` (downloads in progress are in `DATA_DIR/tmp/`). Attachments stay inside
  the `.eml`; `app/archive/mime.py` finds and decodes them by byte offset. Nothing reads a whole
  email into memory (256 MB container).
- **Email HTML is shown only through `/api/archive/messages/{id}/html` or
  `/api/mail/{id}/html`** with the strict CSP of `app/archive/render.py` and in the sandboxed
  `<iframe>` (D-018, D-027). Attachments are always downloads, never shown.
- **Nothing slow runs inside a request** (nginx stops waiting at 60 s): Gmail searches and
  loops over many emails run in the queue or, for rule previews, a background thread the page
  polls (D-039).
- **Acting on mail outside rules goes through `app/mail/actions.py`** (one background job, a
  preview count the confirmation must match, starred left alone unless picked; D-028). Never
  a synchronous loop over many emails in a request: nginx cuts requests at 60 s.
- **Mailbox tasks go through the queue** (`app/tasks.py`, D-034): syncs, one-off actions,
  archive jobs and rule runs are enqueued, then `tasks.kick()`; never started in a request or
  refused because something else runs. Tests run queued tasks inline (`tasks.INLINE`).
- **Charts** use only the `--chart-*` / `--seq-*` tokens in `index.css` (validated colours,
  D-031) and `src/components/charts.tsx`; text on a coloured fill is white or near-black.
- Secrets kept in the database (TOTP secret, Gmail token) go through `app/security/crypto.py`.
- Settings are environment variables: add each new one to `app/config.py`, `.env.example` (with
  a comment) and, if production needs it, docs/DEPLOY.md, and tell the owner it must be added to
  the production settings.
- Schema changes are Alembic migrations that also downgrade.
- Python: ruff (line length 100), type hints. TypeScript: strict, ESLint, Prettier (100).
- Frontend: call the API only through `src/lib/api.ts`; build UI from `src/components/ui` with
  the theme's semantic colour tokens (`bg-card`, `text-muted-foreground`, `bg-primary`...),
  never raw palette colours, so dark and light stay consistent (D-008). No CDN assets.
- Work on a branch and merge into `main` through a pull request; `main` is what gets deployed.
- **Other people run their own copies** (D-047): no owner-specific addresses in code, examples
  or guides (use `mail.example.com`); the public pages use `{{SITE}}` and `{{CONTACT}}`, filled
  by `app/pages.py`; keep docs/SELF_HOSTING.md and `compose.production.yaml` working together.

## Hard rules

- **Never commit, log, print or put in tests real mail**, the archive (`data/`), `.env`, OAuth
  client secrets, tokens or keys. Test data is made up.
- **Mail goes only between Google, the server and (if enabled) the owner's PC.** No other
  service, no analytics, no CDN.
- **Never delete permanently.** No public sign-up, no default password, one admin account.
- Don't run anything against the owner's real Gmail account, and don't deploy, without the
  owner's go-ahead.
- Don't install software, register services or change system settings without asking.

## Living docs

- DECISIONS.md is append-only (`D-xxx`, never reused): supersede, don't edit.
- ROADMAP.md: tick items as they are done, naming the test that proves each.
- Update docs in the same commit as the code they describe.
