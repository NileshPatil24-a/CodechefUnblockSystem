from fastapi import APIRouter, Depends, HTTPException

from app.models import User
from app.services.auth import get_current_user
from app.services.gateway_client import WhatsAppGatewayClient

router = APIRouter(prefix="/api/whatsapp", tags=["WhatsApp"])


@router.post("/connect")
async def connect_whatsapp(current_user: User = Depends(get_current_user)):
    """Start or resume this user's own WhatsApp Web session and return status/QR."""
    try:
        return await WhatsAppGatewayClient().start_session(current_user.mobile_number)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"WhatsApp gateway is not running on port 3001: {exc}",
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
            detail=f"WhatsApp gateway is not running on port 3001: {exc}",
        ) from exc
