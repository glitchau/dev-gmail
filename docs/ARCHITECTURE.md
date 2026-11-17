# Architecture

What dev-gmail is made of, how it talks to Gmail, and how the planned parts fit. Decisions and
their reasons are in [DECISIONS.md](DECISIONS.md); the order of work in [ROADMAP.md](ROADMAP.md).

## Overview

```
 Browser (admin)                    The app (one container, one process)            Google
 ───────────────                    ───────────────────────────────────             ──────
 React app  ── HTTPS, cookie ──▶  FastAPI  /api/*                    ── OAuth ──▶  accounts.google.com
                                     auth: password + TOTP, sessions
                                     gmail: connect, sync, actions   ── REST  ──▶  gmail.googleapis.com
                                     rules: preview, run, log           (gmail.modify)
                                     archive: save, verify, browse
                                   scheduler (phase 3, same process)
                                   static files: the built React app
                                        │                    │
                                        ▼                    ▼
                                   PostgreSQL           DATA_DIR/archive/      ── optional ──▶ Ollama on
                                   (metadata, rules,    (.eml + attachments)     (phase 5)     the GPU PC
                                    runs, audit)                                              (Tailscale)
```

In production nginx on the server terminates HTTPS and forwards to the app on
`127.0.0.1:<PORT>`; the app uses the server's PostgreSQL over `127.0.0.1` (host networking).

## Code layout

| Path | What |
|---|---|
| `backend/app/main.py` | App factory, security headers, `/api` routers, the built frontend |
| `backend/app/config.py` | Every setting (environment variables, `.env` in development) |
| `backend/app/models.py` | SQLAlchemy tables |
| `backend/app/security/` | `passwords` (Argon2id), `totp`, `crypto` (Fernet), `sessions` (cookie, CSRF, lockout, client address) |
| `backend/app/api/` | `auth` (sign-in), `system` (health, overview); later `gmail`, `analysis`, `rules`, `archive`, `activity` |
| `backend/app/cli.py` | `create-admin`, `reset-password`, `reset-totp`, `generate-key` |
| `backend/alembic/` | Migrations; the container runs `alembic upgrade head` as it starts |
| `frontend/src/lib/` | `api.ts` (the only fetch wrapper), `auth.tsx`, `theme.tsx`, `utils.ts` |
| `frontend/src/components/` | `ui/` building blocks, `layout/` (shell, sidebar, theme toggle) |
| `frontend/src/routes/` | One file per page |

## Sign-in and sessions (D-005)

1. `POST /api/auth/login` checks the password. A success creates a **password-stage** session
   (10 minutes) that can do nothing but finish the sign-in.
2. First time: `GET /api/auth/totp/setup` gives a new secret and its QR code (stored encrypted).
3. `POST /api/auth/totp` checks the code (now, or one 30-second step either side; each step once
   only). The password-stage session is deleted and a **full** session (12 hours) starts with a new
   token.
4. Every protected route depends on `require_admin`; writes also need the `X-CSRF-Token` header
   (the token comes from `/api/auth/me` or the sign-in responses).

Failures of either step count towards the lockout (5 per username and address per 15 minutes).
Everything security-related goes into `audit_events`.

## Gmail (phases 2 to 4)

- **Connect:** OAuth web-server flow with `state` and PKCE, `access_type=offline`, scope
  `gmail.modify`. Redirect URI `/api/gmail/oauth/callback`. The refresh token is stored with
  `crypto.encrypt`; access tokens are kept in memory only.
- **Sync (metadata only):** `users.messages.list` for the ids, then batched
  `users.messages.get?format=metadata` for From, To, Subject, Date, List-Unsubscribe, size,
  labels and attachment flag. Afterwards `users.history.list` from the stored `historyId` brings
  only what changed. Bodies are fetched only to preview, to match body words, or to archive.
  Requests are batched and back off on quota errors.
- **Actions:** move to Bin with `users.messages.trash` / `batchModify`; labels with
  `batchModify`. Never `messages.delete` (D-004).
- **Archive:** `users.messages.get?format=raw` gives the original RFC 822 message. It is written
  to `DATA_DIR/archive/<yyyy>/<mm>/<gmail id>/message.eml`, its attachments extracted beside it,
  and a row with its SHA-256, size, sender, subject, date and labels saved. The copy is
  re-read and checked against the hash before the Gmail copy is binned or labelled (D-007).
  Files are never changed once written.

### Planned tables

| Table | Holds |
|---|---|
| `gmail_account` | The one connected address, encrypted refresh token, granted scopes, last `historyId` |
| `messages` | Metadata of every message (no bodies): ids, sender and domain, subject, date, size, labels, category, unsubscribe link, attachments flag |
| `rules`, `rule_runs`, `rule_run_items` | Rule definitions (conditions as JSON, Gmail query, action, schedule, approval) and each run with what it touched |
| `archived_messages`, `archived_attachments` | What was archived, where, its hash and metadata |
| `classifications` | Optional local-AI categories per message (phase 5) |

## Rules (phase 3, D-006)

A rule is conditions (all must match), a Gmail query, or both, plus an action and a schedule.
Conditions that Gmail can evaluate are translated into a Gmail search (`from:`, `subject:`,
`older_than:`, `larger:`, `category:`, `label:`, `has:attachment`), so most rules never fetch
bodies. Each run: query → candidates → exclusions (starred, Important unless allowed) →
optional local-AI check → cap → action → log. Previews run the same code without the action.

## Settings

Every setting is an environment variable, documented in [../.env.example](../.env.example), with
defaults in `backend/app/config.py`. Production adds Google's client id and secret in phase 2.

## Security

- No public sign-up, one admin, password + TOTP, lockout, HttpOnly SameSite=Strict Secure
  cookies, CSRF header on writes, CSP `default-src 'self'` (no inline scripts, no CDN).
- Secrets in the database (TOTP secret, Gmail refresh token) are encrypted with `ENCRYPTION_KEY`.
- Mail goes only between Google, this server and (if enabled) the owner's PC. No other service.
- The archive and database hold real mail: never in git, images, logs or test data.
