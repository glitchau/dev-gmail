# AI categories: the worker on your GPU PC

With this on, every email gets a category (job advert, newsletter, receipt...) from a language
model running on **your own PC**. Rules can use the category, and the analysis shows space per
category. Decisions: D-021 to D-023.

```
 The site (server)                                   Your GPU PC
 ─────────────────                                   ───────────
 /api/worker/claim  ◀── HTTPS, worker key ───────  worker  (python -m app.worker)
   sender, subject, snippet, start of the text            │ localhost only
   (read from Gmail just then, never stored)              ▼
 /api/worker/results ◀── category + how sure ─────  Ollama 127.0.0.1:11434, qwen2.5:7b
```

- The worker only connects **out** to the site, like your browser does: no port is opened on
  the PC, and Tailscale isn't needed.
- What leaves the server for the PC, per email: sender, subject, Gmail's preview and the first
  2,000 characters of the text. Nothing else, and nothing goes anywhere else. The server keeps
  only the category, how sure the model was, and which model.
- If the PC is off or asleep, emails simply wait. New mail is done first, then the rest of the
  mailbox, newest first. On an RTX 3060 Ti, `qwen2.5:7b` takes about 0.2 s an email once loaded.

## 1. Ollama and the model (once)

Install [Ollama](https://ollama.com/download) on the PC with the GPU (an NVIDIA card with 8 GB
of memory, or Apple silicon, is plenty), then add the text model (about 4.7 GB):

```powershell
ollama pull qwen2.5:7b
ollama list                     # shows qwen2.5:7b
```

## 2. The worker key

On the site: **Settings › AI categories › Make a worker key**. It is shown once. A new key
stops the old one; **Remove the key** turns the worker off.

## 3. The worker's settings

In a clone of this repository on the PC, with [uv](https://docs.astral.sh/uv/) and Python 3.12
(`cd backend; uv sync` makes `backend\.venv`; no database is needed on the PC). On Windows:

```powershell
Copy-Item .env.worker.example .env.worker
notepad .env.worker             # MAILTIDY_WORKER_KEY=<the key>
scripts\worker.ps1 once         # one batch, to check: "Categorised 10 emails."
```

`.env.worker` is git-ignored and never goes into the image. Other settings in it: the model,
how many emails per request, how long to wait when there is nothing to do.

## 4. Start it at sign-in (Windows)

```powershell
scripts\worker.ps1 install      # the task 'Mail Tidy AI worker', started now and at every sign-in
scripts\worker.ps1 status       # running? and the end of data\worker.log
scripts\worker.ps1 remove       # stop it for good
```

It restarts by itself (up to 10 times, a minute apart) if it fails, and every 15 minutes the
task starts it again if it isn't running (say it was stopped from outside, which doesn't count
as a failure; D-045). Run `install` again after updating, to register the task this way. Its
log is `data\worker.log` (git-ignored).

### On macOS or Linux

The worker is plain Python; only `scripts/worker.ps1` is Windows-specific:

```bash
cp .env.worker.example .env.worker          # set MAILTIDY_SITE_URL and MAILTIDY_WORKER_KEY
cd backend && uv sync
uv run python -m app.worker --once          # one batch, to check
```

To keep it running, for example as a systemd user service on Linux
(`~/.config/systemd/user/mail-tidy-worker.service`; use your clone's path and `which uv`):

```ini
[Unit]
Description=Mail Tidy AI worker
After=network-online.target

[Service]
WorkingDirectory=%h/mail-tidy/backend
ExecStart=%h/.local/bin/uv run python -m app.worker
Restart=always
RestartSec=60

[Install]
WantedBy=default.target
```

```bash
systemctl --user enable --now mail-tidy-worker
journalctl --user -u mail-tidy-worker -f    # its log
```

On macOS, a launchd agent or simply leaving `uv run python -m app.worker` running in a terminal
does the same.

## 5. Using it

- **Settings › AI categories** shows whether the worker is running, how many emails are done,
  and the list. Edit, add, remove or reorder categories there; the short description tells the
  model what belongs in each. **Saving a changed list categorises every email again.**
- **Analysis › AI categories**: emails and space per category, with **Make a rule**.
- **Rules**: the condition **AI category**, with **Only when the model is at least 60/70/80/90%
  sure** (80% by default). Emails the model hasn't sorted yet never match, and the preview
  shows exactly what a run would touch, as for every rule.
- The model's "how sure" is its own estimate: treat 90% as "clearly", not as a measured rate.
  Preview a rule before approving it.

## 6. Pausing it

Settings › AI categories can pause it for an hour, until 7:00, or until you resume, and can
limit it to set hours (for example 22:00 to 07:00, so the GPU is free in the day). While paused
the site gives the worker no emails, so it just waits (it asks every few minutes); nothing on
the PC needs changing, and it carries on by itself when the pause ends (D-036).

## Troubleshooting

| What you see | What to do |
|---|---|
| `The site doesn't accept this key` in the log | Make a new key in Settings and put it in `.env.worker` |
| `Can't reach the site or Ollama` | Is the PC online, and is Ollama running (taskbar icon; `curl.exe http://127.0.0.1:11434/api/tags`)? |
| Settings says "Worker not seen lately" | `scripts\worker.ps1 status`; the PC may be asleep or signed out. A stopped worker comes back within 15 minutes; `Start-ScheduledTask 'Mail Tidy AI worker'` starts it now |
| Categories look wrong | Sharpen the descriptions in Settings (that re-categorises), or raise the rule's floor |
