import httpx
import logging
from typing import Optional
from app.config import WAHA_BASE_URL, WAHA_SESSION, MY_NUMBER, WAHA_API_KEY

logger = logging.getLogger(__name__)


def _waha_headers() -> dict:
    return {"X-Api-Key": WAHA_API_KEY} if WAHA_API_KEY else {}


async def send_via_waha(to_number: str, text: str) -> bool:
    url = f"{WAHA_BASE_URL}/api/sendText"
    payload = {
        "session": WAHA_SESSION,
        "chatId": f"{to_number}@c.us",
        "text": text,
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                url,
                json=payload,
                headers=_waha_headers(),
            )
            resp.raise_for_status()
            logger.info("Sent to %s: %s", to_number, text[:60])
            return True
    except Exception as e:
        logger.error("Failed to send to %s: %s", to_number, e)
        return False


async def notify_me(contact_name: str, incoming_message: str, draft: Optional[str] = None, reason: str = "escalation"):
    if not MY_NUMBER:
        logger.warning("MY_NUMBER not set — skipping notification")
        return

    label = "Rate limit" if reason == "rate_limit" else "Escalation"
    summary = f"*{label} from {contact_name}*\n\nIncoming: {incoming_message}"
    if draft:
        summary += f"\n\nDraft: {draft}"
    summary += f"\n\nReason: {reason}"

    await send_via_waha(MY_NUMBER, summary)


async def extract_sender_number(payload: dict) -> Optional[str]:
    try:
        raw = payload.get("payload", {})
        from_field = raw.get("from", "")

        if not from_field:
            return None

        # Old format
        if from_field.endswith("@c.us"):
            return from_field.replace("@c.us", "")

        if from_field.endswith("@s.whatsapp.net"):
            return from_field.replace("@s.whatsapp.net", "")

        # New WAHA LID format
        if from_field.endswith("@lid"):
            url = f"{WAHA_BASE_URL}/api/{WAHA_SESSION}/lids/{from_field.replace('@', '%40')}"

            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(
                    url,
                    headers=_waha_headers(),
                )
                resp.raise_for_status()

            data = resp.json()
            pn = data.get("pn")

            if pn:
                return pn.replace("@c.us", "").replace("@s.whatsapp.net", "")

            logger.warning("No phone mapping found for %s", from_field)
            return None

        return None

    except Exception as e:
        logger.exception("Failed extracting sender number: %s", e)
        return None
def extract_message_text(payload: dict) -> Optional[str]:
    try:
        raw = payload.get("payload", {})
        return raw.get("body") or raw.get("text") or ""
    except Exception:
        return None


def is_group_message(payload: dict) -> bool:
    try:
        raw = payload.get("payload", {})
        if raw.get("isGroup"):
            return True
        return False
    except Exception:
        return False


def extract_sender_name(payload: dict) -> Optional[str]:
    try:
        raw = payload.get("payload", {})
        return raw.get("senderName")
    except Exception:
        return None
