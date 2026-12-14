"""Learns how the owner texts from messages the owner actually wrote."""
import logging
import re
from dataclasses import dataclass
from statistics import median

from app import waha
from app.config import STYLE_EXAMPLES_PATH
from app.database import (
    add_style_sample,
    fetch_all_contacts,
    fetch_bot_replies,
    fetch_contact_samples,
    fetch_recent_owner_replies,
)
from app.safety import EMOTIONAL, MONEY

logger = logging.getLogger(__name__)

MAX_SAMPLE_CHARS = 160
EXAMPLES_IN_PROMPT = 8
NO_STYLE = "(no examples yet: casual, mostly lowercase)"
PRIVATE = re.compile(r"https?://|www\.|\S+@\S+|\d{4,}|\b(?:otp|password|passcode|pin)\b", re.I)


def is_learnable(text: str) -> bool:
    """Skip long texts and anything that looks private, so it never reaches a prompt."""
    text = text.strip()
    return bool(
        text
        and len(text) <= MAX_SAMPLE_CHARS
        and not PRIVATE.search(text)
        and not MONEY.search(text)
        and not EMOTIONAL.search(text)
    )


def pair_replies(messages: list[dict], bot_replies: set[str]) -> list[tuple[str, str]]:
    """(what they said, what the owner answered) pairs from a chat, oldest first."""
    pairs = []
    incoming: list[str] = []
    for msg in messages:
        text = (msg.get("body") or "").strip()
        if not msg.get("fromMe"):
            if text:
                incoming.append(text)
            continue
        by_bot = msg.get("source") == "api" or text in bot_replies
        if incoming and text and not by_bot:
            said = " ".join(incoming[-3:])
            if is_learnable(said) and is_learnable(text):
                pairs.append((said, text))
        incoming = []
    return pairs


async def learn_from_history() -> tuple[int, int]:
    """Read recent chats with allowed contacts. Returns (new samples, chats that failed)."""
    added = failed = 0
    for contact in await fetch_all_contacts():
        if not contact["whitelisted"]:
            continue
        try:
            messages = await waha.fetch_chat(contact["wa_number"])
        except Exception as e:
            logger.error("Could not read chat with contact %d: %s", contact["id"], e)
            failed += 1
            continue
        bot_replies = await fetch_bot_replies(contact["id"])
        for said, reply in pair_replies(messages, bot_replies):
            added += await add_style_sample(contact["id"], said, reply)
    return added, failed


def describe_style(replies: list[str]) -> str:
    """A content-free summary of the owner's texting, safe to use in any chat."""
    if len(replies) < 5:
        return ""
    words = int(median(len(r.split()) for r in replies))
    letters = [r for r in replies if r[:1].isalpha()]
    lowercase = sum(r[0].islower() for r in letters) / len(letters) if letters else 0
    full_stops = sum(r.endswith(".") for r in replies) / len(replies)
    notes = [f"I usually write about {max(words, 1)} words"]
    notes.append("start in lowercase" if lowercase > 0.5 else "start with a capital letter")
    notes.append("end with a full stop" if full_stops > 0.5 else "skip the full stop")
    return ", ".join(notes) + "."


def same_text(a: str, b: str) -> bool:
    return re.findall(r"\w+", a.lower()) == re.findall(r"\w+", b.lower())


@dataclass
class Style:
    prompt: str
    quoted: list[str]

    def is_copied(self, draft: str) -> bool:
        """Short answers like "yeah man" are fine to repeat, whole sentences are not."""
        return len(draft.split()) >= 3 and any(same_text(draft, q) for q in self.quoted)


def load_manual_examples() -> str:
    try:
        content = STYLE_EXAMPLES_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    content = re.sub(r"<!--.*?-->", "", content, flags=re.S)
    return "\n".join(line.strip() for line in content.splitlines() if line.strip())


async def build_style(contact_id: int) -> Style:
    """Style section of the prompt.

    Quoted examples come only from the chat being answered, so nothing said to
    one friend can surface in a reply to another. They do not depend on the
    message: an unchanged prompt lets Ollama reuse its cache and answer faster.
    """
    samples = await fetch_contact_samples(contact_id, EXAMPLES_IN_PROMPT)
    prompt = "\n".join(filter(None, [
        describe_style(await fetch_recent_owner_replies()),
        load_manual_examples(),
        *(f"Friend: {s['incoming']} / Me: {s['reply']}" for s in samples),
    ]))
    return Style(prompt=prompt or NO_STYLE, quoted=[s["reply"] for s in samples])
