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

## Phase 3: Rules and activity (done, 2026-11-17)

- [x] Rule editor: conditions, extra Gmail search terms, the search it builds; actions Bin,
      add a label, mark read, remove from Inbox (D-013; `backend/tests/test_rules.py`
      `test_query_*`, `test_invalid_definitions`)
- [x] Preview and approval of the exact definition; changes withdraw it (D-014;
      `test_preview_changes_nothing_and_shows_a_sample`, `test_changing_a_rule_needs_a_new_approval`,
      `test_an_old_preview_cannot_approve`, frontend `rule-editor.test.tsx`)
- [x] Daily run after the sync, Run now, the 500 cap with confirmation (`test_daily_run_after_sync_*`,
      `test_over_the_cap_asks_first`, `test_scheduled_run_over_the_cap_waits_for_the_owner`)
- [x] Runs record every email touched; label / read / Inbox runs are idempotent
      (`test_run_bins_what_matches_and_records_it`, `test_label_read_and_remove_from_inbox_*`)
- [x] Activity page; space per run in each rule's history (`test_activity_lists_and_filters`)
- [x] Templates, including "Job adverts older than 14 days → Bin"; "Make a rule" from a sender
      in the analysis

## Phase 4: Archive (done, 2026-11-17, apart from the web-infra side of the copy)

- [x] Archive emails picked from a Gmail search (or one built from rule conditions), from a
      sender or the largest emails in the analysis, or with a rule's new Archive action; then
      Bin / keep / label the Gmail copy (D-016; `backend/tests/test_archive.py`
      `test_search_lists_*`, `test_archive_saves_checks_then_bins_but_keeps_starred`,
      `test_label_mode_labels_the_gmail_copy`, `test_rule_archives_and_a_second_run_does_nothing`,
      frontend `archive.test.tsx`)
- [x] The original `.eml` only, streamed to disk, re-read and hashed before Gmail is touched;
      written once, read-only; an already-saved file is checked, not rewritten; the disk guard
      (D-017; `test_raw_sink_*`, `test_scan_*`, `test_an_archived_email_is_checked_not_saved_again`,
      `test_a_changed_archive_file_is_never_binned`, `test_a_nearly_full_disk_stops_archiving`)
- [x] Rules approved before the Archive action keep their approval
      (`test_existing_rules_keep_their_approval`)
- [x] Archive browser: search sender and subject, filter by label, dates, attachments; pages
      (`test_browse_filters_and_labels`)
- [x] Read an email in the page (sandboxed HTML, remote content blocked) or as text; download
      the `.eml`, an attachment, or everything a filter shows as a zip (D-018;
      `test_reading_an_email_shows_text_and_a_sandboxed_html`,
      `test_downloads_give_back_the_exact_bytes`)
- [x] Put an email back into Gmail: out of the Bin, or uploaded again; never a second copy
      (D-019; `test_putting_back_untrashes_or_uploads_never_duplicates`)
- [ ] Incremental off-server copy: this PC pulls new archive files nightly over Tailscale and
      the archive leaves the nightly tarball (D-020; a change in the deployment repository)

## Phase 5: Local AI categories and polish (done, 2026-11-17)

- [x] AI categories from `qwen2.5:7b` in Ollama on the owner's PC: a worker there pulls emails
      over HTTPS with its own key (no port on the PC), sees sender, subject, snippet and the
      start of the text (never stored); new mail first, then the whole mailbox (D-021, D-022;
      `backend/tests/test_categories.py` `test_worker_needs_its_key`,
      `test_claim_gives_newest_first_with_text_and_results_are_stored`,
      `test_body_text_*`, `test_worker_batch_asks_ollama_and_sends_answers`)
- [x] A starter list the owner edits in Settings; a changed list categorises again
      (`test_a_changed_list_refuses_old_answers_and_starts_again`, frontend `phase5.test.tsx`)
- [x] Rule condition "AI category" with a confidence floor; rules without it keep their
      approval (D-023; `test_a_category_rule_matches_only_confident_answers`,
      `test_rules_without_a_category_keep_their_hash`)
- [x] Analysis by AI category (`test_analysis_by_category`)
- [x] Unsubscribe helper: RFC 8058 one-click from the server, else the sender's page; remembered,
      and "still sending" after two days with a rule to bin the rest (D-024;
      `backend/tests/test_unsubscribe_views.py`)
- [x] Saved views of Gmail searches and archive filters (D-025; `test_saved_views`)
- [x] Keyboard shortcuts: `g` + letter, `/`, `j`/`k`, `?` (D-025; frontend `phase5.test.tsx`)

## Phase 6: Mail, one-off actions, charts and rule ideas (done, 2026-11-17)

- [x] Mail page: synced emails or conversations, filters in the address, sort, pages (D-026;
      `backend/tests/test_mail.py` `test_mail_list_filters_and_sorts`,
      `test_conversations_group_a_thread`, frontend `phase6.test.tsx`)
- [x] Reader: fetched from Gmail when opened, kept briefly, sandboxed HTML, Show images, text,
      attachments, marks read, Mark unread (D-027; `test_reading_downloads_once_marks_read_and_serves_parts`,
      `test_the_reader_keeps_only_a_few_files`, `test_reading_a_gone_email`)
- [x] One-off actions on picked emails, conversations, a sender, a domain or all matching:
      Bin, Archive, label, mark read, out of Inbox, after a preview count (D-028;
      `test_bin_all_from_a_sender_keeps_starred_and_needs_the_previewed_count`,
      `test_picked_emails_include_starred`, `test_label_and_mark_read_a_domain`,
      `test_archive_a_conversation`, `test_actions_validate`, frontend `analysis.test.tsx`)
- [x] More like this (D-029; `test_more_like_this`)
- [x] Category drill-in with rule ideas; suggestions on the Rules page (D-030;
      `test_category_detail_suggests_rules`, `test_rule_suggestions_skip_what_a_rule_covers`)
- [x] Charts: mail over time, space treemap, calendar heat map (D-031; `test_charts`, frontend
      `phase6.test.tsx`; looked at in a browser with made-up mail)

## After phase 6: background jobs and stats (done, 2026-11-18)

- [x] Every background job in one list on the Activity page, with progress, time left and
      errors; a header indicator on every page while one runs (D-032;
      `backend/tests/test_jobs_stats.py` `test_jobs_list_shows_actions_and_the_sync`, frontend
      `jobs-stats.test.tsx`)
- [x] Stop a one-off action: it ends after the chunk it is on, done emails stay done
      (`test_a_running_job_is_listed_first_and_can_be_stopped`)
- [x] Stats: binned, archived, space freed (and still in the Bin), cleared share, tidying, top
      rules, months (D-033; `test_stats_count_bins_archives_and_tidying`, frontend
      `jobs-stats.test.tsx`; looked at in a browser with made-up data)

## After phase 6: the queue, sync frequency, AI pause (done, 2026-11-18)

- [x] One queue for syncs, one-off actions, archive jobs and Run now: in order, cancel,
      reorder, pause; survives a restart (D-034; `backend/tests/test_queue.py`
      `test_tasks_wait_their_turn_and_can_be_reordered_or_cancelled`,
      `test_a_paused_queue_starts_nothing_until_resumed`,
      `test_a_restart_keeps_the_queue_and_fails_what_was_running`,
      `tests/test_gmail.py` `test_a_second_task_waits_in_the_queue`, frontend
      `queue-settings.test.tsx`)
- [x] Sync frequency in Settings (1 to 24 hours or off), rules after each sync, and when each
      rule next runs (D-035; `test_the_sync_frequency_is_chosen_in_settings`,
      `test_scheduler_queues_a_sync_and_the_rules_when_due`,
      `test_rules_say_when_they_next_run_and_run_now_queues`)
- [x] Pause the AI categories for a time, until resumed, or outside set hours (D-036;
      `tests/test_categories.py`
      `test_ai_categories_pause_for_a_time_until_resumed_or_outside_hours`)
- Looked at in a browser with made-up data (queue paused with three tasks, reorder, Settings,
  next rule run)

## After phase 6: rule run progress (done, 2026-11-18)

- [x] Rule runs show their total and progress while they work; a run cut short by a restart is
      recorded (D-037; `backend/tests/test_rules.py` `test_a_run_saves_its_progress_as_it_goes`,
      `test_a_run_cut_short_by_a_restart_is_recorded`)

## After phase 6: sent mail (done, 2026-11-18)

- [x] Recipients (To, Cc, Bcc) kept for every email, and filled in by the next sync for sent
      mail synced before (D-038; `backend/tests/test_sent.py`
      `test_recipients_come_from_to_cc_and_bcc`,
      `test_the_next_sync_fills_in_missing_recipients`)
- [x] Analysis › Sent: totals, who you write to (people and domains), by year, largest sent
      (`test_the_sent_summary`, `test_top_recipients_and_domains`,
      `test_largest_sent_and_received`)
- [x] Open, archive or bin sent mail by recipient or one by one; the Mail page filters by
      recipient (`test_the_mail_page_filters_by_recipient`,
      `test_bin_everything_sent_to_someone`, frontend `analysis-sent.test.tsx`)
- [x] Senders, Domains and Unsubscribe leave sent mail out (`test_senders_leave_out_sent_mail`)
- Looked at in a browser with made-up data (Sent tab, Bin dialog preview, Mail page filtered
  by recipient)

## Phone layout fixes (done, 2026-11-18)

- [x] No page is wider than a phone screen: hidden table labels no longer stretch the page,
      and the Sent tab's two cards stack (checked at 375 px on every page and Analysis tab)
- [x] Confirmation dialogs open as modals, centred in the screen with a backdrop, however far
      the page is scrolled (`frontend/src/components/ui/dialog.test.tsx`)

## Rule previews in the background (done, 2026-11-18)

- [x] A preview answers at once and searches Gmail in the background, showing its count as it
      goes; approval waits for it to finish (D-039; `backend/tests/test_rules.py`
      `test_a_preview_answers_at_once_and_approval_waits_for_it`,
      `test_a_preview_saves_its_count_as_it_searches`,
      `test_google_refusing_gives_a_clear_message`, frontend `rule-editor.test.tsx`
      "shows the count while a preview searches Gmail, then the sample")

## "All except" for a sender (done, 2026-11-18)

- [x] Senders tab: bin or archive all of a sender's mail except chosen Gmail tabs, AI
      categories or a date range (D-040; `backend/tests/test_except.py`
      `test_keep_a_gmail_tab`, `test_keep_ai_categories_and_what_isnt_sorted_yet`,
      `test_keep_a_date_range`, `test_bin_all_except_and_record_what_was_kept`,
      `test_the_breakdown_of_a_senders_mail`,
      `test_keep_needs_a_sender_and_something_to_keep`, frontend `except-dialog.test.tsx`)
- Looked at in a browser with made-up data (desktop and phone; Senders only, not Domains or
  Unsubscribe)

## A rule for every sender (done, 2026-11-18)

- [x] Keep (do nothing) rules: no approval needed, never run (D-041; `backend/tests/
      test_coverage.py` `test_a_keep_rule_needs_no_approval_and_never_runs`)
- [x] Analysis › No rule: coverage and the senders without a rule, by address or domain
      (`test_senders_without_a_rule`, `test_coverage_by_address_domain_and_subdomain`)
- [x] Give ticked senders a new rule, add them to a rule, or Keep them in one click
      (`test_keep_in_one_click_fills_one_keep_rule`,
      `test_adding_senders_to_a_rule_needs_a_new_approval`,
      `test_a_rule_that_acts_has_at_most_100_senders`, frontend `analysis-norule.test.tsx`)
- [x] Rules page as a searchable table with a state filter (frontend `analysis-norule.test.tsx`
      "searches names, senders and actions, and filters by state")
- Looked at in a browser with made-up data (desktop and phone)

## Keep rules are exclusive; Senders table icons (done, 2026-11-18)

- [x] A sender in a Keep rule can't be in a rule that acts, either way round (D-042;
      `backend/tests/test_coverage.py` `test_a_kept_sender_cant_be_in_another_rule`,
      `test_entries_overlap_like_coverage`)
- [x] Unsubscribe only on the Unsubscribe tab; bin/archive buttons as icons with tooltips
      (frontend `phase5.test.tsx` "unsubscribes in one click, closing the tab it opened")

## Reconnect Gmail (done, 2026-12-13)

- [x] Reconnect Gmail while connected, keeping the synced data; a refused sign-in says to
      reconnect (D-043; `backend/tests/test_gmail.py`
      `test_reconnecting_after_a_refused_sign_in_keeps_the_mailbox`, frontend
      `queue-settings.test.tsx` "offers Reconnect Gmail when Google refused the stored sign-in")

## Public pages for Google's consent screen (done, 2026-12-13)

- [x] `/about`, `/privacy` and `/terms`, public and without script; linked from the sign-in page
      (D-044; `backend/tests/test_public_pages.py`, frontend `login.test.tsx` "links to the
      public About, Privacy and Terms pages")

## PC worker comes back on its own (done, 2026-12-13)

- [x] The worker task starts the worker every 15 minutes if it isn't running (D-045; checked on
      the owner's PC: the task has the repeating trigger, and a stopped worker came back)

## Sync and run rules (done, 2026-12-13)

- [x] Sync and run rules in Settings, and a dialog after Sync now offering to run the rules
      (D-046; `backend/tests/test_rules.py`
      `test_sync_and_run_rules_runs_the_approved_rules_as_manual`, frontend
      `queue-settings.test.tsx` "offers to run the rules once Sync now is done, and has Sync
      and run rules")

## Ready for a public repository (done, 2026-12-13)

- [x] MIT licence; README for people running their own copy
- [x] docs/SELF_HOSTING.md with `compose.production.yaml` and `deploy/Caddyfile` (D-047; run on
      the author's PC with `SITE_DOMAIN=localhost`: health, the pages, HTTP to HTTPS, and the
      visitor's address through Caddy)
- [x] Public pages describe the site they are served from, with `CONTACT_URL` (D-047;
      `backend/tests/test_public_pages.py` `test_pages_name_this_site_and_its_contact`)
- [x] No owner-specific addresses in code, examples or guides apart from DEPLOY.md's "The
      author's server" and the decision history
