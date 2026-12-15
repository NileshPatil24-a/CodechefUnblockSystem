from typing import Any
import httpx

from app.config import get_settings


class WhatsAppGatewayClient:
    """HTTP client for controlling per-operator sessions in the Node.js WhatsApp gateway."""

    def __init__(self, base_url: str | None = None) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.whatsapp_gateway_url).rstrip("/")

    async def health(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{self.base_url}/health")
            resp.raise_for_status()
            return resp.json()

    async def list_sessions(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{self.base_url}/sessions")
            resp.raise_for_status()
            return resp.json().get("sessions", [])

    async def start_session(self, operator_key: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{self.base_url}/sessions/{operator_key}/start")
            resp.raise_for_status()
            return resp.json()

    async def stop_session(self, operator_key: str, logout: bool = False) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.base_url}/sessions/{operator_key}/stop",
                json={"logout": logout},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_session_status(self, operator_key: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{self.base_url}/sessions/{operator_key}")
            resp.raise_for_status()
            return resp.json()

    async def get_groups(self, operator_key: str, refresh: bool = False) -> list[dict[str, Any]]:
        params = {"refresh": "1"} if refresh else None
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(
                f"{self.base_url}/sessions/{operator_key}/groups",
                params=params,
            )
            resp.raise_for_status()
            return resp.json().get("groups", [])

    async def send_message(
        self,
        operator_key: str,
        chat_id: str,
        text: str,
        quoted_message_id: str = "",
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.base_url}/sessions/{operator_key}/send",
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "quoted_message_id": quoted_message_id,
                },
            )
            resp.raise_for_status()
            return resp.json()
