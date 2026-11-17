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

## Phase 2: Connect Gmail and analyse (done, 2026-11-17)

- [x] Google OAuth (state + PKCE), encrypted refresh token, disconnect; Settings › Gmail
      connection (tests: `backend/tests/test_gmail.py` `test_oauth_round_trip`,
      `test_callback_*`, `test_status_and_disconnect`)
- [x] Sync of metadata only, everything but Spam and Bin: full, then incremental from Gmail's
      history, daily and on demand (D-010; `test_incremental_sync_applies_history`,
      `test_expired_history_falls_back_to_a_full_sync`, `test_scheduler_starts_a_sync_when_due`)
- [x] Analysis: senders and domains (count, space, unread share, last read), space by year and
      category, largest emails, unsubscribe candidates (D-011; `test_senders_and_domains`,
      `test_summary`, `test_largest`, `test_unsubscribe_candidates`)
- [x] Bin everything from a sender, with preview and confirmation, starred kept (D-012;
      `test_bin_sender_*`, frontend `analysis.test.tsx`)
- [x] Fix: the authenticator QR code did not show (an SVG without its namespace;
      `test_first_sign_in_sets_up_the_authenticator`)
- "Make a rule" from a sender moves to phase 3, with the rules

## Phase 3: Rules and activity (next)

- Rule editor: conditions, raw Gmail query, action (Bin, archive mode, label), schedule
- Preview (dry run) and approval; scheduler inside the app; per-run cap on how much it touches
- Activity: every run, archive, deletion and sign-in; space freed per rule over time
- Example to ship as a template: "Job adverts older than 14 days → Bin"
- "Make a rule" from a sender or domain in the analysis

## Phase 4: Archive (planned)

- Archive selected emails or by rule: `.eml` + attachments, verify, then Bin / keep / label
- Archive browser: filter by date, sender, label; search sender and subject; download
- Incremental off-server copy of the archive (needs a web-infra change: leave the archive out of
  the nightly tarball and copy new files to the owner's PC or backup machine over Tailscale)

## Phase 5: Local AI categories and polish (planned)

- Optional categories (job advert, newsletter, receipt...) from a local model on the GPU PC
  (Ollama over Tailscale), as a rule condition; off when the PC is unreachable
- Unsubscribe helper, saved views, keyboard shortcuts
