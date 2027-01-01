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

## D-016: Archiving: picked from a search, from the analysis, or by a rule
- Date: 2026-11-17
- Context: the owner chose all three ways to pick what to archive: search then tick, buttons in
  the analysis, and rules.
- Decision: an Archive page searches Gmail (typed, or built from the rule condition form) and
  lists up to 500 matches (the cap of D-014) with what the archive already has; the owner ticks
  which to archive and chooses what happens to the Gmail copy: move to the Bin (default),
  leave it, or add a label. The analysis links there: a sender or domain (`from:`), the largest
  emails (one, or everything over 10 MB). Rules get an Archive action with the same three
  modes; it can't be combined with other actions. Archive-and-keep rules leave out what is
  already archived, so a second run does nothing. Hand-picked archiving runs as a background
  mailbox job (`archive_jobs`, one job at a time with syncs and rules) and is logged
  (`archive.job`). Starred emails can be archived but are never binned.
- Consequences: `archive_mode` is part of a rule's definition, but only counted in its hash for
  archiving rules, so rules approved before it existed keep their approval.

## D-017: The archive keeps the original .eml only; attachments are found inside it
- Date: 2026-11-17
- Context: D-007 planned the `.eml` plus each attachment extracted beside it. The owner chose
  the `.eml` only, with attachments extracted on download: about 40% less disk, since the `.eml`
  already holds every attachment. The container has 256 MB (D-003) and big emails are exactly
  the ones worth archiving.
- Decision: supersedes D-007's "attachments extracted beside it". Each email is streamed from
  Gmail (`format=raw`), decoded to `DATA_DIR/tmp/` as it arrives and hashed, moved to
  `DATA_DIR/archive/<yyyy>/<mm>/<gmail id>.eml`, read back and checked against the hash, then
  made read-only. One pass over the file records where its text, HTML and attachments are
  (byte offsets, in `archived_messages.body_parts` and `archived_attachments`); downloads
  decode from there. An email already in the archive is checked against its hash, never
  written again; if it doesn't match, Gmail is not touched. Archiving stops while less than
  `ARCHIVE_MIN_FREE_MB` (2048) would be free.
- Consequences: no email is ever held in memory whole; the archive folder holds only finished,
  checked files, so it can be copied as it is (D-020).

## D-018: Reading archived mail safely, and downloading it
- Date: 2026-11-17
- Context: the owner wanted to read archived emails in the page, download the `.eml` and
  attachments, and download a filtered set as a zip.
- Decision: the HTML is served on its own path with a Content-Security-Policy that allows no
  scripts and loads nothing from anywhere (`default-src 'none'; img-src data:`, sandboxed), and
  shown in a sandboxed iframe; inline (cid:) images are embedded as data: URIs; meta refresh,
  `<link>` and `<base>` tags are removed; links open in a new tab without a referrer. Remote
  images stay blocked so senders can't tell it was opened. The text body is shown as text.
  Attachments are always downloads (`application/octet-stream`), never shown. A zip of what a
  filter shows is streamed (at most 20,000 emails) and logged (`archive.exported`).
- Consequences: newsletters look plainer than in Gmail (no remote images).

## D-019: Putting an archived email back into Gmail
- Date: 2026-11-17
- Context: the owner wanted a way back, also after Gmail has emptied its Bin (30 days, D-004).
- Decision: if the email is in Gmail's Bin it is taken out (`untrash`), so the original returns
  as it was; if Gmail no longer has it, the saved `.eml` is uploaded (`messages.insert`, dated
  by its Date header) and given back the labels it had that still exist; if it is still in
  Gmail, nothing happens, so there is never a second copy. The archived file stays. Logged as
  `archive.restored`.

## D-020: The off-server copy of the archive: this PC pulls new files nightly
- Date: 2026-11-17
- Context: D-007 left how the archive leaves the server open. The owner chose the PC pulling
  nightly over Tailscale, like the deployment repository's backup Option A.
- Decision: the archive leaves the nightly full backup; each night this PC copies the archive
  files it doesn't have yet. Files never change once written (D-017), so "not there yet" is
  enough. Done in the deployment repository after this phase is merged.
- Consequences: until then, the archive is in the nightly backup as before.

## D-021: AI categories: what the model sees, which model, and the list
- Date: 2026-11-17
- Context: phase 5 (D-006 planned optional categories from a local model). The owner chose:
  the model also reads the start of the body; a starter list they can edit; `qwen2.5:7b`.
- Decision: per email the model gets sender, subject, Gmail's snippet and the first 2,000
  characters of the text (plain text, else HTML without tags; attachments skipped), read from
  Gmail (`format=full`) only when the worker asks and never stored. The server keeps the
  category (a key from the list, or `other`), the model's own confidence (0 to 1), the model
  and the list's version (a hash of keys, names, hints and order) in `classifications`. The
  starter list: job advert, newsletter, receipt or invoice, bill, notification, promotion,
  travel, personal; edited in Settings (up to 20). A changed list has a new version and
  everything is categorised again. New mail comes first, then the rest, newest first.
  `qwen2.5:7b` answers through Ollama's JSON schema output, at temperature 0.
- Consequences: the confidence is the model's own estimate, not a measured rate (it said 0.90
  for all three test emails); rules use a floor and a preview. About 0.2 s an email on the
  owner's RTX 3060 Ti once the model is loaded.

## D-022: The worker on the owner's PC pulls work over HTTPS
- Date: 2026-11-17
- Context: the owner chose a worker that pulls (as the investment tracker's does) over a
  service the server calls (as roll-stats' reading service is).
- Decision: `python -m app.worker` (in this repository, run on the PC from `backend\.venv`)
  asks `POST /api/worker/claim` for up to 25 emails, asks Ollama on 127.0.0.1, and sends
  `POST /api/worker/results`. It authenticates with a bearer key made in Settings (`mtw_...`,
  shown once, stored as a SHA-256 hash, one at a time; a new key revokes the old). Claimed
  emails are leased for 10 minutes so two requests never get the same ones. Answers for an old
  list version are refused (409). The PC opens no port and needs no Tailscale; when it is off,
  emails wait. `scripts\worker.ps1 install` registers a Windows task that starts it at sign-in
  and restarts it if it stops. Settings in `.env.worker` (git-ignored).
- Consequences: mail text reaches the PC over the site's own HTTPS, the same path as the
  browser; D-006's "mail goes only to Google, the server and the owner's PC" holds.

## D-023: Rules can match an AI category, above a confidence floor
- Date: 2026-11-17
- Context: the owner wanted categories usable by rules straight away, with a floor.
- Decision: `conditions.ai_category` (a key) and `ai_min_confidence` (0.5 to 1, default 0.8).
  Gmail's search can't know categories, so the engine lists the Gmail search's matches and
  keeps those the model put in that category, at least that sure, from the current list;
  emails not categorised yet never match. A category alone counts as a condition. Both fields
  are left out of a rule's hash unless a category is set, so rules approved earlier keep their
  approval. Changing the category list changes which emails match but not the rule's hash: the
  preview always shows the current matches.

## D-024: Unsubscribe helper: one-click from the server where offered
- Date: 2026-11-17
- Context: the owner wanted unsubscribing done for them where possible, and to see senders who
  keep sending.
- Decision: Unsubscribe re-reads the sender's newest email's headers. With
  `List-Unsubscribe-Post: List-Unsubscribe=One-Click` and an https link (RFC 8058), the server
  makes that one POST (body `List-Unsubscribe=One-Click`, no cookies, no redirects, 10 s), only
  on port 443, only if every address the host resolves to is public, connecting to the checked
  address. Otherwise, or if the sender refuses, the browser opens their link (or mailto). Each
  sender's last attempt is kept in `unsubscribes`; mail received more than two days later
  shows as "still sending", with Make a rule. Logged as `gmail.unsubscribe`.
- Consequences: the one exception to "the server talks only to Google": a POST with no mail
  content, to an address the sender published for exactly this.

## D-025: Saved views and keyboard shortcuts
- Date: 2026-11-17
- Decision: named saved views (`saved_views`, up to 50) of the Archive picker's Gmail search
  and of the archive browser's filters, as chips that reopen them. Shortcuts across the app:
  `g` then h / a / r / e / c / s for Overview, Analysis, Rules, Archive (e, as in Gmail),
  Activity, Settings; `/` to the page's search; `j`/`k` and Enter in the archive list; `?`
  lists them. They are ignored while typing in a field.

## D-026: The Mail page: synced emails or conversations, filtered, ticked
- Date: 2026-11-17
- Context: phase 6. The owner wanted to see their emails in the site and act on them, with
  conversations as well as single emails.
- Decision: `/mail` lists the synced metadata (no Gmail call): search sender and subject,
  subject words, sender, domain, Gmail category, AI category, label, unread, starred,
  attachments, dates; newest, oldest or largest first; 50 a page. One row per email by default,
  or per conversation (its newest email, how many match, their size). The filters live in the
  address, so analysis, charts and ideas link straight to "these emails". Tick up to 500, or
  "select all N matching" (the filter itself is the selection).

## D-027: Reading an email that is still in Gmail
- Date: 2026-11-17
- Context: the owner chose reading in the site, remote images blocked with a button to show
  them, and opening marks the email read, as Gmail does.
- Decision: opening an email downloads its original through the archive's streaming path
  (D-017) to `DATA_DIR/tmp/reader/` and shows it exactly like an archived one: the HTML in the
  sandboxed frame under the strict CSP (D-018), the text, attachments decoded on download. The
  copy is short-lived: at most 8 emails, each for at most 10 minutes, deleted at start. "Show
  images" serves the same HTML with `img-src data: https:` for that one email; scripts stay
  off. Opening an unread email removes UNREAD in Gmail; Mark unread puts it back. The rest of
  the conversation is a step away (earlier / later).
- Consequences: this is the one place the server holds an email body outside the archive, and
  only briefly; D-010 ("metadata, not bodies") holds for the sync.

## D-028: One-off actions on picked emails, senders and domains
- Date: 2026-11-17
- Context: the owner wanted to bin, archive, label or tidy everything from a sender (or a
  domain) without a rule, and to act on emails ticked in the Mail page.
- Decision: one action dialog everywhere (Mail page, reader, every sender and domain row):
  Move to Bin, Archive (then Bin / keep / label), Add a label, Mark read and/or take out of
  the Inbox. A preview shows the count and space; the confirmation must carry that count or
  nothing happens (as D-012). Picked emails include starred ones (the owner chose them);
  senders, domains and "all matching" leave starred alone. It runs as a background mailbox job
  (`action_jobs`, one at a time with syncs, rules and archiving) in chunks of 200, re-reading
  each email's labels first, with progress; logged as `mail.action`. Supersedes the
  synchronous "Bin all from a sender" of D-012 in the UI (its endpoint stays).

## D-029: "More like this"
- Date: 2026-11-17
- Decision: on any email, groups of similar mail, each with its count and space, a link to see
  them and a Make a rule that opens the editor pre-filled: the same sender; anyone at the
  domain; the domain with the subject's first meaningful words (numbers, dates and bracketed
  parts dropped); its AI category; the AI category from that domain. Groups of one are left out.

## D-030: Rule ideas from categories, and suggestions
- Date: 2026-11-17
- Decision: an AI category opens to show who sends it, its common subject words and suggested
  rules: everything in it older than 30 days, its top senders older than 30 days, and those
  with attachments to archive. Disposable categories (job adverts, newsletters,
  notifications, promotions) suggest Bin; the rest suggest Archive. The Rules page suggests up
  to six rules by space: senders with 20+ emails over 30 days old that are 90%+ unread,
  disposable AI categories with 50+ such emails, and domains with over 50 MB of attachments
  (archive emails over 5 MB). What an existing rule already names is left out. Every
  suggestion only opens the editor: the preview and approval of D-014 still apply.

## D-031: Charts of the mailbox
- Date: 2026-11-17
- Context: the owner chose mail over time, a space treemap and a calendar heat map.
- Decision: plain SVG in the app (no chart library, no CDN). Mail over time: stacked bars per
  month (2 years) or week (6 months), by Gmail or AI category, emails or space. The treemap:
  space by domain, sender, AI or Gmail category, top 40 and the rest as one box. The calendar:
  a year of days, five steps by quantile. Days and weeks follow the browser's time zone.
  Colours: a fixed categorical order (Gmail's categories, or the AI list's order; colour
  follows the category, never its rank), validated for colour-blind separation on the app's
  own light and dark card surfaces; magnitude in one blue ramp, also validated in both modes.
  Each chart has hover and keyboard tooltips, a legend, a table view, and clicking a bar, box
  or day opens the Mail page on those emails.

## D-032: Background jobs in one place, and stopping a one-off action
- Date: 2026-11-18
- Context: the owner started a large "Move to Bin" in the background and, once its dialog was
  closed, had no way to see how it was going.
- Decision: one list of every background job (one-off actions, archive jobs, rule runs, the
  sync) at the top of the Activity page, running first, each with progress (done of total,
  space, left alone, failed), a rough time left from the pace so far, and errors. While any job
  runs, the header on every page shows it with its progress and links to the list. A one-off
  action can be stopped: Stop sets a flag the job checks before each chunk, so it ends within
  one chunk (200 emails) as "stopped", logged as `mail.action_stop`. What was done stays done
  (nothing is undone; binned mail can still be taken out of the Bin in Gmail for 30 days).
  Archive jobs, rule runs and syncs are shown but not stoppable. The Activity filter "Mail and
  rules" now includes one-off actions, which it had left out.

## D-033: Stats of what the app has cleared
- Date: 2026-11-18
- Context: the owner asked how many emails have been binned and how much space was made.
- Decision: a Stats page (`g` `t`; a summary on the Overview) counted from records already
  kept: the audit events of rule runs, one-off actions and the old "bin all from a sender"
  (emails and bytes each did), and the archive's own table. It shows space freed in Gmail
  (binned, plus archived then binned and not put back) and how much of that is still in Gmail's
  Bin (the last 30 days, which Google counts until the Bin empties); emails moved to the Bin,
  split by rules, one-off and after archiving; the archive (emails, size, attachments, by
  rules, put back); share of the mailbox cleared; labelled, marked read and out of the Inbox;
  rule runs (automatic share) and the five rules that handled the most; unsubscribes; the
  biggest single clear-out; the average email cleared; and the last 12 months (emails or space,
  UTC months) as a chart with a table view.
- Consequences: no new table or counter to keep in step. Work done before the audit log
  recorded byte counts is counted as the log has it.

## D-034: One queue for mailbox tasks
- Date: 2026-11-18
- Context: a second Move to Bin, archive job, sync or Run now while another task ran was
  refused ("try again shortly"). The owner wanted to queue them, and chose: everything queues;
  queued tasks can be cancelled and reordered; the whole queue can be paused.
- Decision: syncs (Sync now, the scheduled one, the first after connecting), one-off actions,
  archive jobs and rule Run now join one queue (`queued_tasks`) and run one at a time in order,
  in the app's process. A task's own record (`action_jobs`, `archive_jobs`) is `queued` until it
  starts, `cancelled` if taken out. At most one sync waits: asking again widens it (full, rules
  after) instead of adding another; a rule waits at most once. In the jobs list (Activity) the
  queue shows in order with To the front / Up / Down / Cancel, and Pause / Resume the queue
  (a running task finishes; nothing new starts). The header shows "N queued" (and "paused").
  Stop on a queued action cancels it. Logged: `queue.cancelled`, `queue.paused`,
  `queue.resumed`. Supersedes "refused while busy" in D-010, D-014, D-016 and D-028; putting an
  archived email back (D-019) is quick and still refused while a task runs.
- Consequences: the queue is in the database, so waiting tasks survive a restart and run after
  it. A queued action keeps the email ids its preview counted; each email's labels are read again
  when it runs, as before, so what changed meanwhile is still handled safely.

## D-035: Sync frequency chosen in Settings; when rules next run
- Date: 2026-11-18
- Context: the owner wanted to change how often it syncs, chose that rules keep running after
  every scheduled sync, and asked to see when a rule will next run.
- Decision: Settings › Gmail connection picks every 1, 3, 6, 12 or 24 hours, or Off (only Sync
  now). It is stored in `preferences`; until picked, `SYNC_INTERVAL_HOURS` (24) applies. The
  scheduler checks every minute and queues a sync with the approved rules after it. Off means
  rules run only with Run now. Settings shows the next sync; the Rules page and each rule show
  "Next run: today at 14:05, after the sync" (or that it is paused, queued, or that automatic
  runs are off). Supersedes the daily schedule of D-010 and D-014 (the 500 cap and approvals are
  unchanged).

## D-036: Pausing the AI categories
- Date: 2026-11-18
- Context: the owner wanted to pause the AI categories, and chose all three ways: for a time,
  until resumed, and on a schedule.
- Decision: Settings › AI categories: Pause 1 hour, Pause until 7:00 (the browser's next
  morning), Pause until I resume, Resume; and "Only run between" two local times (the browser's
  time zone, kept with them; across midnight allowed, e.g. 22:00 to 07:00). While any applies,
  the server gives the worker no emails (`paused` in the claim says why), so the worker on the PC
  just idles and nothing on the PC changes. A pause comes on top of the hours. Logged as
  `categories.paused`, `categories.resumed`, `categories.hours`.

## D-037: Rule runs save their progress
- Date: 2026-11-18
- Context: a long rule run showed "0 done" the whole time: a run searched, read every match,
  acted on all of them and only then saved its counts.
- Decision: a run saves how many matched as soon as the search is done, then works in chunks
  of 200 (labels re-read, act, record), saving done / skipped / failed / space after each, as
  one-off actions do (D-028). The jobs list and header show its progress and time left. A run
  that was going when the app restarted is recorded as interrupted (what it did stays done)
  instead of showing "running" for ever.

## D-038: Sent mail in the analysis
- Date: 2026-11-18
- Context: the owner wanted an analysis of the mail they sent, with opening, binning and
  archiving it; they chose a Sent tab in Analysis with top recipients, sent by year and the
  largest sent emails, and that the received views leave sent mail out.
- Decision: sync also reads the To, Cc and Bcc headers. `messages` gains `is_sent` (Gmail's
  SENT label, filled from the stored labels by migration 0009), `recipients` (addresses, lower
  case, at most 100) and `recipient_domains`. Emails synced before 0009 have no recipients
  (NULL): the next sync, incremental or a resumed full one, reads those sent emails again; the
  Sent tab says how many are still waiting. Analysis › Sent: totals, people written to (To, Cc
  and Bcc; an email to three people counts for each; the owner's own address left out), by
  domain, by year, and the largest sent emails. Every row opens in the Mail page (new filters
  `sent`, `to`, `to_domain`; sent rows show "To ...") and has Archive and Move to Bin through
  the one-off action dialog (D-028: preview count, queue, starred left alone unless picked).
  Senders, Domains and Unsubscribe count only received mail; the headline totals, Space, Charts
  and Largest still cover everything.

## D-039: Rule previews run in the background
- Date: 2026-11-18
- Context: previewing a rule sometimes gave a 504: the preview read every page of Gmail's
  search (500 ids a page) inside the request, and a broad rule, or Gmail being slow while a
  sync shares the quota, took longer than the 60 s nginx waits.
- Decision: `POST /rules/{id}/preview` records the run as `previewing` and returns at once; a
  background thread reads the search, saving the running count every 500 ids, then the
  sample, and marks it `preview` (or `error`, with why, including "connect Gmail again" when
  Google refuses). The editor shows "Searching Gmail… N emails so far" and polls until it is
  done. Approval refuses a preview still searching. Previews don't use the task queue (they
  only read, and shouldn't wait behind a long run). A preview cut short by a restart is
  recorded as interrupted, as rule runs are (D-037).

## D-040: "All except" for a sender
- Date: 2026-11-18
- Context: the owner wanted to bin all of a sender's mail except some of it, chosen by Gmail
  tab (e.g. Promotions), AI category, or a date range, from the Senders tab only.
- Decision: each row of Analysis › Senders (not Domains or Unsubscribe) has "All except…". Its
  dialog shows the sender's mail by Gmail tab and AI category (counts and space, from
  `/analysis/sender-breakdown`) and a date range; the owner ticks what to keep, and the live
  count shows what is left. An email is kept if it matches any ticked choice. Keeping an AI
  category also keeps emails the AI hasn't sorted yet, unless unticked, so they aren't binned
  just for being unsorted. Starred mail is kept as always. Continue opens the one-off action
  dialog (D-028) with the selection `{sender, keep}`: Bin, Archive, label or tidy, the same
  previewed count and the queue; the job's scope records what was kept.

## D-041: Every sender has a rule, even one that does nothing
- Date: 2026-11-18
- Context: the owner wants every sender to have a rule, which may be to do nothing; a rule
  table they can search; and, on the Analysis page, the senders without a rule, to give rules
  one by one or in groups. They chose: a rule naming the address or its domain counts, paused
  or not approved too; grouping into a new rule, into an existing rule, or one click Keep; and
  that a do-nothing rule needs no preview or approval.
- Decision: a new action, Keep (do nothing), alone in a rule. It is approved when saved (there
  is nothing to approve), never runs (Run now refuses, the schedule skips it), and can name up
  to 500 senders; rules that act name at most 100 (was 30), so Gmail's search stays short.
  Analysis › No rule: how many senders (received mail) have a rule, and the rest with search,
  sort and ticks; per sender Keep or Rule…, and for ticked senders a new rule for them all, add
  to an existing rule (a rule that acts then needs a new preview and approval), or Keep. Keep
  fills the first Keep rule with room ("Keep (do nothing)", then "... 2"). The Rules page is a
  table: search over names, senders, the search and the action; filter by state. On phones the
  header's Sign out shows as its icon, so the header fits.

## D-042: A kept sender belongs to its Keep rule only; a quieter Senders table
- Date: 2026-11-18
- Context: the owner wants a sender in a Keep rule never to be in any other rule (an error),
  the Unsubscribe button off the Senders table, and its bin/archive buttons as icons.
- Decision: saving a rule (create, edit, add senders, one-click Keep) is refused (409, naming
  the sender and the other rule) when a Keep rule and a rule that acts would share a sender,
  whichever is saved second. Senders overlap as coverage does (D-041): the same address, an
  address and a domain covering it, or a domain and its subdomain; Keep rules may share
  senders with each other. Analysis › Senders no longer shows Unsubscribe (the Unsubscribe tab
  still does); "All their mail" and "All except" are icon buttons with tooltips (a title, and
  the same name for screen readers).

## D-043: Reconnect Gmail without disconnecting
- Date: 2026-12-13
- Context: Google refused the stored sign-in (`400 invalid_grant`: revoked, expired, or the
  OAuth app back in "Testing"). Every sync then fails, but Connect Gmail only showed when not
  connected, so the only way back was Disconnect, which deletes the synced metadata. The error
  also said "Sync now carries on where it stopped", which can't help here.
- Decision: Settings › Gmail connection always has **Reconnect Gmail** (the same consent flow;
  it is the main button after an `invalid_grant`). Connecting the same address replaces the
  token and keeps the synced metadata and rules; a different address still replaces the old
  one (decided 2026-11-17). After an `invalid_grant` the sync error says to reconnect instead.

## D-044: Public home page, privacy policy and terms
- Date: 2026-12-13
- Context: to set the OAuth app to "In production" (D-002), Google's consent screen asks for
  public links on an authorised domain: the application home page, privacy policy and terms of
  service. The whole site needed a sign-in. The owner chose to host them on gmail.mattclout.dev
  rather than the portfolio.
- Decision: three plain HTML pages with no script, `frontend/public/{about,privacy,terms}.html`
  (one stylesheet, `legal.css`), served by the backend at `/about`, `/privacy` and `/terms`
  without signing in (`PUBLIC_PAGES` in `app/main.py`); every other path is still the app. The
  privacy policy describes what the app really does (metadata; bodies only when opened,
  archived or categorised; the PC worker; unsubscribe; disconnect) and states the Limited Use
  of Google's API Services User Data Policy. The sign-in page links to them. Keep the privacy
  policy in step with what the app does with Gmail data, and update its date.

## D-045: The PC worker starts itself again every 15 minutes
- Date: 2026-12-13
- Context: on 2026-12-12 the worker on the owner's PC was stopped from outside (exit
  0xC000013A) without the PC restarting. The task's restart-on-failure doesn't cover a stopped
  process, so it stayed off until the next sign-in and Settings said "Worker not seen lately".
- Decision: `scripts\worker.ps1 install` adds a second trigger that repeats every 15 minutes,
  with MultipleInstances IgnoreNew: it starts the worker when it isn't running and does nothing
  while it is. At sign-in and restart-on-failure stay as they were.

## D-046: Sync and run rules, and an offer after Sync now
- Date: 2026-12-13
- Context: the owner pressed Sync now and expected the rules to run; only the automatic sync
  runs them (D-035). Asked whether Sync now should always run them, the owner chose a separate
  button, and a dialog offering to run the rules when a sync is done.
- Decision: Settings › Gmail connection has **Sync and run rules** next to Sync now (`POST
  /api/gmail/sync` with `run_rules`): the same queued sync as the automatic one, then every
  enabled, approved rule that acts, recorded with trigger `manual` (the automatic sync's stay
  `schedule`). Sync now still only syncs; when it (or a full re-sync) finishes and there are
  rules to run, a dialog asks "Run the rules" or "Not now". The cap, approvals and starred mail
  rules are unchanged. `/api/gmail/status` gives `rules_to_run`; with none, the button is off
  and no dialog shows.

## D-047: Ready for a public repository: MIT, self-hosting guide, pages that describe each copy
- Date: 2026-12-13
- Context: the owner may make the repository public, for anyone to run (and sell) their own
  copy. The code held no secrets, but the docs assumed the owner's PC and server, and the
  public pages, the app's footer and the worker's example settings named the owner's site, so
  a copy run unchanged would have claimed to be it.
- Decision: MIT licence. docs/SELF_HOSTING.md takes a stranger from a domain and a Linux server
  to a working copy with `compose.production.yaml` (PostgreSQL, the app, Caddy for automatic
  HTTPS; Caddy on a fixed address that is the only `TRUSTED_PROXIES` entry; production settings
  pinned in the compose file so a `.env` copied from `.env.example` can't undo them). The
  public pages are templates filled by `app/pages.py`: `{{SITE}}` from `PUBLIC_URL` (else the
  request's host) and `{{CONTACT}}` from the new optional `CONTACT_URL` (`mailto:` or `https:`;
  empty: the support address on Google's consent screen). The footer shows the browser's own
  host. Examples and guides use `mail.example.com`; the AI worker guide covers macOS and Linux.
- Consequences: the owner's site needs `CONTACT_URL` in its production settings to keep a
  contact link on its public pages. The git history keeps the author's commit email and the old
  docs; rewriting it is the owner's call.

## D-048: The PC worker runs without a window
- Date: 2027-01-02
- Context: with Windows Terminal as the default terminal, `-WindowStyle Hidden` can leave a
  window open. Closing it stopped the worker, and the 15-minute trigger (D-045) opened it again.
- Decision: `scripts\worker.ps1 install` starts the task through `conhost.exe --headless`.
  `install` and `remove` also end a worker that stopping the task leaves running.
- Consequences: Task Scheduler always shows the last result as 0, so restart-on-failure no
  longer applies: the 15-minute trigger restarts a failed worker. Errors are in `data\worker.log`.
