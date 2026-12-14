import json
import re
from dataclasses import dataclass, field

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
    prn_or_roll: str = ""
    email: str = ""
    full_name: str = ""
    identifiers: list[str] = field(default_factory=list)
    students: list[list[str]] = field(default_factory=list)


UNBLOCK_KEYWORDS = (
    "unblock",
    "un-block",
    "un block",
    "reopen",
    "remove block",
    "blocked",
    "restricted",
    "unfair practices",
    "tab switch",
    "resume test",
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
    "restricted",
    "restriction",
    "access",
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
    "prn",
    "roll",
    "rollno",
    "rollnumber",
    "number",
    "email",
    "mail",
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
    "get",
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

EMAIL_PATTERN = re.compile(r"\b([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b")

PRN_ROLL_PATTERNS = [
    re.compile(
        r"(?:prn|roll\s*(?:no|number)?)\s*[:=\-]?\s*([A-Za-z0-9_-]{3,32})",
        re.IGNORECASE,
    ),
]

NAME_PATTERN = re.compile(
    r"(?:full\s*name|student\s*name|name)\s*[:=\-]\s*([A-Za-z][A-Za-z .]{2,50})",
    re.IGNORECASE,
)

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


def _build_identifiers(
    username: str = "",
    prn_or_roll: str = "",
    email: str = "",
    full_name: str = "",
) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in (username, prn_or_roll, email, full_name):
        clean = (raw or "").strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            ordered.append(clean)
    return ordered


def _flatten_student_identifiers(students: list[list[str]]) -> list[str]:
    seen: set[str] = set()
    flat: list[str] = []
    for group in students:
        for item in group:
            clean = (item or "").strip()
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                flat.append(clean)
    return flat


def _extract_line_or_clause_fields(text: str, assessment_code: str) -> dict[str, list[str]]:
    """Extract all emails, PRNs/rolls, names, and usernames from a text snippet."""
    emails: list[str] = []
    seen_e: set[str] = set()
    for e in EMAIL_PATTERN.findall(text):
        clean = e.strip()
        if clean and clean.lower() not in seen_e:
            seen_e.add(clean.lower())
            emails.append(clean)

    prns: list[str] = []
    seen_p: set[str] = set()
    for pat in PRN_ROLL_PATTERNS:
        for m in pat.finditer(text):
            cand = m.group(1).strip()
            if cand and cand.lower() not in STOPWORDS and cand.lower() not in seen_p:
                seen_p.add(cand.lower())
                prns.append(cand)
    for m in re.finditer(r"\b(\d{5,16})\b", text):
        cand = m.group(1).strip()
        if cand.lower() not in seen_p and cand.upper() != assessment_code.upper():
            seen_p.add(cand.lower())
            prns.append(cand)

    names: list[str] = []
    seen_n: set[str] = set()
    for m in NAME_PATTERN.finditer(text):
        cand = m.group(1).strip(" .,:;-")
        if cand and cand.lower() not in seen_n:
            seen_n.add(cand.lower())
            names.append(cand)

    usernames: list[str] = []
    seen_u: set[str] = set()
    for pat in EXPLICIT_USERNAME_PATTERNS:
        for m in pat.finditer(text):
            cand = m.group(1).strip()
            if (
                cand
                and cand.lower() not in STOPWORDS
                and cand.upper() != assessment_code.upper()
                and cand.lower() not in seen_p
                and cand.lower() not in seen_u
            ):
                seen_u.add(cand.lower())
                usernames.append(cand)

    text_no_email = EMAIL_PATTERN.sub(" ", text)
    for tok in re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]{2,31})\b", text_no_email):
        if (
            tok.lower() not in STOPWORDS
            and tok.upper() != assessment_code.upper()
            and tok.lower() not in seen_p
            and tok.lower() not in seen_u
            and (any(ch.isdigit() for ch in tok) or "_" in tok)
        ):
            seen_u.add(tok.lower())
            usernames.append(tok)

    return {
        "usernames": usernames,
        "prns": prns,
        "emails": emails,
        "names": names,
    }


def _extract_list_items_fallback(text: str, assessment_code: str) -> list[str]:
    """Extract plain names/usernames when formatted as a comma-separated or bulleted list."""
    # Look at lines after removing leading numbering/bullets
    items: list[str] = []
    seen: set[str] = set()

    # Comma-separated chunks or newline chunks
    raw_chunks = re.split(r"[\r\n,;]+", text)
    for chunk in raw_chunks:
        cleaned_chunk = re.sub(r"^\s*(?:\d+[\.\)]\s*|[-*•]\s*)", "", chunk).strip()
        # Strip leading labels like "unblock" / "please unblock"
        cleaned_chunk = re.sub(
            r"^(?:please|pls|plz|kindly|unblock|reopen|student|students|users?|names?|ids?)\b[\s:=-]*",
            "",
            cleaned_chunk,
            flags=re.IGNORECASE,
        ).strip()
        cleaned_chunk = re.sub(
            r"^(?:please|pls|plz|kindly|unblock|reopen)\b[\s:=-]*",
            "",
            cleaned_chunk,
            flags=re.IGNORECASE,
        ).strip()
        if not cleaned_chunk or cleaned_chunk.upper() == assessment_code.upper():
            continue
        words = cleaned_chunk.split()
        if 1 <= len(words) <= 3 and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{1,31}", w) for w in words):
            if all(w.lower() not in STOPWORDS for w in words):
                if cleaned_chunk.lower() not in seen:
                    seen.add(cleaned_chunk.lower())
                    items.append(cleaned_chunk)
    return items if len(items) >= 2 else []


def _extract_students_heuristic(
    text: str, assessment_code: str
) -> tuple[list[list[str]], str, str, str, str]:
    """Return (students_list, primary_username, primary_prn, primary_email, primary_name)."""
    fields = _extract_line_or_clause_fields(text, assessment_code)
    max_per_field = max(
        len(fields["usernames"]),
        len(fields["prns"]),
        len(fields["emails"]),
        len(fields["names"]),
    )

    primary_u = fields["usernames"][0] if fields["usernames"] else ""
    primary_p = fields["prns"][0] if fields["prns"] else ""
    primary_e = fields["emails"][0] if fields["emails"] else ""
    primary_n = fields["names"][0] if fields["names"] else ""

    if max_per_field == 0:
        list_items = _extract_list_items_fallback(text, assessment_code)
        if list_items:
            students = [[item] for item in list_items]
            return students, list_items[0], "", "", ""
        return [], "", "", "", ""

    if max_per_field == 1:
        has_mixed_labels = bool(NAME_PATTERN.search(text) or any(p.search(text) for p in PRN_ROLL_PATTERNS))
        if not has_mixed_labels and ("," in text or "\n" in text):
            list_items = _extract_list_items_fallback(text, assessment_code)
            if len(list_items) >= 2:
                students = [[item] for item in list_items]
                return students, primary_u or list_items[0], "", "", ""
        # Single student (possibly with multiple identifying fields like username + PRN + email + name)
        single = _build_identifiers(primary_u, primary_p, primary_e, primary_n)
        return ([single] if single else []), primary_u, primary_p, primary_e, primary_n

    # Multiple students detected! Try grouping per line if the message has multiple lines with identifiers
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    line_students: list[list[str]] = []
    if len(lines) >= 2:
        for ln in lines:
            lf = _extract_line_or_clause_fields(ln, assessment_code)
            ln_max = max(len(lf["usernames"]), len(lf["prns"]), len(lf["emails"]), len(lf["names"]))
            if ln_max == 1:
                grp = _build_identifiers(
                    lf["usernames"][0] if lf["usernames"] else "",
                    lf["prns"][0] if lf["prns"] else "",
                    lf["emails"][0] if lf["emails"] else "",
                    lf["names"][0] if lf["names"] else "",
                )
                if grp:
                    line_students.append(grp)
            elif ln_max > 1:
                for tok in _flatten_student_identifiers(
                    [[x] for x in lf["usernames"] + lf["prns"] + lf["emails"] + lf["names"]]
                ):
                    line_students.append([tok])
        if len(line_students) >= 2:
            return line_students, primary_u, primary_p, primary_e, primary_n

    # Single-line multi-student list (e.g. "please unblock rahul1, amit_2, sneha3")
    ordered_tokens = _flatten_student_identifiers(
        [[x] for x in fields["usernames"] + fields["prns"] + fields["emails"] + fields["names"]]
    )
    return [[tok] for tok in ordered_tokens], primary_u, primary_p, primary_e, primary_n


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


def _extract_username(text: str, assessment_code: str, email: str = "", prn_or_roll: str = "") -> tuple[str, str]:
    for pattern in EXPLICIT_USERNAME_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = match.group(1).strip()
            if (
                candidate.lower() not in STOPWORDS
                and candidate.upper() != assessment_code.upper()
                and candidate.lower() != prn_or_roll.lower()
            ):
                return candidate, "high"

    text_no_email = EMAIL_PATTERN.sub(" ", text)
    tokens = re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]{2,31})\b", text_no_email)
    candidates = [
        tok
        for tok in tokens
        if tok.lower() not in STOPWORDS
        and tok.upper() != assessment_code.upper()
        and tok.lower() != prn_or_roll.lower()
        and (any(ch.isdigit() for ch in tok) or "_" in tok)
    ]
    if len(candidates) == 1:
        return candidates[0], "medium"

    return "", "low"


async def _gemini_parse(
    text: str,
    known_assessment_codes: list[str],
    image_base64: str = "",
    image_mimetype: str = "",
) -> ParsedMessage | None:
    settings = get_settings()
    if not settings.gemini_api_key:
        return None

    prompt = (
        "You are an AI assistant for CodeChef college assessment support.\n"
        "Analyze the WhatsApp message text and/or attached photo/screenshot (which may show a CodeChef "
        "'Access Restricted' / 'blocked from the assessment' screen or a list of students) and return STRICT JSON with keys:\n"
        "- intent: 'unblock' | 'check_status' | 'ignore'\n"
        "- username: primary student CodeChef username string or ''\n"
        "- prn_or_roll: primary student PRN or Roll Number string or ''\n"
        "- email: primary student email string or ''\n"
        "- full_name: primary student full name string or ''\n"
        "- students: array of objects, one per distinct student mentioned, each with keys "
        "{username, prn_or_roll, email, full_name}\n"
        "- assessment_code: CodeChef contest/assessment code string or '' (if mentioned)\n"
        "- confidence: 'high' | 'medium' | 'low'\n"
        "- reason: short explanation string\n\n"
        "Rules:\n"
        "1. If the message or image asks to unblock, reopen, resume, or shows 'Access Restricted' / 'blocked from the assessment', intent='unblock'.\n"
        "2. If asking only whether student(s) are blocked, intent='check_status'.\n"
        "3. Never confuse 'SET' code (like DMIGIK) with username or assessment_code.\n"
        "4. If ONE student is mentioned (even with multiple fields like Name + Username + PRN), put 1 object in `students`.\n"
        "5. If MULTIPLE students are listed (multiple usernames, PRNs, roll numbers, emails, or names), put ONE object per student in `students`.\n"
        f"Known today's contest codes: {known_assessment_codes}\n"
        f"WhatsApp Message Text:\n{text or '(no text caption, inspect the attached image)'}"
    )

    parts: list[dict] = [{"text": prompt}]
    if image_base64 and image_mimetype:
        parts.append(
            {
                "inlineData": {
                    "mimeType": image_mimetype,
                    "data": image_base64,
                }
            }
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json={
                    "contents": [{"parts": parts}],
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
            prn_or_roll = (data.get("prn_or_roll") or "").strip()
            email = (data.get("email") or "").strip()
            full_name = (data.get("full_name") or "").strip()
            assessment_code = (data.get("assessment_code") or "").strip().upper()
            confidence = data.get("confidence", "low")
            reason = data.get("reason", "Parsed via Gemini")

            students: list[list[str]] = []
            raw_students = data.get("students")
            if isinstance(raw_students, list):
                for item in raw_students:
                    if not isinstance(item, dict):
                        continue
                    s_ids = _build_identifiers(
                        (item.get("username") or "").strip(),
                        (item.get("prn_or_roll") or "").strip(),
                        (item.get("email") or "").strip(),
                        (item.get("full_name") or "").strip(),
                    )
                    if s_ids:
                        students.append(s_ids)

            if not students:
                primary_ids = _build_identifiers(username, prn_or_roll, email, full_name)
                if primary_ids:
                    students = [primary_ids]

            identifiers = _flatten_student_identifiers(students)
            if not username and students:
                username = students[0][0]
            needs_clarification = intent in ("unblock", "check_status") and len(identifiers) == 0
            return ParsedMessage(
                intent=intent,
                username=username,
                assessment_code=assessment_code,
                confidence=confidence,
                reason=f"[Gemini] {reason}",
                needs_clarification=needs_clarification,
                prn_or_roll=prn_or_roll,
                email=email,
                full_name=full_name,
                identifiers=identifiers,
                students=students,
            )
    except Exception:
        return None


async def _llm_parse(
    text: str,
    known_assessment_codes: list[str],
    image_base64: str = "",
    image_mimetype: str = "",
) -> ParsedMessage | None:
    gemini_result = await _gemini_parse(
        text, known_assessment_codes, image_base64=image_base64, image_mimetype=image_mimetype
    )
    if gemini_result is not None:
        return gemini_result

    settings = get_settings()
    if not settings.openai_api_key or image_base64:
        return None

    prompt = (
        "Extract CodeChef unblock request details from this WhatsApp message. "
        "Return strict JSON with keys: intent ('unblock' | 'check_status' | 'ignore'), "
        "username, prn_or_roll, email, full_name, assessment_code, "
        "confidence ('high' | 'medium' | 'low'), reason.\n"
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
            prn_or_roll = (data.get("prn_or_roll") or "").strip()
            email = (data.get("email") or "").strip()
            full_name = (data.get("full_name") or "").strip()
            assessment_code = (data.get("assessment_code") or "").strip().upper()
            confidence = data.get("confidence", "low")
            reason = data.get("reason", "Parsed via LLM")
            identifiers = _build_identifiers(username, prn_or_roll, email, full_name)
            students = [identifiers] if identifiers else []
            return ParsedMessage(
                intent=intent,
                username=username,
                assessment_code=assessment_code,
                confidence=confidence,
                reason=reason,
                needs_clarification=intent in ("unblock", "check_status") and len(identifiers) == 0,
                prn_or_roll=prn_or_roll,
                email=email,
                full_name=full_name,
                identifiers=identifiers,
                students=students,
            )
    except Exception:
        return None


async def parse_whatsapp_message(
    text: str,
    known_assessment_codes: list[str] | None = None,
    image_base64: str = "",
    image_mimetype: str = "",
) -> ParsedMessage:
    """Parse text and/or attached image from WhatsApp for unblock intent & student identifiers."""
    cleaned = (text or "").strip()
    lowered = cleaned.lower()
    codes = known_assessment_codes or []

    # When an image is attached, let Gemini Vision inspect it directly first
    if image_base64 and image_mimetype:
        vision_res = await _llm_parse(
            cleaned, codes, image_base64=image_base64, image_mimetype=image_mimetype
        )
        if vision_res is not None:
            return vision_res

    is_check = any(kw in lowered for kw in CHECK_KEYWORDS)
    is_unblock = any(kw in lowered for kw in UNBLOCK_KEYWORDS)

    if not is_check and not is_unblock:
        llm_result = await _llm_parse(cleaned, codes)
        if llm_result and llm_result.intent != "ignore":
            return llm_result
        return ParsedMessage(
            intent="ignore",
            username="",
            assessment_code="",
            confidence="high",
            reason="No unblock or status-check intent detected",
            needs_clarification=False,
        )

    intent = "check_status" if is_check and "unblock" not in lowered else "unblock"
    assessment_code = _extract_known_assessment(cleaned, codes)

    students, username, prn_or_roll, email, full_name = _extract_students_heuristic(
        cleaned, assessment_code
    )
    identifiers = _flatten_student_identifiers(students)

    if not identifiers:
        llm_result = await _llm_parse(cleaned, codes)
        if llm_result and llm_result.identifiers:
            return llm_result
        return ParsedMessage(
            intent=intent,
            username="",
            assessment_code=assessment_code,
            confidence="low",
            reason="Detected unblock intent, but no username/PRN/roll/name/email was found",
            needs_clarification=True,
        )

    confidence = "high" if any(p.search(cleaned) for p in EXPLICIT_USERNAME_PATTERNS) else "medium"
    return ParsedMessage(
        intent=intent,
        username=username or identifiers[0],
        assessment_code=assessment_code,
        confidence=confidence,
        reason=f"Extracted {len(students)} student(s): {students}"
        + (f" for contest '{assessment_code}'" if assessment_code else ""),
        needs_clarification=False,
        prn_or_roll=prn_or_roll,
        email=email,
        full_name=full_name,
        identifiers=identifiers,
        students=students,
    )
