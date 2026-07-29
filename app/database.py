import asyncpg
from typing import Optional
from app.config import DATABASE_URL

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

INSERT INTO bot_state (key, value) VALUES ('paused', 'false')
ON CONFLICT (key) DO NOTHING;
"""


async def init_db():
    global _pool
    _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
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
            "INSERT INTO contacts (wa_number, name) VALUES ($1, $2) RETURNING id, wa_number, name, whitelisted",
            wa_number, name or wa_number,
        )
        return dict(row)


async def save_message(contact_id: int, role: str, content: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO messages (contact_id, role, content) VALUES ($1, $2, $3)",
            contact_id, role, content,
        )


async def fetch_last_n_messages(contact_id: int, n: int = 15) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT role, content FROM messages WHERE contact_id = $1 ORDER BY created_at DESC LIMIT $2",
            contact_id, n,
        )
        rows.reverse()
        return [dict(r) for r in rows]


async def hourly_reply_count(contact_id: int) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT COUNT(*) as cnt FROM messages WHERE contact_id = $1 AND role = 'assistant' AND created_at > now() - interval '1 hour'",
            contact_id,
        )
        return row["cnt"] if row else 0


async def log_escalation(contact_id: int, incoming_message: str, draft_reply: Optional[str] = None):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO escalations (contact_id, incoming_message, draft_reply) VALUES ($1, $2, $3)",
            contact_id, incoming_message, draft_reply,
        )


async def is_paused() -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT value FROM bot_state WHERE key = 'paused'",
        )
        return row["value"] == "true" if row else False


async def set_paused(paused: bool):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO bot_state (key, value) VALUES ('paused', $1) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            "true" if paused else "false",
        )


async def get_custom_model() -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT value FROM bot_state WHERE key = 'ollama_model'",
        )
        return row["value"] if row else None


async def set_custom_model(model: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO bot_state (key, value) VALUES ('ollama_model', $1) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            model,
        )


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
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO contacts (wa_number, name) VALUES ($1, $2) RETURNING id, wa_number, name, whitelisted, created_at",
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


async def resolve_escalation(escalation_id: int, status: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE escalations SET status = $1, resolved_at = now() WHERE id = $2",
            status, escalation_id,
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
