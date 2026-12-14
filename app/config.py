import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/whatsapp_agent")
WAHA_BASE_URL = os.getenv("WAHA_BASE_URL", "http://localhost:3000")
WAHA_SESSION = os.getenv("WAHA_SESSION", "default")
WAHA_API_KEY = os.getenv("WAHA_API_KEY")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct")
# How long Ollama keeps the model in memory. Reloading it costs several seconds.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
MY_NUMBER = os.getenv("MY_NUMBER") or None
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

STYLE_EXAMPLES_PATH = BASE_DIR / os.getenv("STYLE_EXAMPLES_PATH", "style_examples.md")
TEMPLATES_DIR = BASE_DIR / "templates"
MAX_HISTORY = int(os.getenv("MAX_HISTORY", "15"))

KILL_SWITCH_KEYWORD = os.getenv("KILL_SWITCH_KEYWORD", "PAUSE_BOT").upper()
KILL_SWITCH_RESUME_KEYWORD = os.getenv("KILL_SWITCH_RESUME_KEYWORD", "RESUME_BOT").upper()

# Wait this long for a follow-up message, so a burst of texts gets one reply.
REPLY_WAIT_SECONDS = float(os.getenv("REPLY_WAIT_SECONDS", "2"))
# After the owner types in a chat, the bot stays out of it for this long.
OWNER_TAKEOVER_MINUTES = int(os.getenv("OWNER_TAKEOVER_MINUTES", "10"))
# Messages older than this (e.g. delivered after the computer was off) get no auto-reply.
MAX_MESSAGE_AGE_SECONDS = int(os.getenv("MAX_MESSAGE_AGE_SECONDS", "300"))

RATE_LIMIT_PER_HOUR = int(os.getenv("RATE_LIMIT_PER_HOUR", "15"))
DAILY_REPLY_LIMIT = int(os.getenv("DAILY_REPLY_LIMIT", "150"))
