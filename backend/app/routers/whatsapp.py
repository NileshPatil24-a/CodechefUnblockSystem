from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SupportOperator
from app.schemas import IncomingWhatsAppPayload, LegacyWhatsAppMessage
from app.services.workflow import process_incoming_whatsapp

router = APIRouter(tags=["WhatsApp Webhook"])


class SessionStatusWebhook(BaseModel):
    operator_key: str
    status: str
    phone_number: str = ""


@router.post("/api/whatsapp/incoming")
async def whatsapp_incoming(payload: IncomingWhatsAppPayload, db: Session = Depends(get_db)):
    return await process_incoming_whatsapp(db, payload)


@router.post("/api/whatsapp/session-event")
def whatsapp_session_event(payload: SessionStatusWebhook, db: Session = Depends(get_db)):
    """Receive live session status updates pushed by the Node.js WhatsApp gateway."""
    op = (
        db.query(SupportOperator)
        .filter(SupportOperator.operator_key == payload.operator_key)
        .first()
    )
    if op:
        op.whatsapp_status = payload.status
        if payload.phone_number and not op.phone_number:
            op.phone_number = payload.phone_number
        db.commit()
    return {"ok": True}


@router.post("/process-message")
async def legacy_process_message(data: LegacyWhatsAppMessage, db: Session = Depends(get_db)):
    """Backwards-compatible endpoint matching the original prototype."""
    payload = IncomingWhatsAppPayload(
        operator_key=data.operator_key,
        message=data.message,
        sender=data.sender,
        sender_name=data.sender,
        is_group=data.is_group,
        group_name=data.group_name,
        group_id=data.group_id,
    )
    return await process_incoming_whatsapp(db, payload)
