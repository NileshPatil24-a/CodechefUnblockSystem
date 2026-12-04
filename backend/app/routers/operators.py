from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.automation.codechef import codechef_service
from app.database import get_db
from app.models import SupportOperator
from app.schemas import SupportOperatorCreate, SupportOperatorRead, SupportOperatorUpdate
from app.services.audit import record_audit
from app.services.gateway_client import WhatsAppGatewayClient
from app.services.secrets import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/api/operators", tags=["Support Operators"])


def _serialize_operator(op: SupportOperator) -> SupportOperatorRead:
    return SupportOperatorRead(
        id=op.id,
        name=op.name,
        operator_key=op.operator_key,
        phone_number=op.phone_number,
        role=op.role,
        is_active=op.is_active,
        whatsapp_status=op.whatsapp_status,
        codechef_profile_dir=op.codechef_profile_dir,
        codechef_email=op.codechef_email,
        has_codechef_password=bool(op.codechef_password_enc),
        created_at=op.created_at,
    )


@router.get("", response_model=list[SupportOperatorRead])
async def list_operators(db: Session = Depends(get_db)):
    operators = db.query(SupportOperator).order_by(SupportOperator.created_at.asc()).all()
    # Best-effort sync of live WhatsApp statuses from gateway
    try:
        sessions = await WhatsAppGatewayClient().list_sessions()
        status_by_key = {s["operator_key"]: s.get("status", "disconnected") for s in sessions}
        changed = False
        for op in operators:
            live_status = status_by_key.get(op.operator_key)
            if live_status and op.whatsapp_status != live_status:
                op.whatsapp_status = live_status
                changed = True
        if changed:
            db.commit()
    except Exception:
        pass
    return [_serialize_operator(op) for op in operators]


@router.post("", response_model=SupportOperatorRead, status_code=201)
def create_operator(payload: SupportOperatorCreate, db: Session = Depends(get_db)):
    existing = (
        db.query(SupportOperator)
        .filter(SupportOperator.operator_key == payload.operator_key.lower())
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Operator key already exists.")

    op = SupportOperator(
        name=payload.name.strip(),
        operator_key=payload.operator_key.strip().lower(),
        phone_number=payload.phone_number.strip(),
        role=payload.role.strip() or "Support Engineer",
        codechef_profile_dir=payload.codechef_profile_dir.strip(),
        codechef_email=payload.codechef_email.strip(),
        codechef_password_enc=encrypt_secret(payload.codechef_password)
        if payload.codechef_password
        else "",
    )
    db.add(op)
    db.commit()
    db.refresh(op)
    record_audit(
        db,
        operator_id=op.id,
        actor="dashboard",
        action="operator_created",
        details={"operator_key": op.operator_key, "name": op.name},
    )
    return _serialize_operator(op)


@router.patch("/{operator_id}", response_model=SupportOperatorRead)
def update_operator(operator_id: int, payload: SupportOperatorUpdate, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    data = payload.model_dump(exclude_unset=True)
    raw_password = data.pop("codechef_password", None)
    if raw_password is not None and raw_password != "":
        op.codechef_password_enc = encrypt_secret(raw_password)
    if "codechef_email" in data and data["codechef_email"] is not None:
        data["codechef_email"] = data["codechef_email"].strip()

    for field, value in data.items():
        setattr(op, field, value)
    db.commit()
    db.refresh(op)
    record_audit(
        db,
        operator_id=op.id,
        actor="dashboard",
        action="operator_updated",
        details={
            "operator_key": op.operator_key,
            "updated_fields": list(payload.model_dump(exclude_unset=True).keys()),
        },
    )
    return _serialize_operator(op)


@router.delete("/{operator_id}")
async def delete_operator(operator_id: int, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    try:
        await WhatsAppGatewayClient().stop_session(op.operator_key, logout=True)
    except Exception:
        pass

    db.delete(op)
    db.commit()
    return {"deleted": True, "id": operator_id}


@router.post("/{operator_id}/whatsapp/start")
async def start_operator_whatsapp(operator_id: int, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    try:
        result = await WhatsAppGatewayClient().start_session(op.operator_key)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"WhatsApp gateway unavailable: {exc}") from exc

    op.whatsapp_status = result.get("status", "initializing")
    db.commit()
    return result


@router.post("/{operator_id}/whatsapp/stop")
async def stop_operator_whatsapp(
    operator_id: int,
    logout: bool = False,
    db: Session = Depends(get_db),
):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    try:
        result = await WhatsAppGatewayClient().stop_session(op.operator_key, logout=logout)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"WhatsApp gateway unavailable: {exc}") from exc

    op.whatsapp_status = "disconnected"
    db.commit()
    return result


@router.get("/{operator_id}/whatsapp/status")
async def get_operator_whatsapp_status(operator_id: int, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    try:
        result = await WhatsAppGatewayClient().get_session_status(op.operator_key)
        op.whatsapp_status = result.get("status", op.whatsapp_status)
        db.commit()
        return result
    except Exception as exc:
        return {
            "operator_key": op.operator_key,
            "status": "gateway_offline",
            "qr_data_url": None,
            "error": str(exc),
        }


@router.get("/{operator_id}/whatsapp/groups")
async def list_operator_whatsapp_groups(operator_id: int, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    try:
        groups = await WhatsAppGatewayClient().get_groups(op.operator_key)
        return {"operator_key": op.operator_key, "groups": groups}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch WhatsApp groups: {exc}") from exc


@router.post("/{operator_id}/codechef/login-browser")
async def launch_operator_codechef_login(operator_id: int, db: Session = Depends(get_db)):
    op = db.query(SupportOperator).filter(SupportOperator.id == operator_id).first()
    if not op:
        raise HTTPException(status_code=404, detail="Operator not found.")

    return await codechef_service.launch_login_browser(
        operator_key=op.operator_key,
        profile_dir=op.codechef_profile_dir,
    )
