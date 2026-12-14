import asyncio
import logging

import httpx
from langchain_core.messages import AIMessage, HumanMessage
from langchain_ollama import ChatOllama

from app.config import OLLAMA_BASE_URL, OLLAMA_KEEP_ALIVE, OLLAMA_MODEL
from app.prompts import gatekeeper_prompt, language_rules, reply_prompt

logger = logging.getLogger(__name__)

reply_chain = None
gatekeeper_chain = None


def init_chains(model: str | None = None):
    global reply_chain, gatekeeper_chain
    common = {
        "base_url": OLLAMA_BASE_URL,
        "model": model or OLLAMA_MODEL,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "reasoning": False,
    }
    reply_chain = reply_prompt | ChatOllama(
        temperature=0.2, num_predict=40, repeat_penalty=1.15, **common
    )
    gatekeeper_chain = gatekeeper_prompt | ChatOllama(temperature=0.1, num_predict=15, **common)


async def draft_reply(message: str, history: list, style: str, language: str) -> str:
    result = await reply_chain.ainvoke({
        "language_rules": language_rules(language),
        "style_examples": style,
        "history": history,
        "input": message,
    })
    return str(result.content)


async def redraft(message: str, copied: str, history: list, style: str, language: str) -> str:
    """Second try after the model repeated an example.

    Continues the same conversation rather than changing the prompt, so Ollama
    only has to process the new lines.
    """
    correction = (
        "That is copied from my old messages. Write a different reply, in the same tone, "
        f"that answers this message: {message}"
    )
    history = [*history, HumanMessage(content=message), AIMessage(content=copied)]
    return await draft_reply(correction, history, style, language)


async def is_safe(message: str, draft: str) -> bool:
    """Only an explicit "send" counts as safe."""
    result = await gatekeeper_chain.ainvoke({"message": message, "draft": draft})
    return str(result.content).strip().lower().strip('".') == "send"


async def model_available(model: str | None = None) -> bool:
    name = model or OLLAMA_MODEL
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            resp.raise_for_status()
    except httpx.HTTPError:
        return False
    installed = {m["name"] for m in resp.json().get("models", [])}
    return name in installed or f"{name}:latest" in installed


async def warm_up():
    """Load the model now, so the first real message does not wait for it."""
    try:
        await draft_reply("hey", [], "", "english")
        await is_safe("hey", "hey, what's up")
        logger.info("AI model is loaded")
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning("Could not load the AI model: %s", e)
