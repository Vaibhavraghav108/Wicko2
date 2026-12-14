import asyncio
import hmac
import logging
import time
from collections import OrderedDict
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from langchain_core.messages import AIMessage, HumanMessage

from app import chains, waha
from app.config import (
    DAILY_REPLY_LIMIT,
    KILL_SWITCH_KEYWORD,
    KILL_SWITCH_RESUME_KEYWORD,
    MAX_HISTORY,
    MAX_MESSAGE_AGE_SECONDS,
    MY_NUMBER,
    OWNER_TAKEOVER_MINUTES,
    RATE_LIMIT_PER_HOUR,
    REPLY_WAIT_SECONDS,
    WEBHOOK_SECRET,
)
from app.database import (
    add_style_sample,
    daily_reply_count,
    fetch_history,
    get_contact_by_number,
    get_or_create_contact,
    get_reply_language,
    hourly_reply_count,
    is_paused,
    last_message,
    log_escalation,
    owner_is_active,
    save_message,
    set_paused,
)
from app.safety import clean_reply, repeated_phrase, review_reason
from app.style import build_style, is_learnable

logger = logging.getLogger(__name__)

router = APIRouter()

# Per contact: the reply being prepared, and the unanswered messages it covers.
_tasks: dict[int, asyncio.Task] = {}
_bursts: dict[int, list[tuple[int, str]]] = {}
_sending: set[int] = set()
_limit_notified: dict[int, float] = {}
_seen_ids: OrderedDict[str, None] = OrderedDict()


def build_history(messages: list[dict]):
    history = []
    for msg in messages:
        if msg["role"] == "user":
            if history and isinstance(history[-1], HumanMessage) and history[-1].content == msg["content"]:
                continue
            history.append(HumanMessage(content=msg["content"]))
        else:
            if repeated_phrase(msg["content"]):
                continue
            history.append(AIMessage(content=msg["content"]))
    return history


def is_duplicate(message_id: Optional[str]) -> bool:
    """WAHA retries deliveries, so the same message can arrive more than once."""
    if not message_id:
        return False
    if message_id in _seen_ids:
        return True
    _seen_ids[message_id] = None
    if len(_seen_ids) > 1000:
        _seen_ids.popitem(last=False)
    return False


def sender_name(message: dict) -> Optional[str]:
    data = message.get("_data") or {}
    info = data.get("Info") or {}
    return info.get("PushName") or data.get("notifyName") or data.get("pushName")


def queue_reply(contact: dict, message_id: int, text: str):
    """Start preparing a reply, replacing one still in preparation for this contact."""
    contact_id = contact["id"]
    if contact_id not in _sending:
        cancel_reply(contact_id, keep_burst=True)
    _bursts.setdefault(contact_id, []).append((message_id, text))
    task = asyncio.create_task(_run_reply(contact))
    _tasks[contact_id] = task


def cancel_reply(contact_id: int, keep_burst: bool = False):
    task = _tasks.get(contact_id)
    if task and contact_id not in _sending:
        task.cancel()
        _tasks.pop(contact_id, None)
    if not keep_burst:
        _bursts.pop(contact_id, None)


def cancel_all_replies():
    for contact_id in list(_tasks):
        cancel_reply(contact_id)


async def _run_reply(contact: dict):
    contact_id = contact["id"]
    try:
        await asyncio.sleep(REPLY_WAIT_SECONDS)
        await reply_to(contact, list(_bursts.get(contact_id, [])))
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Could not reply to contact %d", contact_id)
    finally:
        # A newer message may already have replaced this task. Leave its state alone.
        if _tasks.get(contact_id) is asyncio.current_task():
            del _tasks[contact_id]
            _bursts.pop(contact_id, None)


async def may_reply(contact: dict) -> bool:
    """Checked before drafting and again right before sending."""
    if await is_paused():
        return False
    current = await get_contact_by_number(contact["wa_number"])
    if not current or not current["whitelisted"]:
        return False
    return not await owner_is_active(contact["id"], OWNER_TAKEOVER_MINUTES)


async def escalate(contact: dict, message: str, draft: Optional[str], reason: str):
    await log_escalation(contact["id"], message, draft)
    text = f"*Needs you: {contact['name'] or contact['wa_number']}*\n\nThey said: {message}"
    if draft:
        text += f"\n\nDraft: {draft}"
    await waha.notify_owner(f"{text}\n\nReason: {reason}")
    logger.info("Escalated a message from contact %d: %s", contact["id"], reason)


async def over_limit(contact: dict) -> bool:
    if await hourly_reply_count(contact["id"]) >= RATE_LIMIT_PER_HOUR:
        reason = f"hourly limit of {RATE_LIMIT_PER_HOUR} replies"
    elif await daily_reply_count() >= DAILY_REPLY_LIMIT:
        reason = f"daily limit of {DAILY_REPLY_LIMIT} replies"
    else:
        return False
    logger.warning("Contact %d: reached the %s", contact["id"], reason)
    # Tell the owner once an hour, not for every message.
    if time.monotonic() - _limit_notified.get(contact["id"], float("-inf")) > 3600:
        _limit_notified[contact["id"]] = time.monotonic()
        await waha.notify_owner(
            f"The bot reached its {reason} and is not answering {contact['name'] or contact['wa_number']}."
        )
    return True


async def reply_to(contact: dict, burst: list[tuple[int, str]]):
    if not burst or not await may_reply(contact) or await over_limit(contact):
        return

    contact_id = contact["id"]
    message = "\n".join(text for _, text in burst)
    language = await get_reply_language()
    history = build_history(await fetch_history(contact_id, burst[0][0], MAX_HISTORY))
    started = time.monotonic()

    try:
        style = await build_style(contact_id)
        draft = clean_reply(await chains.draft_reply(message, history, style.prompt, language))
        if style.is_copied(draft):
            draft = clean_reply(await chains.redraft(message, draft, history, style.prompt, language))
    except Exception as e:
        logger.error("Drafting failed: %s", e)
        await escalate(contact, message, None, "the AI model is not available")
        return

    reason = review_reason(message, draft, language)
    if not reason:
        try:
            if not await chains.is_safe(message, draft):
                reason = "flagged by the safety check"
        except Exception as e:
            logger.error("Safety check failed: %s", e)
            reason = "the safety check failed"
    if reason:
        await escalate(contact, message, draft, reason)
        return

    # The owner may have paused the bot or answered while the draft was being written.
    if not await may_reply(contact):
        return

    # From here on a new message must not cancel us between sending and saving.
    _sending.add(contact_id)
    _bursts.pop(contact_id, None)
    try:
        if await waha.send_text(contact["wa_number"], draft):
            await save_message(contact_id, "assistant", draft)
            logger.info("Replied to contact %d, drafted in %.1fs", contact_id, time.monotonic() - started)
        else:
            await log_escalation(contact_id, message, draft)
    finally:
        _sending.discard(contact_id)


async def handle_command(text: str) -> bool:
    command = text.strip().upper()
    if command == KILL_SWITCH_KEYWORD:
        await set_paused(True)
        cancel_all_replies()
        await waha.notify_owner(f"Bot paused. Send {KILL_SWITCH_RESUME_KEYWORD} to turn it back on.")
    elif command == KILL_SWITCH_RESUME_KEYWORD:
        await set_paused(False)
        await waha.notify_owner("Bot resumed.")
    else:
        return False
    logger.info("Command received: %s", command)
    return True


async def handle_own_message(message: dict, text: str):
    """The owner typed something on their phone (or this is an echo of the bot)."""
    if message.get("source") == "api":
        return
    # GOWS leaves `to` empty and puts the chat in `from`. WEBJS puts the chat in `to`.
    number = await waha.resolve_number(message.get("to") or message.get("from"))
    if number and waha.was_sent_by_bot(number, text):
        return
    if await handle_command(text) or not number:
        return
    contact = await get_contact_by_number(number)
    if not contact or not contact["whitelisted"]:
        return

    # The owner is answering personally: drop any reply in preparation and learn from this one.
    cancel_reply(contact["id"])
    previous = await last_message(contact["id"])
    await save_message(contact["id"], "assistant", text or "(media)", source="owner")
    if previous and previous["role"] == "user" and is_learnable(previous["content"]) and is_learnable(text):
        await add_style_sample(contact["id"], previous["content"], text)


async def handle_incoming(message: dict, text: str):
    number = await waha.resolve_number(message.get("from"))
    if not number or not text:
        return
    if number == MY_NUMBER and await handle_command(text):
        return

    contact = await get_contact_by_number(number)
    if not contact:
        # Listed in the panel so the owner can allow them. Their message is not stored.
        await get_or_create_contact(number, sender_name(message))
        return
    if not contact["whitelisted"]:
        return

    message_id = await save_message(contact["id"], "user", text)
    sent_at = message.get("timestamp")
    if sent_at and time.time() - sent_at > MAX_MESSAGE_AGE_SECONDS:
        logger.info("Not replying to an old message from contact %d", contact["id"])
        return
    queue_reply(contact, message_id, text)


@router.post("/webhook")
async def legacy_webhook():
    # An older WAHA container on this machine still posts to this path.
    return {"status": "ignored"}


@router.post("/webhook/wicko2")
async def webhook(request: Request):
    token = request.headers.get("X-Webhook-Secret", "")
    if not WEBHOOK_SECRET or not hmac.compare_digest(token.encode(), WEBHOOK_SECRET.encode()):
        logger.warning("Rejected a webhook without the right secret")
        return JSONResponse({"status": "unauthorized"}, status_code=401)

    try:
        message = (await request.json())["payload"]
        own, text = bool(message.get("fromMe")), message.get("body") or ""
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"status": "ignored"}

    if is_duplicate(message.get("id")):
        return {"status": "duplicate"}
    if own:
        await handle_own_message(message, text)
    else:
        await handle_incoming(message, text)
    return {"status": "ok"}
