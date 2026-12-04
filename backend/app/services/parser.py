import json
import re
from dataclasses import dataclass

import httpx

from app.config import get_settings


@dataclass
class ParsedMessage:
    intent: str  # "unblock" | "check_status" | "ignore"
    username: str
    assessment_code: str
    confidence: str  # "high" | "medium" | "low"
    reason: str
    needs_clarification: bool


UNBLOCK_KEYWORDS = (
    "unblock",
    "un-block",
    "un block",
    "reopen",
    "allow access",
    "remove block",
    "blocked",
    "tab switch",
    "resume test",
    "resume exam",
)

CHECK_KEYWORDS = (
    "check status",
    "student status",
    "is blocked",
    "check access",
    "verify status",
)

STOPWORDS = {
    "unblock",
    "block",
    "blocked",
    "student",
    "please",
    "pls",
    "plz",
    "sir",
    "madam",
    "maam",
    "kindly",
    "check",
    "status",
    "codechef",
    "username",
    "user",
    "name",
    "id",
    "handle",
    "assessment",
    "contest",
    "exam",
    "test",
    "for",
    "from",
    "the",
    "this",
    "is",
    "are",
    "was",
    "has",
    "got",
    "due",
    "to",
    "tab",
    "switch",
    "switched",
    "window",
    "help",
    "urgent",
    "immediately",
    "asap",
    "now",
    "college",
    "group",
    "thank",
    "thanks",
    "you",
    "ok",
    "okay",
}

EXPLICIT_USERNAME_PATTERNS = [
    re.compile(
        r"(?:codechef\s*(?:username|user\s*name|id|handle)|username|user\s*id|handle|cc\s*id|id)\s*[:=\-]\s*@?([a-zA-Z0-9_]{3,32})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:unblock|check\s+status\s+(?:of|for)|reopen)\s+(?:student\s+|user\s+)?@?([a-zA-Z0-9_]{3,32})",
        re.IGNORECASE,
    ),
]

ASSESSMENT_CODE_PATTERNS = [
    re.compile(
        r"(?:assessment(?:\s*code)?|contest(?:\s*code)?|code)\s*[:=\-]\s*([A-Z0-9_]{4,32})",
        re.IGNORECASE,
    ),
    re.compile(r"codechef\.com/manage/([A-Za-z0-9_-]{4,32})", re.IGNORECASE),
]


def _extract_known_assessment(text: str, known_assessment_codes: list[str]) -> str:
    upper_text = text.upper()
    for code in sorted(known_assessment_codes, key=len, reverse=True):
        if re.search(rf"\b{re.escape(code.upper())}\b", upper_text):
            return code
    for pattern in ASSESSMENT_CODE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).strip().upper()
    return ""


def _extract_username(text: str, assessment_code: str) -> tuple[str, str]:
    for pattern in EXPLICIT_USERNAME_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = match.group(1).strip()
            if candidate.lower() not in STOPWORDS and candidate.upper() != assessment_code.upper():
                return candidate, "high"

    # Fallback: look for an identifier-like token containing digits or underscores
    tokens = re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]{2,31})\b", text)
    candidates = [
        tok
        for tok in tokens
        if tok.lower() not in STOPWORDS
        and tok.upper() != assessment_code.upper()
        and (any(ch.isdigit() for ch in tok) or "_" in tok)
    ]
    if len(candidates) == 1:
        return candidates[0], "medium"

    return "", "low"


async def _gemini_parse(text: str, known_assessment_codes: list[str]) -> ParsedMessage | None:
    settings = get_settings()
    if not settings.gemini_api_key:
        return None

    prompt = (
        "You are an AI assistant for CodeChef assessment support.\n"
        "Analyze the teacher/coordinator WhatsApp message and return STRICT JSON with keys:\n"
        "- intent: 'unblock' | 'check_status' | 'ignore'\n"
        "- username: CodeChef username string or ''\n"
        "- assessment_code: CodeChef contest/assessment code string or ''\n"
        "- confidence: 'high' | 'medium' | 'low'\n"
        "- reason: short explanation string\n\n"
        "Rules:\n"
        "1. If the message is asking to unblock, reopen, resume, or fix a blocked/tab-switched student, intent='unblock'.\n"
        "2. If asking only whether a student is blocked, intent='check_status'.\n"
        "3. Never invent a username if none is present; leave username=''.\n"
        f"Known assessment codes: {known_assessment_codes}\n"
        f"WhatsApp Message:\n{text}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0,
                        "responseMimeType": "application/json",
                    },
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            raw_text = payload["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(raw_text)
            intent = data.get("intent", "ignore")
            username = (data.get("username") or "").strip()
            assessment_code = (data.get("assessment_code") or "").strip().upper()
            confidence = data.get("confidence", "low")
            reason = data.get("reason", "Parsed via Gemini")
            needs_clarification = intent in ("unblock", "check_status") and not username
            return ParsedMessage(
                intent=intent,
                username=username,
                assessment_code=assessment_code,
                confidence=confidence,
                reason=f"[Gemini] {reason}",
                needs_clarification=needs_clarification,
            )
    except Exception:
        return None


async def _llm_parse(text: str, known_assessment_codes: list[str]) -> ParsedMessage | None:
    gemini_result = await _gemini_parse(text, known_assessment_codes)
    if gemini_result is not None:
        return gemini_result

    settings = get_settings()
    if not settings.openai_api_key:
        return None

    prompt = (
        "Extract CodeChef unblock request details from this WhatsApp message. "
        "Return strict JSON with keys: intent ('unblock' | 'check_status' | 'ignore'), "
        "username (string or ''), assessment_code (string or ''), "
        "confidence ('high' | 'medium' | 'low'), reason (short string).\n"
        f"Known assessment codes: {known_assessment_codes}\n"
        f"Message: {text}"
    )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": settings.openai_model,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
            intent = data.get("intent", "ignore")
            username = (data.get("username") or "").strip()
            assessment_code = (data.get("assessment_code") or "").strip().upper()
            confidence = data.get("confidence", "low")
            reason = data.get("reason", "Parsed via LLM")
            needs_clarification = intent in ("unblock", "check_status") and not username
            return ParsedMessage(
                intent=intent,
                username=username,
                assessment_code=assessment_code,
                confidence=confidence,
                reason=reason,
                needs_clarification=needs_clarification,
            )
    except Exception:
        return None


async def parse_whatsapp_message(
    text: str,
    known_assessment_codes: list[str] | None = None,
) -> ParsedMessage:
    """Parse an incoming WhatsApp message for unblock/status intent and CodeChef username."""
    cleaned = (text or "").strip()
    lowered = cleaned.lower()
    codes = known_assessment_codes or []

    is_check = any(kw in lowered for kw in CHECK_KEYWORDS)
    is_unblock = any(kw in lowered for kw in UNBLOCK_KEYWORDS)

    if not is_check and not is_unblock:
        # Allow optional LLM parse if configured, otherwise ignore normal chat chatter
        llm_result = await _llm_parse(cleaned, codes)
        if llm_result and llm_result.intent != "ignore":
            return llm_result
        return ParsedMessage(
            intent="ignore",
            username="",
            assessment_code="",
            confidence="high",
            reason="No unblock or status-check keywords detected",
            needs_clarification=False,
        )

    intent = "check_status" if is_check and "unblock" not in lowered else "unblock"
    assessment_code = _extract_known_assessment(cleaned, codes)
    username, confidence = _extract_username(cleaned, assessment_code)

    if not username:
        llm_result = await _llm_parse(cleaned, codes)
        if llm_result and llm_result.username:
            return llm_result
        return ParsedMessage(
            intent=intent,
            username="",
            assessment_code=assessment_code,
            confidence="low",
            reason="Detected unblock/status intent, but CodeChef username could not be identified unambiguously",
            needs_clarification=True,
        )

    return ParsedMessage(
        intent=intent,
        username=username,
        assessment_code=assessment_code,
        confidence=confidence,
        reason=f"Extracted username '{username}'"
        + (f" and assessment '{assessment_code}'" if assessment_code else ""),
        needs_clarification=False,
    )
