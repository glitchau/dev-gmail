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

All of it is plain HTTPS with `httpx` (D-009): `app/gmail/oauth.py` and `app/gmail/client.py`.

- **Connect** (`app/api/gmail.py`): `POST /api/gmail/oauth/start` stores a single-use `state`
  (hashed) and a PKCE verifier (encrypted) for 10 minutes and returns Google's consent URL
  (`access_type=offline`, `prompt=consent`, scope `gmail.modify`). Google sends the browser back
  to `/api/gmail/oauth/callback`. The SameSite=Strict session cookie is not sent on that
  cross-site redirect, so the `state` is the proof; the callback checks the granted scope,
  stores the refresh token encrypted, starts the first sync and redirects to `/settings`.
  Access tokens live in memory only. Disconnect revokes the token at Google and deletes the
  synced metadata.
- **Sync (metadata only, D-010; `app/gmail/sync.py`):** full: `users.getProfile` for the
  `historyId`, `users.messages.list` (Spam and Bin excluded) for the ids, `has:attachment` for
  the attachment flag, then `users.messages.get?format=metadata` (From, Subject, Date,
  List-Unsubscribe; size, labels) for each, `GMAIL_CONCURRENCY` at a time, stored in chunks of
  200 with progress; an interrupted first sync resumes with the emails it doesn't have yet.
  Incremental: `users.history.list` from the stored `historyId`; changed messages are
  refetched, deleted or binned ones removed. If the history is too old, a full sync runs
  instead. Every call spends its quota cost from one shared budget (`QuotaBudget`,
  `GMAIL_UNITS_PER_SECOND`, D-015); quota and rate errors wait and retry, as do server errors. One sync at a time,
  in a background thread; the scheduler thread starts one daily.
- **Analysis** (`app/api/analysis.py`): SQL over `messages` only: summary, by year and
  category, senders and domains (count, space, unread share, last read; D-011), largest emails,
  unsubscribe candidates.
- **Actions:** move to Bin with `users.messages.trash`, one message at a time in parallel; later
  labels with `batchModify`. Never `messages.delete` (D-004). "Bin all from a sender" (D-012)
  needs the previewed count and logs every id it moved.
- **Archive:** `users.messages.get?format=raw` gives the original RFC 822 message. It is written
  to `DATA_DIR/archive/<yyyy>/<mm>/<gmail id>/message.eml`, its attachments extracted beside it,
  and a row with its SHA-256, size, sender, subject, date and labels saved. The copy is
  re-read and checked against the hash before the Gmail copy is binned or labelled (D-007).
  Files are never changed once written.

### Tables

| Table | Holds |
|---|---|
| `admin_users`, `auth_sessions`, `login_attempts`, `audit_events` | Sign-in (phase 1) |
| `gmail_accounts` | The one connected address, encrypted refresh token, granted scopes, last `historyId`, sync state and progress (phase 2) |
| `oauth_states` | Google sign-ins in progress: hashed state, encrypted PKCE verifier, 10-minute expiry (phase 2) |
| `messages` | Metadata of every message except Spam and Bin (no bodies): ids, sender and domain, subject, date, size, labels, category, read/starred/important, unsubscribe header, attachments flag (phase 2) |
| Planned: `rules`, `rule_runs`, `rule_run_items` | Rule definitions (conditions as JSON, Gmail query, action, schedule, approval) and each run with what it touched |
| Planned: `archived_messages`, `archived_attachments` | What was archived, where, its hash and metadata |
| Planned: `classifications` | Optional local-AI categories per message (phase 5) |

## Rules (phase 3, D-006, D-013, D-014)

| Part | Where |
|---|---|
| Definition and the Gmail search it builds, templates | `app/rules/definition.py` |
| Preview, run, the cap, acting on Gmail, the daily run | `app/rules/engine.py` |
| API: CRUD, `/rules/query`, preview, approve, run, enable, runs, `/activity` | `app/api/rules.py` |
| Tables | `rules`, `rule_runs`, `rule_run_items` |

- **Definition → search:** the conditions become one Gmail search (`from:(a OR b)`,
  `subject:(...)`, `(words)`, `category:`, `label:`, `older_than:Nd`, `larger:NM`,
  `has:attachment`, `is:unread` / `is:read`, plus the Advanced terms), then `-is:starred`,
  `-is:important` (unless allowed), and for label / read / Inbox actions only mail with work
  left. Gmail evaluates it, bodies included, so the app never downloads a body for a rule.
- **Preview:** lists the ids the search matches and the newest 25 as a sample (`rule_runs`
  with trigger `preview`). Changes nothing.
- **Approval:** `POST /rules/{id}/approve` with a preview of the same definition hash, under an
  hour old. Editing what the rule does clears it.
- **Run:** search again → over 500 (or over the confirmed size) → stop as `needs_approval` →
  else fetch each match's labels, skip starred (and Important unless allowed), act
  (`messages.trash` one by one; `batchModify` for labels, UNREAD, INBOX; labels created if
  missing) → record each email → update local metadata → audit `rule.run`.
- **When:** approved, enabled rules run after the scheduled daily sync, in the same mailbox job
  (`sync.run_exclusive`: one sync or run at a time); Run now runs one in the background and the
  page polls the rule.

## Settings

Every setting is an environment variable, documented in [../.env.example](../.env.example), with
defaults in `backend/app/config.py`. Gmail needs `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and,
in production, `PUBLIC_URL`.

## Security

- No public sign-up, one admin, password + TOTP, lockout, HttpOnly SameSite=Strict Secure
  cookies, CSRF header on writes, CSP `default-src 'self'` (no inline scripts, no CDN).
- Secrets in the database (TOTP secret, Gmail refresh token) are encrypted with `ENCRYPTION_KEY`.
- Mail goes only between Google, this server and (if enabled) the owner's PC. No other service.
- The archive and database hold real mail: never in git, images, logs or test data.
