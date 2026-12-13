# dev-gmail (Mail Tidy)

A private website for one Gmail mailbox: see what fills it, clear it out with rules (for example
"move job adverts older than 14 days to the Bin"), and archive emails you want to keep, with
their attachments, on your own server instead of in Gmail.

- **Status:** all five phases done: admin sign-in with an authenticator code; Gmail
  connected through Google sign-in and synced on a schedule you pick; analysis of senders, domains, space,
  unsubscribe candidates and the mail you sent; rules (Bin, label, mark read, remove from Inbox, archive) with preview,
  approval, run after each scheduled sync or with Sync and run rules; one queue of background tasks you can reorder,
  cancel and pause; an archive on the server (pick emails or use a rule; browse, read
  safely, download, put back into Gmail); optional AI categories from a model on your own PC
  ([docs/AI_CATEGORIES.md](docs/AI_CATEGORIES.md)); one-click unsubscribe, saved views and
  keyboard shortcuts (press `?`); a Mail page to read and act on emails (one-off Bin, archive,
  label for picked emails, senders or domains); charts and rule ideas; an activity log.
  [docs/ROADMAP.md](docs/ROADMAP.md).
- **Stack:** FastAPI + PostgreSQL + React (Vite, Tailwind), one Docker image.
- Deployed at https://gmail.mattclout.dev; runs anywhere Docker does.

## Quick start

```powershell
Copy-Item .env.example .env        # then set ENCRYPTION_KEY: cd backend; uv run python -m app.cli generate-key
docker compose up --build -d        # http://localhost:8000, with its own PostgreSQL
docker compose run --rm app python -m app.cli create-admin
```

Development setup with live reload, and every check: [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md).

## Docs

| | |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works: sign-in, Gmail sync and actions, rules, archive, security |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why it is built this way |
| [docs/ROADMAP.md](docs/ROADMAP.md) | The five phases and what each delivers |
| [docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md) | The one-off Google Cloud project and OAuth client |
| [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md) | Running it on your PC, the checks |
| [docs/DEPLOY.md](docs/DEPLOY.md) | What a host needs to run it |
| [CLAUDE.md](CLAUDE.md) | For contributors and AI agents |
