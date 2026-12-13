# Deploying

dev-gmail is one Docker image; any host that runs it, with a PostgreSQL and HTTPS in front, can
host it. **To set up your own copy step by step, use [SELF_HOSTING.md](SELF_HOSTING.md)**: a
Linux server, [compose.production.yaml](../compose.production.yaml) and Caddy for HTTPS. This
page is what the app needs from any host, for running it some other way:

| Need | Details |
|---|---|
| Image | `docker build .` from this repository (only committed files) |
| Port | Listens on `APP_HOST:PORT` (image default `0.0.0.0:8000`). With host networking, set both, e.g. `127.0.0.1` and the host's port |
| Health | `GET /api/health` answers 200 once the database is reachable; allow about a minute for migrations at start |
| Database | `DATABASE_URL=postgresql://user:password@host:5432/name`, a login that owns its own database. Migrations run when the container starts |
| Persistent files | `/data` (`DATA_DIR`): `archive/<yyyy>/<mm>/<gmail id>.eml`, written once and never changed, so new files can be copied off the host incrementally (D-020); `tmp/` holds downloads in progress and is never worth copying. Must survive deploys |
| Disk | The archive grows by the size of what you archive (the original emails). Archiving stops while less than `ARCHIVE_MIN_FREE_MB` (2048) is free |
| Settings | Everything in `.env.example`; in production `APP_ENV=production` (set by the image), `ENCRYPTION_KEY`, `TRUSTED_PROXIES=127.0.0.1,::1` behind a local proxy; `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `PUBLIC_URL` (the HTTPS address Google redirects back to); `CONTACT_URL` (`mailto:` or `https:`), shown on the public pages |
| HTTPS | Required in production: cookies are Secure, and Google only redirects to HTTPS (or localhost) |
| Memory | About 150 MB; a 256 MB limit is enough (D-003). The daily sync runs inside it |
| Outbound | HTTPS to `accounts.google.com`, `oauth2.googleapis.com` and `gmail.googleapis.com` (including its `/upload/` path, to put an archived email back); and, when the owner presses Unsubscribe on a sender who offers one-click (RFC 8058), one POST to that sender's https link (D-024) |
| Public pages | `/about`, `/privacy` and `/terms` need no sign-in: Google's consent screen links to them. They name the site (from `PUBLIC_URL`) and `CONTACT_URL` (D-047) |
| Inbound for the AI worker | Nothing extra: the worker on the owner's PC calls `/api/worker/*` over the site's normal HTTPS with its own key (D-022) |
| Uploads | None; requests are small |

`ENCRYPTION_KEY` must stay the same for the life of the database: keep a copy with the other
production settings. Changing it makes the stored authenticator secret and Gmail token
unreadable (then `reset-totp` and connect Gmail again).

## The author's server

On the author's DigitalOcean droplet it is deployed by their separate deployment repository as
the site `gmail` at https://gmail.mattclout.dev. The steps, run from that repository:
`env-push gmail`, `db-create gmail`, `deploy gmail`, then
`exec gmail 'python -m app.cli create-admin'`. That repository's guides cover the rest.

## After the first deploy

1. Sign in and set up the authenticator.
2. Check the audit log shows your real address, not 127.0.0.1 (`TRUSTED_PROXIES` is right).
3. Google setup (docs/GOOGLE_SETUP.md), the three Google settings, a restart, then
   **Settings › Gmail connection › Connect Gmail**.
