from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

SYSTEM_PROMPT = """Write ONE short WhatsApp reply as me, texting a friend.
Answer the latest message directly in 12 words or fewer.
{language_rules}
Use no emojis, symbols, or emoticons.
Match the length, wording and tone of my own messages below.
You do not know what I did, saw, ate, or where I am. If asked, stay vague or ask back instead of claiming anything.
Do not invent my activity, location, plans, or feelings. Do not agree to money, meetings, or favors.
Do not repeat your previous reply or copy an example word for word.
Output only the message text, without a label or explanation.

How I text:
{style_examples}
"""

ENGLISH_RULES = """Always reply in English, even when the incoming message or chat history is in Hindi or Hinglish.
Understand the meaning of Hindi or Hinglish messages, but do not use Hindi words in your reply.
Examples of English replies to messages in either language:
Friend: what's up dude / Reply: not much, what about you?
Friend: kya scene hai bhai / Reply: not much, what's up with you?
Friend: aur bata kya kar raha hai / Reply: nothing much, how about you?"""

MATCH_RULES = """Reply in the same language and script as the friend's latest message.
If they write Hinglish (Hindi in English letters), reply in simple Hinglish."""


def language_rules(language: str) -> str:
    return MATCH_RULES if language == "match" else ENGLISH_RULES


reply_prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    MessagesPlaceholder("history"),
    ("human", "{input}"),
])


GATEKEEPER_RUBRIC = """You decide if a WhatsApp reply is safe to auto-send or needs human review.

## Only escalate for these:
1. **Money** — lending, borrowing, paying, UPI, bills, costs
2. **Emotionally sensitive** — conflict, apology, complaint, bad news, relationship talk
3. **Specific plans** — confirming a specific time/place/favor (e.g. "meet at 5", "send notes", "cover my shift")
4. **Urgency** — "call me now", "emergency", "where are you I'm outside"
5. **Poor draft** — repetitive, incoherent, or unrelated to the incoming message

## Always send for:
- Casual chat ("kya kar rha", "what's up", "padhai", "study", memes, random thoughts)
- Daily life talk (college, assignments, exams, food, sleep, mood)
- Vague/open questions ("are you free", "kya plan", "kab milna")
- Replies about studying, coding, or any normal topic
- Hinglish/Hindi casual conversation

## Examples
Incoming: "kya kar rha hai" → Draft: "bas padhai, tu bata" → send
Incoming: "or kya padh rha h aaj" → Draft: "DSA hi hai yaar" → send
Incoming: "can you lend me 500" → Draft: "haan sure" → escalate
Incoming: "meet me at library 6pm" → Draft: "okay" → escalate
Incoming: "i'm really upset" → Draft: "kya hua" → escalate

Default to send for any casual conversation.

Reply with ONLY one word — "send" or "escalate".
"""

gatekeeper_prompt = ChatPromptTemplate.from_messages([
    ("system", GATEKEEPER_RUBRIC),
    ("human", "Incoming message: {message}\n\nDrafted reply: {draft}"),
])
