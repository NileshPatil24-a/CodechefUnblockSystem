import json
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.automation.codechef import codechef_service
from app.config import get_settings
from app.database import get_db
from app.models import (
    Assessment,
    AuditLog,
    College,
    SupportOperator,
    UnblockRequest,
    WhatsAppGroup,
)
from app.schemas import (
    AuditLogRead,
    IncomingWhatsAppPayload,
    ManualCodeChefCheckPayload,
    QuickAgentSetupPayload,
    RequestActionPayload,
    SimulateMessagePayload,
    UnblockRequestRead,
)
from app.services.audit import record_audit
from app.services.secrets import decrypt_secret
from app.services.workflow import execute_request_action, process_incoming_whatsapp, send_operator_reply

router = APIRouter(prefix="/api", tags=["Operations"])


def _parse_trace(raw_trace: str) -> list[dict]:
    try:
        parsed = json.loads(raw_trace or "[]")
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _serialize_request(req: UnblockRequest) -> UnblockRequestRead:
    return UnblockRequestRead(
        id=req.id,
        operator_id=req.operator_id,
        group_id=req.group_id,
        college_id=req.college_id,
        assessment_id=req.assessment_id,
        whatsapp_message_id=req.whatsapp_message_id,
        group_jid=req.group_jid,
        group_name=req.group_name,
        sender_name=req.sender_name,
        sender_phone=req.sender_phone,
        raw_message=req.raw_message,
        intent=req.intent,
        parsed_username=req.parsed_username,
        parsed_assessment_code=req.parsed_assessment_code,
        confidence=req.confidence,
        parse_reason=req.parse_reason,
        status=req.status,
        before_status=req.before_status,
        after_status=req.after_status,
        reply_sent=req.reply_sent,
        reply_text=req.reply_text,
        error_message=req.error_message,
        agent_trace=_parse_trace(req.agent_trace),
        created_at=req.created_at,
        updated_at=req.updated_at,
        operator_name=req.operator.name if req.operator else "",
        college_name=req.college.name if req.college else "",
        assessment_code=req.assessment.assessment_code if req.assessment else req.parsed_assessment_code,
    )


@router.get("/dashboard/stats")
def get_dashboard_stats(db: Session = Depends(get_db)):
    settings = get_settings()
    operators = db.query(SupportOperator).all()
    return {
        "codechef_mode": settings.codechef_mode,
        "operators_total": len(operators),
        "operators_connected": sum(1 for o in operators if o.whatsapp_status == "ready"),
        "colleges_total": db.query(College).count(),
        "assessments_active": db.query(Assessment).filter(Assessment.is_active.is_(True)).count(),
        "groups_total": db.query(WhatsAppGroup).filter(WhatsAppGroup.is_active.is_(True)).count(),
        "requests_pending": db.query(UnblockRequest)
        .filter(UnblockRequest.status.in_(["pending_review", "needs_clarification", "processing"]))
        .count(),
        "requests_unblocked": db.query(UnblockRequest)
        .filter(UnblockRequest.status.in_(["unblocked", "already_unblocked"]))
        .count(),
        "requests_failed": db.query(UnblockRequest)
        .filter(UnblockRequest.status.in_(["failed", "not_found"]))
        .count(),
    }


@router.get("/requests", response_model=list[UnblockRequestRead])
def list_requests(
    status: str | None = None,
    operator_id: int | None = None,
    college_id: int | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    query = db.query(UnblockRequest)
    if status:
        query = query.filter(UnblockRequest.status == status)
    if operator_id is not None:
        query = query.filter(UnblockRequest.operator_id == operator_id)
    if college_id is not None:
        query = query.filter(UnblockRequest.college_id == college_id)

    items = query.order_by(UnblockRequest.created_at.desc()).limit(limit).all()
    return [_serialize_request(r) for r in items]


@router.post("/requests/simulate")
async def simulate_incoming_message(payload: SimulateMessagePayload, db: Session = Depends(get_db)):
    """Simulate an incoming WhatsApp group message without needing a live phone."""
    group = db.query(WhatsAppGroup).filter(WhatsAppGroup.id == payload.group_id).first() if payload.group_id else None
    operator = None
    if payload.operator_id:
        operator = db.query(SupportOperator).filter(SupportOperator.id == payload.operator_id).first()
    elif group and group.assigned_operator_id:
        operator = db.query(SupportOperator).filter(SupportOperator.id == group.assigned_operator_id).first()

    incoming = IncomingWhatsAppPayload(
        operator_key=operator.operator_key if operator else "default",
        message=payload.message,
        sender=payload.sender_phone,
        sender_name=payload.sender_name,
        is_group=True,
        group_name=group.group_name if group else "Simulated Group",
        group_id=group.group_jid if group else "",
        message_id=f"sim-{uuid.uuid4().hex[:12]}",
    )
    return await process_incoming_whatsapp(db, incoming, skip_gateway_reply=True)


@router.post("/requests/{request_id}/check", response_model=UnblockRequestRead)
async def check_student_for_request(
    request_id: int,
    payload: RequestActionPayload,
    db: Session = Depends(get_db),
):
    req = db.query(UnblockRequest).filter(UnblockRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Request not found.")
    updated = await execute_request_action(
        db,
        req,
        mode="check",
        assessment_id_override=payload.assessment_id,
        username_override=payload.username,
        reply_in_whatsapp=payload.reply_in_whatsapp,
        custom_reply=payload.custom_reply,
        actor=payload.actor,
    )
    return _serialize_request(updated)


@router.post("/requests/{request_id}/unblock", response_model=UnblockRequestRead)
async def unblock_student_for_request(
    request_id: int,
    payload: RequestActionPayload,
    db: Session = Depends(get_db),
):
    req = db.query(UnblockRequest).filter(UnblockRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Request not found.")
    updated = await execute_request_action(
        db,
        req,
        mode="unblock",
        assessment_id_override=payload.assessment_id,
        username_override=payload.username,
        reply_in_whatsapp=payload.reply_in_whatsapp,
        custom_reply=payload.custom_reply,
        actor=payload.actor,
    )
    return _serialize_request(updated)


@router.post("/requests/{request_id}/reject", response_model=UnblockRequestRead)
async def reject_request(
    request_id: int,
    payload: RequestActionPayload,
    db: Session = Depends(get_db),
):
    req = db.query(UnblockRequest).filter(UnblockRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Request not found.")

    req.status = "rejected"
    db.commit()
    record_audit(
        db,
        request_id=req.id,
        operator_id=req.operator_id,
        actor=payload.actor,
        action="request_rejected",
        details={"custom_reply": payload.custom_reply or ""},
    )

    if payload.reply_in_whatsapp and payload.custom_reply:
        op = db.query(SupportOperator).filter(SupportOperator.id == req.operator_id).first()
        await send_operator_reply(db, req=req, operator=op, reply_text=payload.custom_reply)

    db.refresh(req)
    return _serialize_request(req)


@router.post("/agent/quick-setup")
def quick_agent_setup(payload: QuickAgentSetupPayload, db: Session = Depends(get_db)):
    """One-step onboarding for a support engineer: link contest code + college + WhatsApp group."""
    operator = db.query(SupportOperator).filter(SupportOperator.id == payload.operator_id).first()
    if not operator:
        raise HTTPException(status_code=404, detail="Support operator not found.")

    short_code = payload.college_short_code.strip().upper()
    college = db.query(College).filter(College.short_code == short_code).first()
    if not college:
        college = College(
            name=payload.college_name.strip(),
            short_code=short_code,
            notes="Created via Quick Agent Setup",
        )
        db.add(college)
        db.commit()
        db.refresh(college)

    acode = payload.assessment_code.strip().upper()
    assessment = db.query(Assessment).filter(Assessment.assessment_code == acode).first()
    if not assessment:
        assessment = Assessment(
            college_id=college.id,
            assessment_code=acode,
            title=payload.assessment_title.strip() or f"{short_code} - {acode}",
            is_active=True,
        )
        db.add(assessment)
        db.commit()
        db.refresh(assessment)
    else:
        assessment.college_id = college.id
        assessment.is_active = True
        if payload.assessment_title.strip():
            assessment.title = payload.assessment_title.strip()
        db.commit()
        db.refresh(assessment)

    jid = payload.group_jid.strip()
    group = db.query(WhatsAppGroup).filter(WhatsAppGroup.group_jid == jid).first()
    if not group:
        group = WhatsAppGroup(
            group_jid=jid,
            group_name=payload.group_name.strip(),
            college_id=college.id,
            default_assessment_id=assessment.id,
            assigned_operator_id=operator.id,
            auto_execute=payload.auto_execute,
            is_active=True,
        )
        db.add(group)
    else:
        group.group_name = payload.group_name.strip()
        group.college_id = college.id
        group.default_assessment_id = assessment.id
        group.assigned_operator_id = operator.id
        group.auto_execute = payload.auto_execute
        group.is_active = True

    db.commit()
    db.refresh(group)

    record_audit(
        db,
        operator_id=operator.id,
        actor=operator.operator_key,
        action="quick_agent_setup",
        details={
            "college_short_code": college.short_code,
            "assessment_code": assessment.assessment_code,
            "manage_url": assessment.manage_url,
            "group_jid": group.group_jid,
            "group_name": group.group_name,
            "auto_execute": group.auto_execute,
        },
    )

    return {
        "ok": True,
        "operator_name": operator.name,
        "college_id": college.id,
        "college_short_code": college.short_code,
        "assessment_id": assessment.id,
        "assessment_code": assessment.assessment_code,
        "manage_url": assessment.manage_url,
        "group_id": group.id,
        "group_jid": group.group_jid,
        "group_name": group.group_name,
        "auto_execute": group.auto_execute,
    }


@router.post("/automation/codechef/test")
async def test_codechef_action(payload: ManualCodeChefCheckPayload, db: Session = Depends(get_db)):
    op = (
        db.query(SupportOperator)
        .filter(SupportOperator.operator_key == payload.operator_key)
        .first()
    )
    profile_dir = op.codechef_profile_dir if op else ""
    email = op.codechef_email if op else ""
    password = decrypt_secret(op.codechef_password_enc) if op else ""
    if payload.action == "unblock":
        result = await codechef_service.unblock_and_verify(
            assessment_code=payload.assessment_code.strip().upper(),
            username=payload.username.strip(),
            operator_key=payload.operator_key,
            profile_dir=profile_dir,
            email=email,
            password=password,
        )
    else:
        result = await codechef_service.search_student_and_check_status(
            assessment_code=payload.assessment_code.strip().upper(),
            username=payload.username.strip(),
            operator_key=payload.operator_key,
            profile_dir=profile_dir,
            email=email,
            password=password,
        )
    return result.to_dict()


@router.post("/automation/codechef/open-assessment")
async def open_codechef_assessment(assessment_code: str, operator_key: str = "default"):
    return await codechef_service.open_assessment(
        assessment_code=assessment_code.strip().upper(),
        operator_key=operator_key,
    )


@router.get("/audit-logs", response_model=list[AuditLogRead])
def list_audit_logs(limit: int = 100, db: Session = Depends(get_db)):
    return db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()


@router.post("/system/seed-demo")
def seed_demo_data(db: Session = Depends(get_db)):
    """Seed illustrative operators, colleges, assessments, and group mappings for quick testing."""
    created_summary = {"operators": 0, "colleges": 0, "assessments": 0, "groups": 0}

    demo_operators = [
        ("Nilesh (Support Lead)", "nilesh", "919800000001", "Support Lead"),
        ("Priya (Support)", "priya", "919800000002", "Support Engineer"),
    ]
    ops_by_key: dict[str, SupportOperator] = {}
    for name, key, phone, role in demo_operators:
        op = db.query(SupportOperator).filter(SupportOperator.operator_key == key).first()
        if not op:
            op = SupportOperator(name=name, operator_key=key, phone_number=phone, role=role)
            db.add(op)
            db.commit()
            db.refresh(op)
            created_summary["operators"] += 1
        ops_by_key[key] = op

    demo_colleges = [
        ("MIT World Peace University", "MITWPU", ["MITJAVA01", "MITDSA02"]),
        ("SVERI College of Engineering", "SVERI", ["SVERI01"]),
        ("R. C. Patel Institute of Technology", "RCPIT", ["RCPIT01"]),
    ]
    for cname, scode, codes in demo_colleges:
        college = db.query(College).filter(College.short_code == scode).first()
        if not college:
            college = College(name=cname, short_code=scode, notes="Illustrative demo record")
            db.add(college)
            db.commit()
            db.refresh(college)
            created_summary["colleges"] += 1

        first_assessment = None
        for idx, acode in enumerate(codes):
            assessment = db.query(Assessment).filter(Assessment.assessment_code == acode).first()
            if not assessment:
                assessment = Assessment(
                    college_id=college.id,
                    assessment_code=acode,
                    title=f"{scode} Assessment {idx + 1}",
                    is_active=True,
                )
                db.add(assessment)
                db.commit()
                db.refresh(assessment)
                created_summary["assessments"] += 1
            if first_assessment is None:
                first_assessment = assessment

        demo_jid = f"demo-{scode.lower()}@g.us"
        if not db.query(WhatsAppGroup).filter(WhatsAppGroup.group_jid == demo_jid).first():
            assigned_op = ops_by_key["nilesh"] if scode in ("MITWPU", "RCPIT") else ops_by_key["priya"]
            grp = WhatsAppGroup(
                group_jid=demo_jid,
                group_name=f"{scode} Faculty Support Group",
                college_id=college.id,
                default_assessment_id=first_assessment.id if first_assessment else None,
                assigned_operator_id=assigned_op.id,
                auto_execute=False,
                is_active=True,
            )
            db.add(grp)
            db.commit()
            created_summary["groups"] += 1

    return {"seeded": True, "created": created_summary}
