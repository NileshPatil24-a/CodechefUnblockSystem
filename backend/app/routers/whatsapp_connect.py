import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserAllowedGroup
from app.services.auth import get_current_user
from app.services.gateway_client import WhatsAppGatewayClient

router = APIRouter(prefix="/api/whatsapp", tags=["WhatsApp"])


class GroupSelectionItem(BaseModel):
    group_jid: str
    group_name: str


class SaveAllowedGroupsPayload(BaseModel):
    selected_groups: list[GroupSelectionItem]


@router.post("/connect")
async def connect_whatsapp(current_user: User = Depends(get_current_user)):
    """Start or resume this user's own WhatsApp Web session and return status/QR."""
    try:
        return await WhatsAppGatewayClient().start_session(current_user.mobile_number)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"WhatsApp gateway is not running on port 3001 ({_format_exc(exc)}).",
        ) from exc


@router.get("/status")
async def whatsapp_status(current_user: User = Depends(get_current_user)):
    """Get this user's live WhatsApp connection status and auto-resume if already paired."""
    client = WhatsAppGatewayClient()
    try:
        state = await client.get_session_status(current_user.mobile_number)
        if state.get("status") == "disconnected" and state.get("has_saved_session"):
            state = await client.start_session(current_user.mobile_number)
        return state
    except Exception as exc:
        return {
            "operator_key": current_user.mobile_number,
            "status": "gateway_offline",
            "phone_number": "",
            "qr_data_url": None,
            "has_saved_session": False,
            "last_error": f"WhatsApp gateway unreachable: {exc}",
        }


@router.post("/disconnect")
async def disconnect_whatsapp(logout: bool = False, current_user: User = Depends(get_current_user)):
    """Stop or log out this user's WhatsApp session."""
    try:
        return await WhatsAppGatewayClient().stop_session(
            current_user.mobile_number, logout=logout
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"WhatsApp gateway is not running on port 3001 ({_format_exc(exc)}).",
        ) from exc


@router.get("/groups/selected")
def list_selected_groups(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the WhatsApp groups this support engineer has already granted access to."""
    rows = (
        db.query(UserAllowedGroup)
        .filter(UserAllowedGroup.user_id == current_user.id)
        .order_by(UserAllowedGroup.group_name.asc())
        .all()
    )
    return {
        "selected_groups": [
            {"group_jid": r.group_jid, "group_name": r.group_name} for r in rows
        ]
    }


def _format_exc(exc: Exception) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


@router.get("/groups")
async def list_whatsapp_groups(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch all WhatsApp groups from the user's connected phone and mark selected ones."""
    try:
        client = WhatsAppGatewayClient()
        raw_groups = await (
            client.get_groups(current_user.mobile_number, refresh=True)
            if refresh
            else client.get_groups(current_user.mobile_number)
        )
    except httpx.HTTPStatusError as exc:
        detail = "WhatsApp must be connected (ready) before loading groups."
        try:
            detail = exc.response.json().get("error", detail)
        except Exception:
            pass
        raise HTTPException(status_code=exc.response.status_code, detail=detail) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"WhatsApp gateway is unreachable ({_format_exc(exc)}).",
        ) from exc

    saved_jids = {
        row.group_jid
        for row in db.query(UserAllowedGroup)
        .filter(UserAllowedGroup.user_id == current_user.id)
        .all()
    }

    groups = [
        {
            "group_jid": g.get("group_jid", ""),
            "group_name": g.get("group_name", "Unnamed Group"),
            "participants_count": g.get("participants_count", 0),
            "is_selected": g.get("group_jid", "") in saved_jids,
        }
        for g in raw_groups
        if g.get("group_jid")
    ]
    groups.sort(key=lambda item: (not item["is_selected"], item["group_name"].lower()))
    return {
        "groups": groups,
        "selected_count": sum(1 for g in groups if g["is_selected"]),
    }


@router.put("/groups")
def save_allowed_groups(
    payload: SaveAllowedGroupsPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save the support engineer's selected WhatsApp groups (checkbox access control)."""
    db.query(UserAllowedGroup).filter(UserAllowedGroup.user_id == current_user.id).delete()

    seen_jids: set[str] = set()
    saved_items: list[dict[str, str]] = []
    for item in payload.selected_groups:
        jid = item.group_jid.strip()
        if not jid or jid in seen_jids:
            continue
        seen_jids.add(jid)
        row = UserAllowedGroup(
            user_id=current_user.id,
            group_jid=jid,
            group_name=item.group_name.strip() or jid,
        )
        db.add(row)
        saved_items.append({"group_jid": row.group_jid, "group_name": row.group_name})

    db.commit()
    return {
        "saved_count": len(saved_items),
        "selected_groups": saved_items,
    }
