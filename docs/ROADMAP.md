# Roadmap

Each phase ends with its checks passing, its docs updated and a deployable `main`. Status:
`done`, `next`, `planned`.

## Phase 1: Foundation (done, 2026-11-17)

- [x] Repository to the project contract: Dockerfile, `.dockerignore`, `.env.example`,
      `compose.yaml`, `scripts/check.ps1`, CI (backend, frontend, image)
- [x] Admin account: `create-admin`, password + authenticator code, lockout, sessions, CSRF,
      change password, `reset-password`, `reset-totp` (tests: `backend/tests/test_auth.py`)
- [x] Health check, security headers, audit log (`tests/test_system.py`)
- [x] Themed app shell: sign-in, overview, settings, the pages to come
- [x] Docs: architecture, decisions, Google setup, running locally, deploying

## Phase 2: Connect Gmail and analyse (next)

- Google OAuth (state + PKCE), encrypted refresh token, disconnect; Settings › Gmail connection
- Sync: message metadata only (From, Subject, Date, size, labels, category, List-Unsubscribe,
  attachments flag), first in full, then incrementally from the Gmail history
- Analysis: top senders and domains (count, space, last opened), space by year and category,
  largest emails and attachments, unsubscribe candidates
- One-click actions from the lists: bin everything from a sender, make a rule

## Phase 3: Rules and activity (planned)

- Rule editor: conditions, raw Gmail query, action (Bin, archive mode, label), schedule
- Preview (dry run) and approval; scheduler inside the app; per-run cap on how much it touches
- Activity: every run, archive, deletion and sign-in; space freed per rule over time
- Example to ship as a template: "Job adverts older than 14 days → Bin"

## Phase 4: Archive (planned)

- Archive selected emails or by rule: `.eml` + attachments, verify, then Bin / keep / label
- Archive browser: filter by date, sender, label; search sender and subject; download
- Incremental off-server copy of the archive (needs a web-infra change: leave the archive out of
  the nightly tarball and copy new files to the owner's PC or backup machine over Tailscale)

## Phase 5: Local AI categories and polish (planned)

- Optional categories (job advert, newsletter, receipt...) from a local model on the GPU PC
  (Ollama over Tailscale), as a rule condition; off when the PC is unreachable
- Unsubscribe helper, saved views, keyboard shortcuts
