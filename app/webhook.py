import logging
import asyncio
from fastapi import APIRouter, Request

from app.database import (
    get_contact_by_number,
    save_message,
    fetch_last_n_messages,
    hourly_reply_count,
    log_escalation,
    is_paused,
    set_paused,
)
import app.chains as chains
from app.utils import (
    extract_sender_number,
    extract_message_text,
    is_group_message,
    extract_sender_name,
    notify_me,
)
from app.scheduler import random_delay, schedule_delayed_send
from app.safety import clean_reply, review_reason, repeated_phrase
from app.config import RATE_LIMIT_PER_HOUR, MAX_HISTORY, KILL_SWITCH_KEYWORD, KILL_SWITCH_RESUME_KEYWORD, MY_NUMBER, STYLE_EXAMPLES_PATH, WEBHOOK_SECRET
from langchain_core.messages import HumanMessage, AIMessage

logger = logging.getLogger(__name__)

router = APIRouter()


def load_style_examples() -> str:
    try:
        with open(STYLE_EXAMPLES_PATH, "r", encoding="utf-8") as f:
            content = f.read()
            lines = [l.strip() for l in content.split("\n") if l.strip()]
            lines = [l for l in lines if not l.startswith("<!--") and not l.endswith("-->")]
            return "\n".join(lines)
    except FileNotFoundError:
        logger.warning("style_examples.md not found at %s", STYLE_EXAMPLES_PATH)
        return ""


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


async def process_incoming(contact_id: int, wa_number: str, message_text: str, contact_name: str):

    if wa_number == MY_NUMBER:
        normalized = message_text.strip().upper()
        if normalized == KILL_SWITCH_KEYWORD:
            await set_paused(True)
            await notify_me("System", "Kill switch activated — bot paused.")
            logger.info("Kill switch activated by %s", wa_number)
            return
        if normalized == KILL_SWITCH_RESUME_KEYWORD:
            await set_paused(False)
            await notify_me("System", "Bot resumed.")
            logger.info("Kill switch deactivated by %s", wa_number)
            return

    if await is_paused():
        logger.info("Bot is paused — ignoring message from %s", wa_number)
        return

    reply_count = await hourly_reply_count(contact_id)
    if reply_count >= RATE_LIMIT_PER_HOUR:
        logger.warning("Rate limit hit for contact %s (%d/hr)", wa_number, reply_count)
        await notify_me(contact_name or wa_number, message_text, reason="rate_limit")
        return

    history_rows = await fetch_last_n_messages(contact_id, n=MAX_HISTORY)
    history = build_history(history_rows)
    style_examples = load_style_examples()

    try:
        draft_result = await chains.reply_chain.ainvoke({
            "style_examples": style_examples,
            "history": history,
            "input": message_text,
        })
        draft = draft_result.content if hasattr(draft_result, "content") else str(draft_result)
        draft = clean_reply(str(draft))
    except Exception as e:
        logger.error("Reply chain failed: %s", e)
        await notify_me(contact_name or wa_number, message_text, draft=None)
        return

    reason = review_reason(message_text, draft)
    if reason:
        await log_escalation(contact_id, message_text, draft)
        await notify_me(contact_name or wa_number, message_text, draft, reason=reason)
        logger.info("Escalated message from %s: %s", wa_number, reason)
        return

    try:
        verdict_result = await chains.gatekeeper_chain.ainvoke({
            "message": message_text,
            "draft": draft,
        })
        verdict = verdict_result.content.strip().lower() if hasattr(verdict_result, "content") else str(verdict_result).strip().lower()
        if verdict not in ("send", "escalate"):
            logger.warning("Unexpected gatekeeper verdict '%s' — defaulting to escalate", verdict)
            verdict = "escalate"
    except Exception as e:
        logger.error("Gatekeeper chain failed: %s", e)
        verdict = "escalate"

    if verdict == "escalate":
        await log_escalation(contact_id, message_text, draft)
        await notify_me(contact_name or wa_number, message_text, draft)
        logger.info("Escalated message from %s", wa_number)
        return

    delay = random_delay(message_text)
    asyncio.create_task(schedule_delayed_send(contact_id, wa_number, draft, delay))
    logger.info("Scheduled auto-reply to %s with %ds delay", wa_number, delay)


@router.post("/webhook")
async def legacy_webhook():
    # An older WAHA container on this machine still posts to this path.
    return {"status": "ignored"}


@router.post("/webhook/wicko2")
async def webhook(request: Request):
    if WEBHOOK_SECRET:
        auth = request.headers.get("Authorization", "")
        bearer = auth[len("Bearer "):] if auth.startswith("Bearer ") else ""
        token = request.headers.get("X-Webhook-Secret") or bearer
        if token != WEBHOOK_SECRET:
            return {"status": "unauthorized"}

    try:
        payload = await request.json()
    except Exception:
        logger.warning("Invalid webhook payload")
        return {"status": "ok"}

    if payload.get("payload", {}).get("fromMe"):
        logger.info("Ignored outgoing message")
        return {"status": "ok"}

    if is_group_message(payload):
        logger.info("Ignored group message")
        return {"status": "ok"}

    sender_number = await extract_sender_number(payload)
    message_text = extract_message_text(payload)
    sender_name = extract_sender_name(payload)

    if not sender_number or not message_text:
        logger.info("Missing sender or message")
        return {"status": "ok"}

    contact = await get_contact_by_number(sender_number)

    if not contact or not contact.get("whitelisted"):
        logger.info("Ignored non-whitelisted contact: %s", sender_number)
        return {"status": "ok"}

    await save_message(contact["id"], "user", message_text)

    asyncio.create_task(
        process_incoming(
            contact["id"],
            sender_number,
            message_text,
            contact.get("name", sender_number),
        )
    )

    return {"status": "ok"}
