# Decisions

Append-only: a changed decision gets a new entry that supersedes the old one, which stays. Each
entry: Date, Context, Options considered, Decision, Consequences.

## D-001: A standalone project, deployed by web-infra as the site `gmail`
- Date: 2026-11-17
- Context: the owner runs every website on one DigitalOcean droplet from the `web-infra`
  repository, and every project must build, test and run without it (web-infra
  `docs/PROJECT_CONTRACT.md`).
- Decision: this repository owns its Dockerfile, `.dockerignore`, `.env.example`, `compose.yaml`,
  checks and CI. It never refers to web-infra in code, build or configuration. On the server it
  is the web-infra site `gmail` at https://gmail.mattclout.dev (HTTPS from the server's nginx).
- Consequences: deployment details live in web-infra (`sites/gmail/site.conf`,
  `secrets/gmail.env`); docs/DEPLOY.md only describes what this app needs from a host.

## D-002: Gmail API with OAuth, `gmail.modify` permission
- Date: 2026-11-17
- Context: the app must read, label, bin and archive the owner's mail.
- Options considered: Gmail API + OAuth; IMAP with an app password (simpler, but weaker search,
  no labels API, and the password gives full access).
- Decision: Gmail API through the owner's own Google Cloud project, OAuth web-server flow with
  offline access, scope `https://www.googleapis.com/auth/gmail.modify` only (read, label, move to
  Bin; it cannot delete permanently). The OAuth app is set to "In production" (unverified) so the
  sign-in does not expire every 7 days as it does in "Testing". The refresh token is stored
  encrypted with `ENCRYPTION_KEY`.
- Consequences: a one-off Google Cloud setup (docs/GOOGLE_SETUP.md); Google shows an
  "unverified app" warning on the owner's own consent screen.

## D-003: FastAPI + React, one image and one process
- Date: 2026-11-17
- Context: the droplet has about 1 GB of memory, with roughly 385 MB free on 2026-11-17. The
  owner's other apps use FastAPI + React.
- Options considered: FastAPI + React (one image) or Next.js full-stack; one process or separate
  API and scheduler containers.
- Decision: Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL (the server's own, its database `gmail`),
  Alembic; React + TypeScript + Vite + Tailwind. One image serves the API and the built app; the
  rule scheduler will run inside the same process (one worker), capped at 256 MB.
- Consequences: one container, one port. If the scheduler needs more room it moves to a second
  container (a new decision).

## D-004: Deleting means moving to Gmail's Bin
- Date: 2026-11-17
- Decision: every delete (button or rule) moves mail to the Bin; Gmail removes it for good after
  30 days. The app never deletes permanently, which `gmail.modify` also cannot do.
- Consequences: mistakes can be undone in Gmail for 30 days.

## D-005: One admin account with password and authenticator code
- Date: 2026-11-17
- Context: the site can act on the owner's mailbox and is on the internet.
- Options considered: password only; password + TOTP; Google sign-in.
- Decision: one admin account, created only with `python -m app.cli create-admin` (no sign-up,
  no default password). Sign-in is password (Argon2id, at least 12 characters) then a 6-digit
  authenticator code (TOTP), set up on the first sign-in; each code works once. Five failures
  from one address lock that username for 15 minutes. Sessions are random tokens in an
  HttpOnly, SameSite=Strict, Secure cookie, stored hashed; writes need a CSRF header. Lost
  authenticator: `reset-totp` on the server.
- Consequences: recovering access needs the server (by design).

## D-006: Rules: conditions, Gmail search and optional local AI; preview, then scheduled
- Date: 2026-11-17
- Decision: a rule matches with any of: conditions (sender or domain, subject or body words,
  Gmail category or label, age, size, attachments), a raw Gmail search query, or a category from
  an optional local AI model (Ollama on the owner's GPU PC over Tailscale, off by default). Its
  action is Bin, archive (D-007) or label. A new or changed rule shows a preview (what it would
  touch) and runs on its schedule only once approved; every run is logged with what it touched.
  Starred and Important mail is left alone unless a rule says otherwise.
- Consequences: mail content goes nowhere but Google, this server and (if AI is on) the owner's PC.

## D-007: Archive to the server's disk, three modes, incremental off-server copy
- Date: 2026-11-17
- Decision: archiving saves the original message (`.eml`) and its attachments under
  `DATA_DIR/archive/`, checks the saved copy, then does what the chosen mode says: move the Gmail
  copy to the Bin (default), leave it, or add a Gmail label. Archived mail is browsed by date,
  sender and label, with simple search on sender and subject (no body search). Archive files are
  written once and never changed, so they can be copied off the server incrementally instead of
  being in every nightly full backup.
- Consequences: web-infra needs a way to leave the archive out of its nightly tarball and copy
  new files off the server (phase 4, a change to web-infra).

## D-008: Dark-first theme with an indigo accent
- Date: 2026-11-17
- Decision: dark by default, light and "system" by choice (saved in the browser); slate neutrals,
  an indigo/violet accent, the Inter font bundled with the app (no CDN), a sidebar layout.
  Components use the semantic colour tokens in `frontend/src/index.css` only.

## D-009: Gmail over plain HTTPS, without Google's client libraries
- Date: 2026-11-17
- Context: the container is capped at 256 MB (D-003); `google-api-python-client` and its
  dependencies are large, and the app needs only a handful of calls.
- Decision: OAuth (with PKCE) and the Gmail REST calls are made with `httpx`
  (`app/gmail/oauth.py`, `app/gmail/client.py`), with retries and back-off on rate limits.
- Consequences: any new Gmail call is added to `GmailClient` (and to the tests' `FakeGmail`).

## D-010: Sync metadata of everything but Spam and Bin, daily and on demand
- Date: 2026-11-17
- Context: the owner chose to analyse the whole mailbox except Spam and Bin, synced daily plus
  a "Sync now" button.
- Decision: the first sync (and any "Full re-sync", or when Gmail's history no longer reaches
  back) lists every message id and stores each one's metadata: sender, subject, date, size,
  labels, category, List-Unsubscribe, attachment flag. Never bodies. Afterwards an incremental
  sync reads Gmail's history and fetches only changed messages. The scheduler, inside the app,
  starts one when the last sync is `SYNC_INTERVAL_HOURS` (24) old. One sync at a time.
- Consequences: the analysis is as fresh as the last sync; a sync cut short by a restart is
  recorded as an error and simply runs again.

## D-011: "Never opened" means still unread
- Date: 2026-11-17
- Context: Gmail records read/unread, not when a message was opened.
- Decision: a sender's "unread share" is the part of their mail still marked unread; "last
  read" is the newest of their emails that is not unread. Unsubscribe candidates: senders with
  a List-Unsubscribe header, at least 5 emails and 80% or more unread.

## D-012: "Bin all from a sender", with a preview and confirmation
- Date: 2026-11-17
- Context: the owner wanted this one action in phase 2, before rules.
- Decision: a preview shows how many emails and how much space; starred emails are always
  kept. The confirmation must carry the previewed count, or nothing happens (the data changed).
  Each email goes to the Bin (D-004); the audit log records the sender, the count, the space and
  every Gmail id moved.

## D-013: Rules match with Gmail's own search, built from a form
- Date: 2026-11-17
- Context: the owner chose a form of conditions that shows the Gmail search it builds, plus an
  Advanced box for raw search terms; actions Bin, add a label, mark read, remove from Inbox.
- Decision: a rule's definition (`app/rules/definition.py`) is conditions (senders or domains,
  subject words, words anywhere, category, label, older than, larger than, attachment, read
  state) and extra raw terms, all ANDed into one Gmail search, run by Gmail when the rule runs.
  "Words anywhere" therefore covers bodies without the app reading them. Every search adds
  `-is:starred`, and `-is:important` unless the rule includes Important mail. Bin can't be
  combined with other actions. For label / mark read / remove from Inbox the search also asks
  only for mail with work left (`in:inbox OR is:unread OR -label:X`), so counts are what would
  change and a second run does nothing. A rule needs at least one condition. Three templates
  ship (job adverts older than 14 days, promotions older than 30 days, social notifications).
- Consequences: the preview is exactly what Gmail matches now; local metadata isn't used to
  decide what a rule touches.

## D-014: Approval, the daily run and the 500 cap
- Date: 2026-11-17
- Context: the owner chose daily runs after the daily sync, and a cap of 500 emails per run
  that asks above it.
- Decision: approving needs a preview of the rule's exact current definition (by hash) made in
  the last hour; any change to what the rule matches or does withdraws the approval (renaming
  doesn't). Approved, enabled rules run one after another right after the scheduled daily
  sync; "Run now" runs one in the background. One mailbox job (sync or rule run) at a time.
  If more than 500 emails match, the run acts on none: a scheduled run records "waiting for
  you" with the count, and Run now asks for confirmation and then acts on up to the confirmed
  number. Each run re-checks every email's labels before acting, records every email it
  touched (`rule_run_items`), updates the local metadata and writes a `rule.run` audit event,
  which the Activity page lists.

## D-015: Stay under Gmail's quota, and resume an interrupted first sync
- Date: 2026-11-17
- Context: the owner's first real sync stopped with "Quota exceeded for quota metric 'Total
  Query Cost' and limit 'Units per minute per user'". Gmail allows each user 15,000 quota units
  a minute (reading one email's metadata costs 5); 8 parallel requests went well past it, the
  client didn't treat that 403 as "slow down", and the next attempt started from scratch.
- Decision: every Gmail call takes its cost from one budget shared by all threads,
  `GMAIL_UNITS_PER_SECOND` (default 150, 9,000 a minute, leaving room for rules and the site);
  `GMAIL_CONCURRENCY` defaults to 4. A 429, or a 403 that says the rate or quota is exceeded,
  waits (Retry-After, or 2, 4, 8... up to 60 seconds, with jitter), holds the other threads back
  and retries, up to 8 attempts. Until a first full sync has finished, a new attempt only
  fetches emails not stored yet; a requested full re-sync of a finished mailbox still refreshes
  everything.
- Consequences: a first sync reads about 1,800 emails a minute (so roughly 6 minutes per
  10,000); a failed one carries on from where it stopped, by itself within 10 minutes or with
  Sync now.
