import json
from datetime import datetime, timezone
from typing import Any
import httpx
from sqlalchemy.orm import Session

from app.models import (
    Assessment,
    SupportOperator,
    UnblockRequest,
    WhatsAppGroup,
)
from app.schemas import IncomingWhatsAppPayload
from app.services.agent import resolve_assessment_safely, unblock_agent
from app.services.audit import record_audit
from app.services.gateway_client import WhatsAppGatewayClient
from app.services.parser import parse_whatsapp_message


async def send_operator_reply(
    db: Session,
    *,
    req: UnblockRequest,
    operator: SupportOperator | None,
    reply_text: str,
) -> bool:
    """Send a WhatsApp reply using the assigned support operator's own WhatsApp session."""
    if not reply_text or not req.group_jid or operator is None:
        return False

    if req.group_jid.startswith(("manual-", "demo-")) or req.whatsapp_message_id.startswith("sim-"):
        req.reply_text = f"[SIMULATED] {reply_text}"
        db.commit()
        record_audit(
            db,
            request_id=req.id,
            operator_id=operator.id,
            actor=operator.operator_key,
            action="whatsapp_reply_simulated",
            details={"group_jid": req.group_jid, "reply_text": reply_text},
        )
        return True

    client = WhatsAppGatewayClient()
    try:
        await client.send_message(
            operator_key=operator.operator_key,
            chat_id=req.group_jid,
            text=reply_text,
            quoted_message_id=req.whatsapp_message_id,
        )
        req.reply_sent = True
        req.reply_text = reply_text
        db.commit()
        record_audit(
            db,
            request_id=req.id,
            operator_id=operator.id,
            actor=operator.operator_key,
            action="whatsapp_reply_sent",
            details={"group_jid": req.group_jid, "reply_text": reply_text},
        )
        return True
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text if exc.response is not None else str(exc)
        req.error_message = f"WhatsApp reply failed ({exc.response.status_code}): {detail}"
        db.commit()
        record_audit(
            db,
            request_id=req.id,
            operator_id=operator.id,
            actor=operator.operator_key,
            action="whatsapp_reply_failed",
            details={"error": req.error_message},
        )
        return False
    except Exception as exc:
        req.error_message = f"WhatsApp reply failed: {exc}"
        db.commit()
        record_audit(
            db,
            request_id=req.id,
            operator_id=operator.id,
            actor=operator.operator_key,
            action="whatsapp_reply_failed",
            details={"error": str(exc)},
        )
        return False


async def execute_request_action(
    db: Session,
    req: UnblockRequest,
    *,
    mode: str = "unblock",  # "check" | "unblock"
    assessment_id_override: int | None = None,
    username_override: str | None = None,
    reply_in_whatsapp: bool = True,
    custom_reply: str | None = None,
    actor: str = "dashboard_operator",
) -> UnblockRequest:
    """Run the multi-step CodeChef support agent for a request."""
    if assessment_id_override:
        req.assessment_id = assessment_id_override
        assessment = db.query(Assessment).filter(Assessment.id == assessment_id_override).first()
        if assessment:
            req.college_id = assessment.college_id
    if username_override:
        req.parsed_username = username_override.strip()
    db.commit()

    return await unblock_agent.run(
        db,
        req,
        mode=mode,
        reply_in_whatsapp=reply_in_whatsapp,
        custom_reply=custom_reply,
        actor=actor,
        send_reply_fn=send_operator_reply,
    )


async def process_incoming_whatsapp(
    db: Session,
    payload: IncomingWhatsAppPayload,
    *,
    skip_gateway_reply: bool = False,
) -> dict[str, Any]:
    """Process an incoming WhatsApp message for a specific support operator session."""
    operator = (
        db.query(SupportOperator)
        .filter(SupportOperator.operator_key == payload.operator_key)
        .first()
    )

    if payload.message_id:
        existing = (
            db.query(UnblockRequest)
            .filter(UnblockRequest.whatsapp_message_id == payload.message_id)
            .first()
        )
        if existing:
            return {
                "handled": False,
                "reason": "duplicate_message_id",
                "reply": None,
                "request_id": existing.id,
            }

    group = (
        db.query(WhatsAppGroup).filter(WhatsAppGroup.group_jid == payload.group_id).first()
        if payload.group_id
        else None
    )

    if group and not group.is_active:
        return {"handled": False, "reason": "group_inactive", "reply": None}

    # Prevent duplicate processing when multiple support operators sit in the same WhatsApp group
    if group and group.assigned_operator_id and operator and group.assigned_operator_id != operator.id:
        return {
            "handled": False,
            "reason": "assigned_to_different_operator",
            "reply": None,
        }

    if group and group.assigned_operator_id and operator is None:
        operator = (
            db.query(SupportOperator)
            .filter(SupportOperator.id == group.assigned_operator_id)
            .first()
        )

    all_assessment_codes = [a.assessment_code for a in db.query(Assessment).all()]
    parsed = await parse_whatsapp_message(payload.message, known_assessment_codes=all_assessment_codes)

    if parsed.intent == "ignore":
        return {"handled": False, "reason": "ignored_chatter", "reply": None}

    assessment, resolution_error = resolve_assessment_safely(
        db,
        parsed_code=parsed.assessment_code,
        group=group,
    )

    college_id = group.college_id if group else (assessment.college_id if assessment else None)
    needs_clarification = parsed.needs_clarification or assessment is None
    reason_parts = [parsed.reason]
    if resolution_error:
        reason_parts.append(resolution_error)

    initial_trace = [
        {
            "step": "understand_message",
            "tool": "parser",
            "status": "needs_input" if parsed.needs_clarification else "ok",
            "summary": parsed.reason,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    ]

    req = UnblockRequest(
        operator_id=operator.id if operator else None,
        group_id=group.id if group else None,
        college_id=college_id,
        assessment_id=assessment.id if assessment else None,
        whatsapp_message_id=payload.message_id,
        group_jid=payload.group_id,
        group_name=payload.group_name or (group.group_name if group else ""),
        sender_name=payload.sender_name or payload.sender,
        sender_phone=payload.sender,
        raw_message=payload.message,
        intent=parsed.intent,
        parsed_username=parsed.username,
        parsed_assessment_code=parsed.assessment_code or (assessment.assessment_code if assessment else ""),
        confidence=parsed.confidence,
        parse_reason=" | ".join(p for p in reason_parts if p),
        status="needs_clarification" if needs_clarification else "pending_review",
        agent_trace=json.dumps(initial_trace),
    )
    db.add(req)
    db.commit()
    db.refresh(req)

    record_audit(
        db,
        request_id=req.id,
        operator_id=req.operator_id,
        actor=payload.operator_key,
        action="message_received",
        details={
            "group_jid": payload.group_id,
            "group_name": req.group_name,
            "sender": payload.sender,
            "intent": parsed.intent,
            "username": parsed.username,
            "assessment_code": req.parsed_assessment_code,
            "needs_clarification": needs_clarification,
        },
    )

    if group and group.auto_execute:
        mode = "check" if parsed.intent == "check_status" else "unblock"
        req = await unblock_agent.run(
            db,
            req,
            mode=mode,
            reply_in_whatsapp=not skip_gateway_reply,
            actor="auto_agent",
            send_reply_fn=send_operator_reply,
        )
        return {
            "handled": True,
            "request_id": req.id,
            "status": req.status,
            "reply": req.reply_text or None,
        }

    return {
        "handled": True,
        "request_id": req.id,
        "status": req.status,
        "reply": None,
    }
