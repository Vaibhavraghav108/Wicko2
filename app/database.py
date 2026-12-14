import asyncio
import logging
from typing import Optional

import asyncpg

from app.config import DATABASE_URL

logger = logging.getLogger(__name__)

_pool: Optional[asyncpg.Pool] = None

CREATE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS contacts (
    id SERIAL PRIMARY KEY,
    wa_number VARCHAR(50) UNIQUE NOT NULL,
    name TEXT,
    whitelisted BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER REFERENCES contacts(id),
    role VARCHAR(10) NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS escalations (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER REFERENCES contacts(id),
    incoming_message TEXT NOT NULL,
    draft_reply TEXT,
    status VARCHAR(20) DEFAULT 'pending',
    resolved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS bot_state (
    id SERIAL PRIMARY KEY,
    key VARCHAR(50) UNIQUE NOT NULL,
    value TEXT NOT NULL
);

-- source: 'bot' for automatic replies, 'owner' for messages the owner typed.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'bot';
CREATE INDEX IF NOT EXISTS messages_contact_idx ON messages (contact_id, id);

CREATE TABLE IF NOT EXISTS style_samples (
    id SERIAL PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id),
    incoming TEXT NOT NULL,
    reply TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (contact_id, incoming, reply)
);

INSERT INTO bot_state (key, value) VALUES ('paused', 'false')
ON CONFLICT (key) DO NOTHING;
"""


async def init_db():
    global _pool
    for attempt in range(30):
        try:
            _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
            break
        except (OSError, asyncpg.CannotConnectNowError):
            # Postgres may still be starting in its container.
            if attempt == 29:
                raise
            if attempt == 0:
                logger.info("Waiting for the database...")
            await asyncio.sleep(1)
    async with _pool.acquire() as conn:
        await conn.execute(CREATE_TABLES_SQL)


async def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool not initialized. Call init_db() first.")
    return _pool


async def get_contact_by_number(wa_number: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, wa_number, name, whitelisted FROM contacts WHERE wa_number = $1",
            wa_number,
        )
        return dict(row) if row else None


async def get_or_create_contact(wa_number: str, name: Optional[str] = None) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, wa_number, name, whitelisted FROM contacts WHERE wa_number = $1",
            wa_number,
        )
        if row:
            return dict(row)
        row = await conn.fetchrow(
            "INSERT INTO contacts (wa_number, name) VALUES ($1, $2) "
            "ON CONFLICT (wa_number) DO UPDATE SET wa_number = EXCLUDED.wa_number "
            "RETURNING id, wa_number, name, whitelisted",
            wa_number, name or wa_number,
        )
        return dict(row)


async def save_message(contact_id: int, role: str, content: str, source: str = "bot") -> int:
    pool = await get_pool()
    return await pool.fetchval(
        "INSERT INTO messages (contact_id, role, content, source) VALUES ($1, $2, $3, $4) RETURNING id",
        contact_id, role, content, source,
    )


async def fetch_history(contact_id: int, before_id: int, n: int = 15) -> list[dict]:
    """The n messages before `before_id`, oldest first."""
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT role, content FROM messages WHERE contact_id = $1 AND id < $2 ORDER BY id DESC LIMIT $3",
        contact_id, before_id, n,
    )
    return [dict(r) for r in reversed(rows)]


async def last_message(contact_id: int) -> Optional[dict]:
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT role, content FROM messages WHERE contact_id = $1 ORDER BY id DESC LIMIT 1", contact_id,
    )
    return dict(row) if row else None


async def hourly_reply_count(contact_id: int) -> int:
    pool = await get_pool()
    return await pool.fetchval(
        "SELECT COUNT(*) FROM messages WHERE contact_id = $1 AND role = 'assistant' AND source = 'bot' "
        "AND created_at > now() - interval '1 hour'",
        contact_id,
    )


async def daily_reply_count() -> int:
    pool = await get_pool()
    return await pool.fetchval(
        "SELECT COUNT(*) FROM messages WHERE role = 'assistant' AND source = 'bot' "
        "AND created_at > now() - interval '24 hours'",
    )


async def owner_is_active(contact_id: int, minutes: int) -> bool:
    """Whether the owner typed in this chat within the last `minutes`."""
    pool = await get_pool()
    return await pool.fetchval(
        "SELECT EXISTS (SELECT 1 FROM messages WHERE contact_id = $1 AND source = 'owner' "
        "AND created_at > now() - make_interval(mins => $2))",
        contact_id, minutes,
    )


async def fetch_bot_replies(contact_id: int) -> set[str]:
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT DISTINCT content FROM messages WHERE contact_id = $1 AND role = 'assistant' AND source = 'bot'",
        contact_id,
    )
    return {r["content"] for r in rows}


async def add_style_sample(contact_id: int, incoming: str, reply: str) -> bool:
    """Returns False when the sample was already known."""
    pool = await get_pool()
    return await pool.fetchval(
        "INSERT INTO style_samples (contact_id, incoming, reply) VALUES ($1, $2, $3) "
        "ON CONFLICT DO NOTHING RETURNING TRUE",
        contact_id, incoming, reply,
    ) or False


async def fetch_contact_samples(contact_id: int, limit: int) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT incoming, reply FROM style_samples WHERE contact_id = $1 ORDER BY id DESC LIMIT $2",
        contact_id, limit,
    )
    return [dict(r) for r in rows]


async def fetch_recent_owner_replies(limit: int = 200) -> list[str]:
    pool = await get_pool()
    rows = await pool.fetch("SELECT reply FROM style_samples ORDER BY id DESC LIMIT $1", limit)
    return [r["reply"] for r in rows]


async def count_style_samples() -> int:
    pool = await get_pool()
    return await pool.fetchval("SELECT COUNT(*) FROM style_samples")


async def clear_style_samples():
    pool = await get_pool()
    await pool.execute("DELETE FROM style_samples")


async def log_escalation(contact_id: int, incoming_message: str, draft_reply: Optional[str] = None):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO escalations (contact_id, incoming_message, draft_reply) VALUES ($1, $2, $3)",
            contact_id, incoming_message, draft_reply,
        )


async def get_state(key: str) -> Optional[str]:
    pool = await get_pool()
    return await pool.fetchval("SELECT value FROM bot_state WHERE key = $1", key)


async def set_state(key: str, value: str):
    pool = await get_pool()
    await pool.execute(
        "INSERT INTO bot_state (key, value) VALUES ($1, $2) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        key, value,
    )


async def is_paused() -> bool:
    return await get_state("paused") == "true"


async def set_paused(paused: bool):
    await set_state("paused", "true" if paused else "false")


async def get_custom_model() -> Optional[str]:
    return await get_state("ollama_model")


async def set_custom_model(model: str):
    await set_state("ollama_model", model)


async def get_reply_language() -> str:
    """"english" (default) or "match" to answer in the friend's language."""
    return await get_state("reply_language") or "english"


async def set_reply_language(language: str):
    await set_state("reply_language", language)


async def get_contact(contact_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, wa_number, name, whitelisted, created_at FROM contacts WHERE id = $1",
            contact_id,
        )
        return dict(row) if row else None


async def fetch_all_contacts() -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, wa_number, name, whitelisted, created_at FROM contacts ORDER BY created_at DESC"
        )
        return [dict(r) for r in rows]


async def add_contact(wa_number: str, name: Optional[str] = None) -> dict:
    """Add someone the bot may reply to, or allow them if already known."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO contacts (wa_number, name, whitelisted) VALUES ($1, $2, TRUE) "
            "ON CONFLICT (wa_number) DO UPDATE SET whitelisted = TRUE "
            "RETURNING id, wa_number, name, whitelisted, created_at",
            wa_number, name or wa_number,
        )
        return dict(row)


async def set_whitelisted(contact_id: int, whitelisted: bool):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE contacts SET whitelisted = $1 WHERE id = $2",
            whitelisted, contact_id,
        )


async def fetch_pending_escalations() -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT e.id, e.incoming_message, e.draft_reply, e.status, e.created_at,
                   c.wa_number, c.name
            FROM escalations e
            JOIN contacts c ON c.id = e.contact_id
            WHERE e.status = 'pending'
            ORDER BY e.created_at DESC
        """)
        return [dict(r) for r in rows]


async def fetch_recent_resolved_escalations(limit: int = 20) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT e.id, e.incoming_message, e.draft_reply, e.status, e.created_at, e.resolved_at,
                   c.wa_number, c.name
            FROM escalations e
            JOIN contacts c ON c.id = e.contact_id
            WHERE e.status IN ('approved', 'rejected')
            ORDER BY e.resolved_at DESC
            LIMIT $1
        """, limit)
        return [dict(r) for r in rows]


async def get_escalation(escalation_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT e.id, e.incoming_message, e.draft_reply, e.status, e.created_at, e.resolved_at,
                   c.id as contact_id, c.wa_number, c.name
            FROM escalations e
            JOIN contacts c ON c.id = e.contact_id
            WHERE e.id = $1
        """, escalation_id)
        return dict(row) if row else None


async def resolve_escalation(escalation_id: int, status: str) -> bool:
    """Resolve a pending escalation. False if it was already resolved (e.g. a double click)."""
    pool = await get_pool()
    return await pool.fetchval(
        "UPDATE escalations SET status = $1, resolved_at = now() "
        "WHERE id = $2 AND status = 'pending' RETURNING TRUE",
        status, escalation_id,
    ) or False


async def reopen_escalation(escalation_id: int):
    pool = await get_pool()
    await pool.execute(
        "UPDATE escalations SET status = 'pending', resolved_at = NULL WHERE id = $1", escalation_id,
    )


async def get_dashboard_stats() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        total_contacts = await conn.fetchval("SELECT COUNT(*) FROM contacts")
        whitelisted = await conn.fetchval("SELECT COUNT(*) FROM contacts WHERE whitelisted = TRUE")
        pending = await conn.fetchval("SELECT COUNT(*) FROM escalations WHERE status = 'pending'")
        total_messages = await conn.fetchval("SELECT COUNT(*) FROM messages")
        messages_today = await conn.fetchval("SELECT COUNT(*) FROM messages WHERE created_at > now() - interval '24 hours'")
        resolved_today = await conn.fetchval("SELECT COUNT(*) FROM escalations WHERE resolved_at > now() - interval '24 hours'")
        return {
            "total_contacts": total_contacts or 0,
            "whitelisted_contacts": whitelisted or 0,
            "pending_escalations": pending or 0,
            "total_messages": total_messages or 0,
            "messages_today": messages_today or 0,
            "resolved_today": resolved_today or 0,
        }
