"""Client for WAHA, the service that holds the WhatsApp connection."""
import logging
import time
from typing import Optional
from urllib.parse import quote

import httpx

from app.config import MY_NUMBER, WAHA_API_KEY, WAHA_BASE_URL, WAHA_SESSION

logger = logging.getLogger(__name__)

SENT_MEMORY_SECONDS = 180
_recently_sent: dict[tuple[str, str], float] = {}
_lid_cache: dict[str, str] = {}


def _client(timeout: float = 15) -> httpx.AsyncClient:
    headers = {"X-Api-Key": WAHA_API_KEY} if WAHA_API_KEY else {}
    return httpx.AsyncClient(base_url=WAHA_BASE_URL, headers=headers, timeout=timeout)


async def get_session() -> dict:
    """Current session: {"status": ..., "me": ...}.

    Adds two statuses of our own: UNREACHABLE (WAHA is not up) and
    UNAUTHORIZED (wrong WAHA_API_KEY).
    """
    try:
        async with _client(5) as client:
            resp = await client.get(f"/api/sessions/{WAHA_SESSION}")
    except httpx.HTTPError:
        return {"status": "UNREACHABLE", "me": None}
    if resp.status_code == 404:
        return {"status": "STOPPED", "me": None}
    if resp.status_code in (401, 403):
        return {"status": "UNAUTHORIZED", "me": None}
    if resp.status_code != 200:
        return {"status": "UNREACHABLE", "me": None}
    data = resp.json()
    return {"status": data.get("status", "UNREACHABLE"), "me": data.get("me")}


async def start_session():
    async with _client(30) as client:
        resp = await client.post(f"/api/sessions/{WAHA_SESSION}/start")
        if resp.status_code == 404:
            resp = await client.post("/api/sessions", json={"name": WAHA_SESSION, "start": True})
        resp.raise_for_status()


async def restart_session():
    async with _client(30) as client:
        resp = await client.post(f"/api/sessions/{WAHA_SESSION}/restart")
        resp.raise_for_status()


async def logout_session():
    async with _client(30) as client:
        resp = await client.post(f"/api/sessions/{WAHA_SESSION}/logout")
        resp.raise_for_status()


async def get_qr() -> Optional[bytes]:
    try:
        async with _client() as client:
            resp = await client.get(
                f"/api/{WAHA_SESSION}/auth/qr",
                params={"format": "image"},
                headers={"Accept": "image/png"},
            )
    except httpx.HTTPError:
        return None
    return resp.content if resp.status_code == 200 else None


async def send_text(to_number: str, text: str) -> bool:
    key = (to_number, text)
    _recently_sent[key] = time.monotonic()
    try:
        async with _client() as client:
            resp = await client.post(
                "/api/sendText",
                json={"session": WAHA_SESSION, "chatId": f"{to_number}@c.us", "text": text},
            )
            resp.raise_for_status()
        return True
    except httpx.HTTPError as e:
        # On a timeout the message may still have gone out, so keep remembering it.
        if not isinstance(e, httpx.TimeoutException):
            _recently_sent.pop(key, None)
        logger.error("Failed to send to %s: %s", to_number, e)
        return False


def was_sent_by_bot(number: str, text: str) -> bool:
    """WAHA echoes our own messages back. Recognise them even without a `source`."""
    now = time.monotonic()
    for key, sent_at in list(_recently_sent.items()):
        if now - sent_at > SENT_MEMORY_SECONDS:
            del _recently_sent[key]
    return (number, text) in _recently_sent


async def notify_owner(text: str):
    """Message the owner: MY_NUMBER if set, otherwise the connected account itself."""
    number = MY_NUMBER
    if not number:
        me = (await get_session()).get("me") or {}
        number = (me.get("id") or "").split("@")[0].split(":")[0]
    if number:
        await send_text(number, text)


async def resolve_number(chat_id: str) -> Optional[str]:
    """Phone number for a one-to-one chat id. None for groups, channels and status."""
    user, _, server = (chat_id or "").partition("@")
    user = user.split(":")[0]
    if server in ("c.us", "s.whatsapp.net"):
        return user or None
    if server != "lid":
        return None
    if user in _lid_cache:
        return _lid_cache[user]
    try:
        async with _client() as client:
            resp = await client.get(f"/api/{WAHA_SESSION}/lids/{quote(f'{user}@lid', safe='')}")
            resp.raise_for_status()
            number = (resp.json().get("pn") or "").split("@")[0]
    except httpx.HTTPError as e:
        logger.error("Could not resolve %s: %s", chat_id, e)
        return None
    if not number:
        logger.warning("No phone number known for %s", chat_id)
        return None
    _lid_cache[user] = number
    return number


async def fetch_chat(number: str, limit: int = 200) -> list[dict]:
    """Recent messages with one person, oldest first."""
    async with _client(60) as client:
        async def messages(chat_id: str) -> list[dict]:
            resp = await client.get(
                f"/api/{WAHA_SESSION}/chats/{quote(chat_id, safe='')}/messages",
                params={"limit": limit, "downloadMedia": "false"},
            )
            resp.raise_for_status()
            return resp.json()

        found = await messages(f"{number}@c.us")
        if not found:
            # WhatsApp may file the chat under the person's hidden id instead of their number.
            resp = await client.get(f"/api/{WAHA_SESSION}/lids/pn/{number}")
            lid = resp.json().get("lid") if resp.status_code == 200 else None
            found = await messages(lid) if lid else []
    return sorted(found, key=lambda m: m.get("timestamp") or 0)
