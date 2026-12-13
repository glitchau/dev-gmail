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
                                     categories, unsubscribe, views  ── one-click POST ──▶ a sender's
                                   scheduler (same process)                   (on request)  https link
                                   static files: the built React app
                                        │                    │
                                        ▼                    ▼
                                   PostgreSQL           DATA_DIR/archive/
                                   (metadata, rules,    (.eml files)
                                    runs, categories,
                                    audit)
                                        ▲
 Owner's GPU PC: worker ── HTTPS, worker key: /api/worker/claim, /results ──┘
   (python -m app.worker) ──▶ Ollama 127.0.0.1:11434 (qwen2.5:7b)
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
| `backend/app/api/` | `auth` (sign-in), `system` (health, overview), `gmail`, `analysis`, `rules` (and the activity log), `archive`, `mail`, `insights`, `jobs`, `stats` |
| `backend/app/archive/` | `store` (save, check, apply the mode, put back), `mime` (where the parts are, decoding), `render` (the safe HTML), `jobs` (hand-picked archiving) |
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
  Access tokens live in memory only. Reconnect Gmail runs the same flow while connected: the
  same address only gets the new token, keeping the synced metadata (D-043). Disconnect revokes the token at Google and deletes the
  synced metadata.
- **Sync (metadata only, D-010; `app/gmail/sync.py`):** full: `users.getProfile` for the
  `historyId`, `users.messages.list` (Spam and Bin excluded) for the ids, `has:attachment` for
  the attachment flag, then `users.messages.get?format=metadata` (From, To, Cc, Bcc, Subject,
  Date, List-Unsubscribe; size, labels) for each, `GMAIL_CONCURRENCY` at a time, stored in chunks of
  200 with progress; an interrupted first sync resumes with the emails it doesn't have yet.
  Incremental: `users.history.list` from the stored `historyId`; changed messages are
  refetched, deleted or binned ones removed, and sent emails without recipients yet (synced
  before D-038) are read again. If the history is too old, a full sync runs
  instead. Every call spends its quota cost from one shared budget (`QuotaBudget`,
  `GMAIL_UNITS_PER_SECOND`, D-015); quota and rate errors wait and retry, as do server errors. One sync at a time,
  in a background thread; the scheduler thread starts one daily.
- **Analysis** (`app/api/analysis.py`): SQL over `messages` only: summary, by year and
  category, senders and domains of received mail (count, space, unread share, last read;
  D-011), largest emails, unsubscribe candidates; and sent mail (D-038): totals, by year,
  recipients and their domains (`jsonb_array_elements_text` over `recipients`), largest sent.
- **Actions:** move to Bin with `users.messages.trash`, one message at a time in parallel; later
  labels with `batchModify`. Never `messages.delete` (D-004). "Bin all from a sender" (D-012)
  needs the previewed count and logs every id it moved.
- **Archive:** see [The archive](#the-archive-phase-4-d-016-to-d-020) below.

### Tables

| Table | Holds |
|---|---|
| `admin_users`, `auth_sessions`, `login_attempts`, `audit_events` | Sign-in (phase 1) |
| `gmail_accounts` | The one connected address, encrypted refresh token, granted scopes, last `historyId`, sync state and progress (phase 2) |
| `oauth_states` | Google sign-ins in progress: hashed state, encrypted PKCE verifier, 10-minute expiry (phase 2) |
| `messages` | Metadata of every message except Spam and Bin (no bodies): ids, sender and domain, subject, date, size, labels, category, read/starred/important, unsubscribe header, attachments flag (phase 2); sent or not, and the To/Cc/Bcc addresses and their domains (D-038) |
| `rules`, `rule_runs`, `rule_run_items` | Rule definitions (conditions as JSON, Gmail query, actions, approval) and each run with what it touched (phase 3) |
| `archive_jobs` | Archiving picked by hand: the ids, the mode, progress, failures (phase 4) |
| `archived_messages` | Each archived email: its file, SHA-256, size, sender, To/Cc, subject, date, labels (ids and names), where its text and HTML bodies are, what was done to the Gmail copy, any restore (phase 4) |
| `archived_attachments` | Each attachment inside an archived `.eml`: name, type, Content-ID, encoding, byte offsets, size (phase 4) |
| `categories`, `classifications` | The AI category list; per message the category, confidence, model and list version, never its text (phase 5) |
| `worker_tokens` | The PC worker's key (hashed), when it last asked and with which model (phase 5) |
| `queued_tasks` | The task queue: kind, position, title, params (job, rule, sync options), status (D-034) |
| `preferences` | One row: queue paused, sync frequency, AI pause and hours (D-034 to D-036) |
| `action_jobs` | One-off actions: the ids, the action and mode, the scope, progress (phase 6); `stop_requested` when the owner pressed Stop (D-032) |
| `unsubscribes`, `saved_views` | Each sender unsubscribed from (how, when, result); saved searches and archive filters (phase 5) |

## Rules (phase 3, D-006, D-013, D-014)

| Part | Where |
|---|---|
| Definition and the Gmail search it builds, templates | `app/rules/definition.py` |
| Preview, run, the cap, acting on Gmail, the scheduled run | `app/rules/engine.py` |
| API: CRUD, `/rules/query`, preview, approve, run, enable, runs, `/activity` | `app/api/rules.py` |
| Tables | `rules`, `rule_runs`, `rule_run_items` |

- **Definition → search:** the conditions become one Gmail search (`from:(a OR b)`,
  `subject:(...)`, `(words)`, `category:`, `label:`, `older_than:Nd`, `larger:NM`,
  `has:attachment`, `is:unread` / `is:read`, plus the Advanced terms), then `-is:starred`,
  `-is:important` (unless allowed), and for label / read / Inbox actions only mail with work
  left. Gmail evaluates it, bodies included, so the app never downloads a body for a rule.
- **Preview:** lists the ids the search matches and the newest 25 as a sample (`rule_runs`
  with trigger `preview`). Changes nothing. It runs in a background thread (D-039): the request
  returns the run as `previewing`, the count is saved every 500 ids, and the editor polls
  `GET /rules/runs/{id}` until it is `preview` (or `error`). Approval needs a finished one.
- **Keep rules and coverage (D-041):** the action `keep` (alone) does nothing: such a rule is
  approved when saved, never queued, scheduled or run, and may name 500 senders (rules that act:
  100). Every sender should have a rule: `app/rules/coverage.py` says a rule covers a sender
  when it names the address, or the domain (`@shop.example` or `shop.example`, subdomains
  too), whatever the rule's state. `GET /analysis/senders/without-rule` lists the rest;
  `POST /rules/{id}/senders` adds senders (a rule that acts then needs approving again);
  `POST /rules/keep` puts senders in the first Keep rule with room, or a new one.
  A sender can't be in a Keep rule and a rule that acts (`coverage.keep_clashes`, D-042):
  saving either is refused with 409.
- **Approval:** `POST /rules/{id}/approve` with a preview of the same definition hash, under an
  hour old. Editing what the rule does clears it.
- **Run:** search again → over 500 (or over the confirmed size) → stop as `needs_approval` →
  else fetch each match's labels, skip starred (and Important unless allowed), act
  (`messages.trash` one by one; `batchModify` for labels, UNREAD, INBOX; labels created if
  missing) → record each email → update local metadata → audit `rule.run`.
- **When:** approved, enabled rules run after the scheduled daily sync, in the same mailbox job
  (`sync.run_exclusive`: one sync or run at a time); Run now runs one in the background and the
  page polls the rule. Settings › **Sync and run rules** queues a sync with the rules after it,
  recorded as manual runs; after a plain Sync now finishes, Settings offers the same in a dialog
  when there are rules to run (`rules_to_run` in `/api/gmail/status`, D-046).

## The archive (phase 4, D-016 to D-020)

| Part | Where |
|---|---|
| Save, check, bin / keep / label, put back | `app/archive/store.py` |
| Where each body and attachment is in a `.eml`; decoding them | `app/archive/mime.py` |
| The HTML for the sandboxed frame | `app/archive/render.py` |
| Hand-picked archiving as a background job | `app/archive/jobs.py` |
| API: summary, search, jobs, browse, read, downloads, zip, restore | `app/api/archive.py` |
| Rules' Archive action | `app/rules/engine.py` (`_act`), `app/rules/definition.py` (`archive_mode`) |

```
 Gmail ──format=raw, streamed──▶ RawSink: base64url → DATA_DIR/tmp/<id>.<rnd>.part (+ SHA-256)
                                   │ move (same disk, atomic)
                                   ▼
                     DATA_DIR/archive/<yyyy>/<mm>/<gmail id>.eml   read back, hash checked,
                                   │                               made read-only, parts scanned
                                   ▼
              archived_messages + archived_attachments rows (offsets)    ──▶ then, in Gmail:
                                                                            Bin | keep | label
```

- **Picking:** `POST /archive/search` lists what a Gmail search (or a list of ids) matches, up
  to 500, from the synced metadata where it can; `POST /archive/jobs` archives the ticked ones
  in the background (`sync.run_exclusive`: one mailbox job at a time). Rules with the Archive
  action do the same inside their run.
- **Saving:** worker threads (`GMAIL_CONCURRENCY`) download and check; the calling thread
  records rows and changes Gmail a chunk at a time and commits, so progress survives. Starred
  mail is archived but never binned. A file already archived is checked by hash, not written
  again; a mismatch means Gmail is left alone. Below `ARCHIVE_MIN_FREE_MB` free, archiving
  stops. A restart marks a running job as interrupted and clears `DATA_DIR/tmp`.
- **Reading:** `GET /archive/messages/{id}` gives the headers, the text body and the attachment
  list; `/html` serves the HTML with `default-src 'none'; img-src data:` and a sandbox, inline
  images embedded, and the app frames it in a sandboxed iframe (D-018). `/eml`,
  `/attachments/{id}` (decoded from the offsets, always a download) and `/archive/export`
  (a streamed zip of a filter's emails) download.
- **Putting back** (`/restore`, D-019): `untrash` if Gmail still has it in the Bin;
  `messages.insert` of the saved file, then its old labels, if Gmail no longer has it; refused
  if it is still in Gmail.
- **Off the server** (D-020): the archive folder only ever gains files, so the deployment's
  nightly copy only needs the ones it doesn't have.

## AI categories, unsubscribe, views (phase 5, D-021 to D-025)

| Part | Where |
|---|---|
| The list, its version, the worker's queue and leases, storing answers, matching for rules | `app/categories/service.py` |
| The start of an email's text from Gmail's `format=full` payload | `app/categories/text.py` |
| API: list, worker key, status, `/analysis/categories`; `/worker/claim`, `/worker/results` | `app/api/categories.py` |
| The worker (runs on the owner's PC; no database, no `app.config`) | `app/worker/__main__.py`, `scripts/worker.ps1` |
| One-click unsubscribe (RFC 8058) and its safety checks | `app/unsubscribe.py`, `/actions/unsubscribe` in `app/api/analysis.py` |
| Saved views | `app/api/views.py` |
| Keyboard shortcuts | `frontend/src/lib/shortcuts.tsx` |

- **Claim:** messages without a classification from the current list version, newest first,
  not leased (10 minutes, in this process's memory), up to 25; for each, `messages.get
  format=full` gives the snippet and the payload, of which the first 2,000 characters of text
  go to the worker. Nothing of it is written anywhere.
- **Results:** refused with 409 if the list changed since the claim; categories not in the list
  become `other`; upserted into `classifications`.
- **Rules:** `engine._still_to_do` keeps the Gmail search's matches the model put in the rule's
  category at or above its floor (D-023).
- The guide for the PC is [AI_CATEGORIES.md](AI_CATEGORIES.md).

## Mail, one-off actions, charts, rule ideas (phase 6, D-026 to D-031)

| Part | Where |
|---|---|
| List (emails or conversations), reader, HTML, attachments, mark unread, More like this, actions | `app/api/mail.py` |
| The reader's short-lived copies (`DATA_DIR/tmp/reader/`) | `app/mail/reader.py` |
| One-off action jobs | `app/mail/actions.py` |
| Timeline, treemap, calendar, category detail, rule suggestions | `app/api/insights.py` |
| Pages | `frontend/src/routes/mail.tsx`, `mail-message.tsx`, `analysis-charts.tsx`; `components/action-dialog.tsx`, `charts.tsx` |

- **Reader:** `messages.get format=raw` streamed through `RawSink` (as the archive), scanned
  by `mime.scan`, shown by `render.html_document`; nothing else downloads a body.
- **Actions:** a selection (ids, threads, sender, domain or a Mail filter) resolves to ids from
  the synced metadata; `/mail/actions/preview` gives the count, `/mail/actions` needs the same
  count and starts the job. A sender selection may carry `keep` ("All except", D-040: Gmail
  tabs, AI categories, not categorised yet, a date range; an email matching any is left out);
  `/analysis/sender-breakdown` gives the counts the dialog shows.
- **Charts** read only `messages` and `classifications`; days and weeks use the browser's
  time zone (`tz`, an IANA name, checked).

## Background jobs and stats (D-032, D-033)

| Part | Where |
|---|---|
| Every job in one list (`GET /api/jobs`): one-off actions, archive jobs, rule runs, the sync | `app/api/jobs.py` |
| Stop a one-off action (`POST /api/mail/jobs/{id}/stop`) | `app/api/mail.py`, checked in `app/mail/actions.py` |
| What has been binned, archived, tidied and freed (`GET /api/stats`) | `app/api/stats.py` |
| Header indicator, the jobs list (Activity page), Stop | `frontend/src/components/job-list.tsx` |
| The Stats page | `frontend/src/routes/stats.tsx`, `lib/jobs.ts` |

- **Jobs** are only read from their own tables (`action_jobs`, `archive_jobs`, `rule_runs`,
  `gmail_accounts`); running ones first. The page polls every 2 s while one runs, else 30 s.
- **Stop** sets `stop_requested`; the job reads it before each chunk of 200, so it ends within
  one chunk as `stopped`. Done emails stay done; the rest are untouched.
- **The queue (D-034):** `app/tasks.py`. Asking for a sync, a one-off action, an archive job or
  a rule's Run now adds a `queued_tasks` row (its job record, if it has one, is `queued`) and
  wakes the dispatcher thread, which runs the lowest position under the mailbox lock, one at
  a time, unless the queue is paused (`preferences.queue_paused`). Restore of an archived email
  and the old "bin all from a sender" still take the lock directly and are refused while it is
  held. Waiting tasks survive a restart; the one that was running is marked failed. Tests set
  `tasks.INLINE` (conftest) so a queued task runs inside the request.
- **Sync frequency (D-035):** `preferences.sync_interval_hours` (else `SYNC_INTERVAL_HOURS`;
  0 = off). `tasks.scheduler_loop` checks every minute and queues a sync with the rules after
  it when one is due; `preferences.next_sync_at` gives the time shown in Settings and as each
  rule's `next_run_at`.
- **AI pause (D-036):** `preferences.ai_paused` / `ai_paused_until` / the hours window;
  `/api/worker/claim` answers no emails (and `paused`) while any applies, so the worker idles.
- **Rule runs (D-037)** save `matched` once the search is done and their counts after every
  chunk of 200 (`engine.CHUNK`); `engine.reset_interrupted` marks a run cut short by a restart.
- **Stats** add up the audit events of finished work (`rule.run`, `mail.action`,
  `gmail.bin_sender`: their counts and bytes) and the `archived_messages` table. Archiving is
  counted only from the archive, so a rule or job that archives is not counted twice. Months
  are UTC.

## Settings

Every setting is an environment variable, documented in [../.env.example](../.env.example), with
defaults in `backend/app/config.py`. Gmail needs `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and,
in production, `PUBLIC_URL`.

## Security

- Public without signing in: `/api/health`, the sign-in routes, and the plain pages `/about`,
  `/privacy` and `/terms` (D-044), filled in by `app/pages.py` with the site's host and
  `CONTACT_URL` (D-047).
- No public sign-up, one admin, password + TOTP, lockout, HttpOnly SameSite=Strict Secure
  cookies, CSRF header on writes, CSP `default-src 'self'` (no inline scripts, no CDN).
- Secrets in the database (TOTP secret, Gmail refresh token) are encrypted with `ENCRYPTION_KEY`.
- Mail goes only between Google, this server and (if enabled) the owner's PC. No other service.
- The archive and database hold real mail: never in git, images, logs or test data.
