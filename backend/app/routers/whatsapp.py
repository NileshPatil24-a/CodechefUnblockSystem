from collections import deque
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.automation.codechef import codechef_service
from app.database import get_db
from app.models import User, UserAllowedGroup
from app.services.contest_codes import get_active_contest_codes
from app.services.gateway_client import WhatsAppGatewayClient
from app.services.parser import parse_whatsapp_message
from app.services.secrets import decrypt_secret

router = APIRouter(tags=["WhatsApp Webhook"])

# Lightweight in-memory message ID deduplication (no student data persisted to DB)
_MAX_SEEN_MESSAGES = 1000
_SEEN_QUEUE: deque[str] = deque()
_SEEN_SET: set[str] = set()


def _mark_seen_if_new(message_id: str) -> bool:
    """Return True if message_id has not been processed recently, else False."""
    if not message_id:
        return True
    if message_id in _SEEN_SET:
        return False
    _SEEN_QUEUE.append(message_id)
    _SEEN_SET.add(message_id)
    while len(_SEEN_QUEUE) > _MAX_SEEN_MESSAGES:
        oldest = _SEEN_QUEUE.popleft()
        _SEEN_SET.discard(oldest)
    return True


def _clear_seen_messages() -> None:
    """Helper for tests to reset in-memory deduplication."""
    _SEEN_QUEUE.clear()
    _SEEN_SET.clear()


class IncomingGroupMessagePayload(BaseModel):
    operator_key: str
    message: str = ""
    sender: str = ""
    sender_name: str = ""
    is_group: bool = True
    group_name: str = ""
    group_id: str = ""
    message_id: str = ""
    image_base64: str = ""
    image_mimetype: str = ""


class SessionStatusWebhook(BaseModel):
    operator_key: str
    status: str
    phone_number: str = ""


async def _send_quoted_reply(
    *,
    operator_key: str,
    group_jid: str,
    message_id: str,
    reply_text: str,
) -> tuple[bool, str]:
    if not reply_text or not group_jid:
        return False, "Missing reply text or group JID."
    try:
        await WhatsAppGatewayClient().send_message(
            operator_key=operator_key,
            chat_id=group_jid,
            text=reply_text,
            quoted_message_id=message_id,
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


@router.post("/api/whatsapp/session-event")
def whatsapp_session_event(_payload: SessionStatusWebhook):
    """Acknowledge session status notifications from the Node.js WhatsApp gateway."""
    return {"ok": True}


@router.get("/api/whatsapp/registered-keys")
def list_registered_operator_keys(db: Session = Depends(get_db)):
    """Return registered user mobile numbers so the gateway only resumes active accounts."""
    keys = [row[0] for row in db.query(User.mobile_number).all()]
    return {"operator_keys": keys}


def _format_multi_reply(items: list[dict], checked_contests: list[str]) -> str:
    unblocked_parts = [
        f"{it['matched_username']} ({it['contest_code']})"
        for it in items
        if it.get("status") == "unblocked"
    ]
    already_parts = [
        f"{it['matched_username']} ({it['contest_code']})"
        for it in items
        if it.get("status") == "already_unblocked"
    ]
    missing_parts = [
        it["query"] for it in items if it.get("status") in ("not_found", "failed")
    ]
    sections: list[str] = []
    if unblocked_parts:
        sections.append(f"Unblocked: {', '.join(unblocked_parts)}.")
    if already_parts:
        sections.append(f"Already unblocked: {', '.join(already_parts)}.")
    if missing_parts:
        checked_str = ", ".join(checked_contests)
        sections.append(
            f"Not found in ongoing assessment(s) ({checked_str}): {', '.join(missing_parts)}."
        )
    if unblocked_parts or already_parts:
        sections.append("Please ask them to refresh.")
    return " ".join(sections)


@router.post("/api/whatsapp/incoming")
async def whatsapp_incoming(
    payload: IncomingGroupMessagePayload,
    db: Session = Depends(get_db),
):
    """Process messages from selected WhatsApp groups, unblock in ongoing contests, and reply."""
    if not payload.is_group or not payload.group_id:
        return {"handled": False, "reason": "not_a_group_message"}

    user = db.query(User).filter(User.mobile_number == payload.operator_key).first()
    if not user:
        return {"handled": False, "reason": "unknown_operator"}

    allowed = (
        db.query(UserAllowedGroup)
        .filter(
            UserAllowedGroup.user_id == user.id,
            UserAllowedGroup.group_jid == payload.group_id,
        )
        .first()
    )
    if not allowed:
        return {"handled": False, "reason": "group_not_selected"}

    if payload.message_id and payload.message_id in _SEEN_SET:
        return {"handled": False, "reason": "duplicate_message_id"}

    contest_rows = get_active_contest_codes(db, user.id)
    daily_codes = [r.contest_code for r in contest_rows]

    parsed = await parse_whatsapp_message(
        payload.message,
        known_assessment_codes=daily_codes,
        image_base64=payload.image_base64,
        image_mimetype=payload.image_mimetype,
    )

    if parsed.intent == "ignore":
        return {"handled": False, "reason": "ignored_chatter"}

    _mark_seen_if_new(payload.message_id)

    target_codes = list(daily_codes)
    if parsed.assessment_code and parsed.assessment_code not in target_codes:
        target_codes.insert(0, parsed.assessment_code)
    elif parsed.assessment_code and parsed.assessment_code in target_codes:
        target_codes.remove(parsed.assessment_code)
        target_codes.insert(0, parsed.assessment_code)

    if not parsed.identifiers:
        reply_text = (
            "Please share the student's CodeChef username, PRN/roll number, name, or email "
            "(or a clear screenshot) so I can unblock them."
        )
        sent_ok, _ = await _send_quoted_reply(
            operator_key=user.mobile_number,
            group_jid=payload.group_id,
            message_id=payload.message_id,
            reply_text=reply_text,
        )
        return {
            "handled": True,
            "status": "needs_clarification",
            "reply": reply_text,
            "reply_sent": sent_ok,
        }

    if not target_codes:
        return {"handled": True, "status": "needs_clarification", "reply": None, "reply_sent": False}

    if not user.codechef_username or not user.codechef_password_enc:
        return {"handled": True, "status": "failed", "reply": None, "reply_sent": False}

    profile_key = f"user_{user.mobile_number}"
    password = decrypt_secret(user.codechef_password_enc)
    perform_unblock = parsed.intent != "check_status"

    student_queries = parsed.students or ([parsed.identifiers] if parsed.identifiers else [])
    result = await codechef_service.unblock_across_contests(
        contest_codes=target_codes,
        identifiers=parsed.identifiers,
        student_queries=student_queries,
        operator_key=profile_key,
        profile_dir=user.codechef_chrome_profile,
        email=user.codechef_username,
        password=password,
        perform_unblock=perform_unblock,
    )

    status = result.get("status", "failed")
    matched_user = result.get("matched_username") or parsed.identifiers[0]
    student_results = result.get("student_results") or []

    reply_text = ""
    final_status = "failed"
    if status == "unblocked":
        contests_str = ", ".join(result.get("unblocked_contests", []))
        final_status = "unblocked"
        reply_text = (
            _format_multi_reply(student_results, result.get("checked_contests", []))
            if len(student_results) > 1
            else (
                f"I have unblocked {matched_user} (Contest: {contests_str}). "
                "Please ask for refresh."
            )
        )
    elif status == "already_unblocked":
        contests_str = ", ".join(result.get("already_unblocked_contests", []))
        final_status = "already_unblocked"
        reply_text = (
            _format_multi_reply(student_results, result.get("checked_contests", []))
            if len(student_results) > 1
            else (
                f"Checked {matched_user} (Contest: {contests_str}) — user is already unblocked. "
                "Please ask for refresh."
            )
        )
    elif status == "no_ongoing_contests":
        skipped = result.get("skipped_contests") or {}
        summary = ", ".join(f"{c} ({r})" for c, r in skipped.items()) or ", ".join(target_codes)
        final_status = "no_ongoing_contests"
        reply_text = (
            f"No ongoing assessment is currently active ({summary}). "
            "Please check if the assessment is still running."
        )
    elif status == "not_found":
        checked_str = ", ".join(result.get("checked_contests", []))
        final_status = "not_found"
        missing_str = (
            ", ".join(it["query"] for it in student_results)
            if len(student_results) > 1
            else parsed.identifiers[0]
        )
        reply_text = (
            f"Could not find '{missing_str}' in ongoing assessment(s) ({checked_str}). "
            "Please verify the username or PRN."
        )

    reply_sent = False
    if reply_text:
        reply_sent, _ = await _send_quoted_reply(
            operator_key=user.mobile_number,
            group_jid=payload.group_id,
            message_id=payload.message_id,
            reply_text=reply_text,
        )

    return {
        "handled": True,
        "status": final_status,
        "matched_username": matched_user,
        "identifiers": parsed.identifiers,
        "student_results": student_results,
        "checked_contests": result.get("checked_contests", []),
        "ongoing_contests": result.get("ongoing_contests", []),
        "skipped_contests": result.get("skipped_contests", {}),
        "reply": reply_text or None,
        "reply_sent": reply_sent,
    }
