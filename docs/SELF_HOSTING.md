# Run your own Mail Tidy

This guide sets up your own copy of Mail Tidy on a server you control, for your own Gmail
mailbox: about an hour, most of it waiting for DNS and clicking through Google's console. It
uses [compose.production.yaml](../compose.production.yaml): PostgreSQL, the app, and
[Caddy](https://caddyserver.com/) for HTTPS with free, automatic Let's Encrypt certificates.

Each copy is private to one person: one admin account, one Gmail mailbox, your own Google Cloud
project. Nothing is shared with the author or anyone else.

## What you need

| | |
|---|---|
| A domain name | One you control, for a name such as `mail.example.com` (a subdomain is fine) |
| A Linux server | 1 GB of memory is enough (the app needs about 150 MB). Disk: a few GB, plus the size of the emails you archive. Ports 80 and 443 open to the internet. Any small cloud server works |
| Docker | [Docker Engine](https://docs.docker.com/engine/install/) with the Compose plugin (`docker compose version` works) |
| A Google account | The Gmail mailbox you want to tidy, and a free Google Cloud project for the OAuth client |
| An authenticator app | Sign-in needs a password and a 6-digit code (Google Authenticator, 1Password, Aegis...) |
| Optional: a PC with a GPU | Only for the AI categories ([AI_CATEGORIES.md](AI_CATEGORIES.md)) |

In the commands below, replace `mail.example.com` with your own address. They run on the
server, in the folder you cloned into. To save typing:

```bash
alias dc='docker compose -f compose.production.yaml'
```

## 1. Point your domain at the server

At your DNS provider, add an `A` record for `mail.example.com` with the server's IPv4 address
(and an `AAAA` record if it has IPv6). Check it before going on; it can take a few minutes:

```bash
dig +short mail.example.com      # shows the server's address
```

## 2. Get the code

```bash
git clone https://github.com/glitchau/dev-gmail.git mail-tidy
cd mail-tidy
```

(Or clone your own fork.)

## 3. Settings

Make two random values:

```bash
# ENCRYPTION_KEY: encrypts the authenticator secret and the Gmail token in the database
docker run --rm python:3.12-alpine python -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
# POSTGRES_PASSWORD: the database password (letters and digits only)
docker run --rm python:3.12-alpine python -c "import secrets; print(secrets.token_hex(24))"
```

Create `.env` in the repository folder (git ignores it) with:

```ini
# Your site's address, without https://
SITE_DOMAIN=mail.example.com
POSTGRES_PASSWORD=<the second value>
ENCRYPTION_KEY=<the first value>
# Where people can ask about the site, shown on its public About, Privacy and Terms pages
CONTACT_URL=mailto:you@example.com
# From Google, in step 6; leave empty for now
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
```

```bash
chmod 600 .env
```

Keep a copy of `.env` somewhere safe, away from the server. **`ENCRYPTION_KEY` must never
change**: without it the stored authenticator secret and Gmail token can't be read (you would
reset the authenticator and connect Gmail again; your data is otherwise fine).

Every other setting has a sensible default; they are all listed, with comments, in
[.env.example](../.env.example). The compose file sets the production ones itself
(`APP_ENV=production`, secure cookies, the database address, `PUBLIC_URL`, the trusted proxy).

## 4. Start it

```bash
dc up -d --build                          # the first build takes a few minutes
dc ps                                     # db healthy, app healthy after about a minute
curl https://mail.example.com/api/health  # {"status":"ok",...}
```

Caddy gets the certificate the first time someone visits. If the health check fails with a
certificate error, check step 1 and that ports 80 and 443 reach the server (`dc logs caddy`).

## 5. Your admin account

```bash
dc exec app python -m app.cli create-admin    # asks for a username and a password (12+ characters)
```

Open https://mail.example.com and sign in. The first sign-in shows a QR code: scan it with your
authenticator app and enter the code. From then on, every sign-in needs the password and a code.

## 6. Connect Gmail

1. Follow [GOOGLE_SETUP.md](GOOGLE_SETUP.md) to make the Google Cloud project and OAuth client,
   using your own address (`https://mail.example.com/api/gmail/oauth/callback` and so on).
2. Put the client ID and secret into `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`) and
   apply them:

   ```bash
   dc up -d
   ```

3. In the app: **Settings › Gmail connection › Connect Gmail**. Google shows "Google hasn't
   verified this app" for your own unverified app: choose **Advanced › Go to … (unsafe)** and
   allow access. You come back to Settings and the first sync reads your mailbox (a large
   mailbox takes a while; you can watch it there).

Then look around: **Analysis** for what fills the mailbox, **Rules** to tidy it (every rule is
previewed and approved before it acts, and never touches starred mail), **Archive** to keep
emails with their attachments on your server.

## 7. Optional: AI categories

A language model on your own PC can sort every email into categories (job adverts,
newsletters, receipts...) that rules can use. See [AI_CATEGORIES.md](AI_CATEGORIES.md).

## Backups

Two things hold your data: the database (rules, history, the synced metadata) and the `data`
volume (archived emails). Back up both, plus `.env`:

```bash
dc exec -T db pg_dump -U gmail -d gmail --clean --if-exists | gzip > mail-tidy-db-$(date +%F).sql.gz
docker run --rm -v mail-tidy_data:/data -v "$PWD":/backup alpine \
  tar czf /backup/mail-tidy-archive-$(date +%F).tar.gz -C /data archive
```

Copy those files off the server (a cron job and `rsync`, or your provider's backups). Archived
emails are written once and never changed, so copying only new files works well.

To restore on a fresh server, after steps 1 to 4 with the same `.env`:

```bash
gunzip -c mail-tidy-db-<date>.sql.gz | dc exec -T db psql -U gmail -d gmail
docker run --rm -v mail-tidy_data:/data -v "$PWD":/backup alpine \
  tar xzf /backup/mail-tidy-archive-<date>.tar.gz -C /data
dc restart app
```

## Updating

```bash
git pull
dc up -d --build
```

Database changes (migrations) run by themselves when the app starts. Take a backup first.

## Troubleshooting

| What you see | What to do |
|---|---|
| Certificate error, or the site doesn't load | DNS must point at the server and ports 80 and 443 must be open: `dig +short mail.example.com`, `dc logs caddy` |
| Signed in, then straight back to the sign-in page | The site must be opened over `https://` at `SITE_DOMAIN` exactly |
| Google says `redirect_uri_mismatch` | The OAuth client's redirect URI must be exactly `https://mail.example.com/api/gmail/oauth/callback` |
| "Google isn't set up on this server yet" | `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`, then `dc up -d` |
| A sync fails with "Google has ended this app's access" | **Settings › Gmail connection › Reconnect Gmail**. If it happens every 7 days, the Google app is still in "Testing": publish it ([GOOGLE_SETUP.md](GOOGLE_SETUP.md)) |
| `Too many failed attempts` | Wait 15 minutes, or `dc exec app python -m app.cli reset-password` |
| Lost the authenticator | `dc exec app python -m app.cli reset-totp`, then sign in to set it up again |
| `Pool overlaps with other one on this address space` when starting | The fixed network `172.30.80.0/24` in compose.production.yaml clashes with one on your server: change the subnet and the two addresses in it |
| Something else | `dc logs app --tail 200` |

## Hosting it another way

If you already run a reverse proxy or a PostgreSQL server, you don't need this compose file:
[DEPLOY.md](DEPLOY.md) lists exactly what the app needs from a host (one image, a database,
HTTPS in front, a persistent folder, the settings).
