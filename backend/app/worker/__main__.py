"""The AI category worker (D-022): runs on the owner's GPU PC, not on the server.

    uv run python -m app.worker            # keep going (started at sign-in, scripts/worker.ps1)
    uv run python -m app.worker --once     # one batch, then stop

It asks the site for a few emails at a time over HTTPS with its own key, asks the local model in
Ollama (on this PC only) which category each belongs to, and sends back the category and how
sure the model was. When there is nothing to do, or the site or Ollama can't be reached, it
waits and tries again. Settings: `.env.worker` in the repository (see `.env.worker.example`) or
environment variables. It never imports the server's settings: it has no database.
"""

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger("mailtidy.worker")
REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / ".env.worker"


@dataclass
class Config:
    site_url: str
    token: str
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "qwen2.5:7b"
    batch: int = 10
    idle_seconds: float = 300
    retry_seconds: float = 60


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def load_config(path: Path = ENV_FILE) -> Config:
    env = read_env(path) | {k: v for k, v in os.environ.items() if k.startswith("MAILTIDY_")}
    url = env.get("MAILTIDY_SITE_URL", "").rstrip("/")
    token = env.get("MAILTIDY_WORKER_KEY", "")
    if not url or not token:
        raise SystemExit(
            f"Set MAILTIDY_SITE_URL and MAILTIDY_WORKER_KEY in {path} (see .env.worker.example)."
        )
    return Config(
        site_url=url,
        token=token,
        ollama_url=env.get("MAILTIDY_OLLAMA_URL", Config.ollama_url).rstrip("/"),
        model=env.get("MAILTIDY_OLLAMA_MODEL", Config.model),
        batch=int(env.get("MAILTIDY_BATCH", Config.batch)),
        idle_seconds=float(env.get("MAILTIDY_IDLE_SECONDS", Config.idle_seconds)),
    )


SYSTEM = (
    "You sort one person's emails into categories. Use only the categories given; answer "
    "'other' if none fits well. Say how sure you are from 0 to 1: 0.9 or more only when it is "
    "clearly that category. Answer with JSON only."
)


def prompt(categories: list[dict], item: dict) -> str:
    lines = [
        f"- {c['key']}: {c['name']}" + (f" ({c['hint']})" if c["hint"] else "") for c in categories
    ]
    sender = (
        f"{item['from_name']} <{item['from_email']}>" if item["from_name"] else item["from_email"]
    )
    return (
        "Categories:\n" + "\n".join(lines) + "\n- other: none of these\n\n"
        f"From: {sender}\nSubject: {item['subject']}\nPreview: {item['snippet']}\n"
        f"Text:\n{item['body']}\n\nWhich category?"
    )


def classify(http: httpx.Client, config: Config, categories: list[dict], item: dict) -> dict:
    keys = [c["key"] for c in categories] + ["other"]
    response = http.post(
        f"{config.ollama_url}/api/chat",
        json={
            "model": config.model,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0},
            "format": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": keys},
                    "confidence": {"type": "number"},
                },
                "required": ["category", "confidence"],
            },
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt(categories, item)},
            ],
        },
        timeout=120,
    )
    response.raise_for_status()
    try:
        answer = json.loads(response.json()["message"]["content"])
        category = str(answer.get("category", "other"))
        confidence = float(answer.get("confidence", 0))
    except (KeyError, ValueError, TypeError):
        category, confidence = "other", 0.0
    if category not in keys:
        category, confidence = "other", 0.0
    return {
        "gmail_id": item["gmail_id"],
        "category": category,
        "confidence": min(1.0, max(0.0, confidence)),
    }


def run_batch(site: httpx.Client, ollama: httpx.Client, config: Config) -> int:
    """One claim, categorised and sent back. Returns how many emails it handled."""
    claim = site.post("/api/worker/claim", json={"limit": config.batch, "model": config.model})
    claim.raise_for_status()
    data = claim.json()
    if not data["items"]:
        return 0
    results = [classify(ollama, config, data["categories"], item) for item in data["items"]]
    sent = site.post(
        "/api/worker/results",
        json={"version": data["version"], "model": config.model, "results": results},
    )
    if sent.status_code == 409:  # the list changed meanwhile: the next claim has the new one
        log.info("The category list changed; starting again with the new one.")
        return len(results)
    sent.raise_for_status()
    return len(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mail Tidy AI category worker")
    parser.add_argument("--once", action="store_true", help="one batch, then stop")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    config = load_config()
    headers = {"Authorization": f"Bearer {config.token}", "User-Agent": "MailTidy-Worker/1.0"}
    with (
        httpx.Client(base_url=config.site_url, headers=headers, timeout=60) as site,
        httpx.Client() as ollama,
    ):
        while True:
            try:
                done = run_batch(site, ollama, config)
                if done:
                    log.info("Categorised %d emails.", done)
                if args.once:
                    return 0
                if not done:
                    time.sleep(config.idle_seconds)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 401:
                    log.error("The site doesn't accept this key: make a new one in Settings.")
                else:
                    log.warning("The site or Ollama answered %s.", exc.response.status_code)
                if args.once:
                    return 1
                time.sleep(config.retry_seconds)
            except httpx.HTTPError as exc:
                log.warning("Can't reach the site or Ollama (%s); trying again soon.", exc)
                if args.once:
                    return 1
                time.sleep(config.retry_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
