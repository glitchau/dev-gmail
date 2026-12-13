# Mail Tidy (dev-gmail)

A self-hosted website for tidying one Gmail mailbox: see what fills it, clear it out with rules
(for example "move job adverts older than 14 days to the Bin"), and archive the emails you want
to keep, with their attachments, on your own server instead of in Gmail.

You run your own copy, for your own mailbox, with your own Google Cloud project: nothing goes
through anyone else's service.

## What it does

- **Analysis**: who sends you the most mail and takes the most space, by sender, domain, year
  and category; unsubscribe candidates; the mail you send; charts and rule ideas.
- **Rules**: move to the Bin, archive, label, mark read or remove from the Inbox. Every rule is
  previewed and approved before it acts, never touches starred mail, and asks first before
  acting on more than 500 emails. Rules run after each automatic sync (every 1 to 24 hours, or
  off) or when you press Sync and run rules, and every run is logged.
- **Archive**: keep chosen emails, with their attachments, on your server; browse, read safely,
  download, or put them back into Gmail.
- **Mail page**: read and act on emails, senders or domains one-off; one-click unsubscribe;
  saved views; keyboard shortcuts (press `?`).
- **AI categories** (optional): a language model on your own PC sorts every email (job advert,
  newsletter, receipt...) for analysis and rules ([docs/AI_CATEGORIES.md](docs/AI_CATEGORIES.md)).
- **Background tasks** in one queue you can reorder, pause and cancel; an activity log.

## How it treats your mail

- Gmail permission `gmail.modify` only: read, label and move to the Bin. It never deletes mail
  permanently.
- It stores email metadata (sender, subject, date, size, labels), not bodies, apart from the
  emails you archive. Everything stays on your server (and, if you turn it on, your own PC for
  the AI categories).
- One admin account, signed in with a password and an authenticator code. The Google token and
  the authenticator secret are stored encrypted.

The details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the site's own privacy page.

## Run your own

**[docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)**: a domain, a small Linux server with Docker,
and about an hour. It uses [compose.production.yaml](compose.production.yaml) (PostgreSQL, the
app, and Caddy for HTTPS) and walks through the Google setup.

To try it on your own computer first (Docker):

```bash
cp .env.example .env     # then set ENCRYPTION_KEY to the output of the next line
docker run --rm python:3.12-alpine python -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
docker compose up --build -d                                 # http://localhost:8000
docker compose run --rm app python -m app.cli create-admin
```

Development with live reload, and the checks: [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md).

## Stack

FastAPI, SQLAlchemy and PostgreSQL; React 19, Vite, Tailwind and TanStack Query; one Docker
image (about 150 MB of memory). The AI worker uses [Ollama](https://ollama.com/).

## Docs

| | |
|---|---|
| [docs/SELF_HOSTING.md](docs/SELF_HOSTING.md) | Your own copy on a server, step by step |
| [docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md) | The one-off Google Cloud project and OAuth client |
| [docs/AI_CATEGORIES.md](docs/AI_CATEGORIES.md) | The optional AI categories and the worker on your PC |
| [docs/RUN_LOCALLY.md](docs/RUN_LOCALLY.md) | Running it on your PC for development, the checks |
| [docs/DEPLOY.md](docs/DEPLOY.md) | What any host needs to run it |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works: sign-in, Gmail sync and actions, rules, archive, security |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why it is built this way |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What was built, in order, and the tests that prove it |
| [CLAUDE.md](CLAUDE.md) | Conventions, for contributors and AI coding agents |

## Licence

[MIT](LICENSE): use it, change it, run it for yourself or others, or sell it. It comes with no
warranty.
