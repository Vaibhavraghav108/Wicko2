from langchain_ollama import ChatOllama
from app.config import OLLAMA_BASE_URL, OLLAMA_MODEL
from app.prompts import reply_prompt, gatekeeper_prompt

reply_llm: ChatOllama | None = None
gatekeeper_llm: ChatOllama | None = None
reply_chain = None
gatekeeper_chain = None


def init_chains(model: str | None = None):
    global reply_llm, gatekeeper_llm, reply_chain, gatekeeper_chain
    model_name = model or OLLAMA_MODEL
    reply_llm = ChatOllama(
        base_url=OLLAMA_BASE_URL,
        model=model_name,
        temperature=0.2,
        num_predict=40,
        repeat_penalty=1.15,
        reasoning=False,
    )
    gatekeeper_llm = ChatOllama(
        base_url=OLLAMA_BASE_URL,
        model=model_name,
        temperature=0.1,
        num_predict=15,
        reasoning=False,
    )
    reply_chain = reply_prompt | reply_llm
    gatekeeper_chain = gatekeeper_prompt | gatekeeper_llm
