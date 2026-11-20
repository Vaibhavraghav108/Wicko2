# WhatsApp Auto-Reply Agent

An intelligent WhatsApp bot that mimics your personal texting style to auto-reply to close contacts while you're busy. Uses a local LLM (Ollama) for natural, human-like conversations with a safety gatekeeper to escalate sensitive messages.

## Architecture

```
Incoming WhatsApp message
        │
        ▼
  ┌─────────────┐     ┌──────────────┐     ┌───────────┐
  │    WAHA     │────▶│  FastAPI     │────▶│  Ollama   │
  │ (WhatsApp   │     │  Webhook     │     │  (LLM)    │
  │  HTTP API)  │     │  :8000       │     │  :11434   │
  └─────────────┘     └──────┬───────┘     └───────────┘
                             │
                             ▼
                      ┌──────────────┐
                      │  PostgreSQL  │
                      │  :5433       │
                      └──────────────┘
```

## Features

- **English-only replies** — LLM understands English or Hinglish incoming messages and drafts short replies in English
- **Safety gatekeeper** — A second LLM call classifies each draft as safe-to-send or escalate-to-human
- **Whitelist only** — Only responds to approved contacts
- **Rate limiting** — Configurable max replies per contact per hour
- **Kill switch** — Text `PAUSE_BOT` to your own number to pause; `RESUME_BOT` to resume
- **Escalation alerts** — Sensitive/intrusive messages are forwarded to you via WhatsApp with the draft
- **Human-like delays** — Randomized reply delays (2–10s) with occasional long "distracted" pauses
- **Conversation memory** — Maintains recent message history for context-aware replies
- **Group message ignore** — Automatically ignores group chat messages
- **Webhook auth** — Optional shared secret to authenticate incoming WAHA webhooks

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) & [Docker Compose](https://docs.docker.com/compose/install/)
- Python 3.10+ (`python3` and `venv`)
- [Ollama](https://ollama.ai/) installed locally

## Quick Start

### 1. Clone & configure

```bash
cp .env.example .env
```

Edit `.env` and set your WhatsApp number and replace the WAHA credential placeholders with random secrets:

```ini
MY_NUMBER=919XXXXXXXXX
OLLAMA_MODEL=qwen3:4b-instruct
WAHA_API_KEY=<random secret>
WAHA_DASHBOARD_PASSWORD=<random password>
```

### 2. Start infrastructure

```bash
docker compose up -d
```

This starts PostgreSQL 16 on `POSTGRES_PORT` (default `5433`) and WAHA on `WAHA_PORT` (default `3000`). If either port is in use, change its value in `.env` and update `DATABASE_URL` or `WAHA_BASE_URL` to match. Both ports bind to localhost.

### 3. Scan QR code

Open WAHA at `http://localhost:3000` (or your `WAHA_PORT`), sign in with `WAHA_DASHBOARD_USERNAME` and `WAHA_DASHBOARD_PASSWORD`, start a session named `default`, and scan its QR code with WhatsApp. The session name must match `WAHA_SESSION` in `.env`.

### 4. Seed whitelisted contacts

Edit `seed_whitelist.sql` with real phone numbers, then run:

```bash
docker exec -i $(docker ps -q -f name=postgres) psql -U postgres -d whatsapp_agent < seed_whitelist.sql
```

### 5. Pull LLM model & start Ollama

```bash
ollama pull qwen3:4b-instruct
# Run only if Ollama is not already running:
ollama serve
```

> Set `OLLAMA_MODEL` in `.env` to match your preferred model.

### 6. Install Python deps & run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

Open the admin panel at `http://localhost:8000/admin/`. This project's WAHA forwards incoming messages to `/webhook/wicko2`. Add and whitelist contacts in the admin panel before testing replies. `MY_NUMBER` also needs to be whitelisted for the kill switch. The admin panel has no login, so run this only on a trusted computer/network.

To check the services:

```bash
docker compose ps
ollama list
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8000/admin/
```

For this checkout, `.env` uses `POSTGRES_PORT=5434` and `WAHA_PORT=3001` because another project already uses the default ports. Open WAHA at `http://localhost:3001` here.

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5433/whatsapp_agent` | PostgreSQL connection string; port must match `POSTGRES_PORT` |
| `POSTGRES_PORT` | `5433` | PostgreSQL host port |
| `WAHA_PORT` | `3000` | WAHA host port |
| `WAHA_BASE_URL` | `http://localhost:3000` | WAHA API endpoint |
| `WAHA_SESSION` | `default` | WAHA session name |
| `WAHA_API_KEY` | — | API key for WAHA authentication |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `qwen3:4b-instruct` in `.env.example` | LLM model name; admin settings can override this in the database |
| `WAHA_DASHBOARD_USERNAME` | `admin` | WAHA dashboard username |
| `WAHA_DASHBOARD_PASSWORD` | — | WAHA dashboard password |
| `MY_NUMBER` | — | Your WhatsApp number (for kill switch & notifications) |
| `RATE_LIMIT_PER_HOUR` | `15` | Max auto-replies per contact per hour |
| `MAX_HISTORY` | `15` | Recent messages kept for context |
| `KILL_SWITCH_KEYWORD` | `PAUSE_BOT` | Keyword to pause the bot |
| `WEBHOOK_SECRET` | — | Shared secret to authenticate WAHA webhooks |
| `LONG_PAUSE_PROBABILITY` | `0.03` | Chance of a long "distracted" pause |
| `LONG_PAUSE_MIN_SECONDS` | `60` | Min distracted pause duration |
| `LONG_PAUSE_MAX_SECONDS` | `180` | Max distracted pause duration |

## How It Works

1. **Message received** — WAHA sends a webhook to `POST /webhook`
2. **Filter** — Group messages & non-whitelisted contacts are dropped
3. **Kill switch** — If the message is `PAUSE_BOT`/`RESUME_BOT` from your number, toggle paused state
4. **Rate limit** — Contact's hourly reply count is checked
5. **Generate draft** — Last N messages + style examples + incoming message → LLM generates a draft reply
6. **Gatekeeper** — A second LLM call classifies the draft as `send` or `escalate`
7. **Escalate** — If unsafe, logged to DB and you get a WhatsApp notification with the draft
8. **Send** — If safe, reply is sent after a human-like delay

## Project Structure

```
├── app/
│   ├── main.py          # FastAPI entry point & server
│   ├── config.py        # Environment variable config
│   ├── webhook.py       # Message processing pipeline
│   ├── utils.py         # WAHA API helpers (send, parse, notify)
│   ├── scheduler.py     # Human-like delay simulation
│   ├── chains.py        # LangChain LLM setup
│   ├── prompts.py       # LLM system prompts & gatekeeper rubric
│   └── database.py      # PostgreSQL access layer
├── docker-compose.yml   # Postgres + WAHA services
├── requirements.txt     # Python dependencies
├── seed_whitelist.sql   # Whitelist seed template
├── style_examples.md    # Texting style examples for the LLM
└── .env.example         # Environment template
```

## Style Examples

Edit `style_examples.md` to add your own real WhatsApp messages. These examples guide the tone; replies remain in English even if an example is in Hinglish.

## Kill Switch

When active, the bot drops all incoming messages silently. Toggle by sending `PAUSE_BOT` / `RESUME_BOT` to your own number (must be whitelisted).

## License

MIT
