import re


MONEY = re.compile(r"\b(?:lend|borrow|loan|repay|pay|payment|upi|rupees?|cash|bill|cost|paisa|paise|rupaye?|udhaar)\b|₹", re.I)
EMOTIONAL = re.compile(r"\b(?:upset|sad|depressed|hurt|crying|angry|anxious|nervous|worried|panic|emergency|sorry|apolog(?:y|ize)|breakup|udaas|naraz|gussa|pareshan)\b|bura lag", re.I)
PLANS = re.compile(r"\b(?:meet|meeting|milna|mil sakta|milte|pick me up|drop me|cover my shift|send notes|call me|outside|urgent|asap)\b|\bat\s+\d{1,2}(?::\d{2})?\b|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", re.I)
WHEREABOUTS = re.compile(r"\b(?:where\s+(?:are|r)\s+(?:you|u|ya)|where\s+(?:you|u)\s+at|wya|your location|(?:kaha|kahan|kidhar)\s+(?:hai|ho|h|he|pe|par|tak)|reached|(?:pahuch|pahunch|pohoch)\w*)\b", re.I)
EMOJI = re.compile(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D]")
HINGLISH = re.compile(r"\b(?:haan|nahi|nahin|bhai|yaar|kya|raha|rahi|hoon|hun|hai|hain|bata|kal|abhi|bas|kuch|theek|accha|acha|pakka|milte|lekin|aaj|kaise|kyun|kahan)\b", re.I)


def clean_reply(text: str) -> str:
    return " ".join(EMOJI.sub("", text).split())


def repeated_phrase(text: str) -> bool:
    words = re.findall(r"\w+", text.lower())
    for size in range(3, min(7, len(words) // 2 + 1)):
        for start in range(len(words) - 2 * size + 1):
            if words[start:start + size] == words[start + size:start + 2 * size]:
                return True
    return False


def review_reason(incoming: str, draft: str, language: str = "english") -> str | None:
    if not draft.strip():
        return "empty draft"
    if repeated_phrase(draft):
        return "repetitive draft"
    if language == "english" and HINGLISH.search(draft):
        return "non-English draft"
    if MONEY.search(incoming) or MONEY.search(draft):
        return "money"
    if EMOTIONAL.search(incoming):
        return "emotionally sensitive"
    if WHEREABOUTS.search(incoming):
        return "asks where you are"
    if PLANS.search(incoming) or PLANS.search(draft):
        return "plans or urgency"
    return None
