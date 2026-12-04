import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_codechef_ops.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from app.database import Base, engine, init_db  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    init_db()
    yield
    Base.metadata.drop_all(bind=engine)


def test_register_login_and_me():
    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "98765 43210", "password": "mypassword"},
        )
        assert reg.status_code == 201
        reg_data = reg.json()
        assert reg_data["user"]["mobile_number"] == "9876543210"
        assert "password" not in reg_data["user"]
        assert "password_hash" not in reg_data["user"]

        # Duplicate mobile fails with 409
        dup = client.post(
            "/api/auth/register",
            json={"mobile_number": "9876543210", "password": "other"},
        )
        assert dup.status_code == 409

        # Wrong password fails with 401
        bad = client.post(
            "/api/auth/login",
            json={"mobile_number": "9876543210", "password": "wrong"},
        )
        assert bad.status_code == 401

        # Correct login succeeds and /me verifies token
        login = client.post(
            "/api/auth/login",
            json={"mobile_number": "9876543210", "password": "mypassword"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]

        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["mobile_number"] == "9876543210"


def test_whatsapp_connect_status_and_disconnect(monkeypatch):
    from app.routers import whatsapp_connect

    async def fake_start(self, operator_key: str):
        return {"operator_key": operator_key, "status": "qr_ready", "qr_data_url": "data:image/png;base64,abc"}

    async def fake_status(self, operator_key: str):
        return {"operator_key": operator_key, "status": "ready", "phone_number": "919876543210", "qr_data_url": None}

    async def fake_stop(self, operator_key: str, logout: bool = False):
        return {"operator_key": operator_key, "status": "disconnected"}

    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "start_session", fake_start)
    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "get_session_status", fake_status)
    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "stop_session", fake_stop)

    with TestClient(app) as client:
        # Requires auth
        unauth = client.post("/api/whatsapp/connect")
        assert unauth.status_code == 401

        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9876543210", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        conn = client.post("/api/whatsapp/connect", headers=headers)
        assert conn.status_code == 200
        assert conn.json()["operator_key"] == "9876543210"
        assert conn.json()["status"] == "qr_ready"

        st = client.get("/api/whatsapp/status", headers=headers)
        assert st.status_code == 200
        assert st.json()["status"] == "ready"

        disc = client.post("/api/whatsapp/disconnect?logout=true", headers=headers)
        assert disc.status_code == 200
        assert disc.json()["status"] == "disconnected"


def test_whatsapp_auto_resumes_saved_session(monkeypatch):
    from app.routers import whatsapp_connect

    async def fake_status(self, operator_key: str):
        return {
            "operator_key": operator_key,
            "status": "disconnected",
            "has_saved_session": True,
            "qr_data_url": None,
        }

    async def fake_start(self, operator_key: str):
        return {
            "operator_key": operator_key,
            "status": "initializing",
            "has_saved_session": True,
            "qr_data_url": None,
        }

    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "get_session_status", fake_status)
    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "start_session", fake_start)

    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9988776655", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        st = client.get("/api/whatsapp/status", headers=headers)
        assert st.status_code == 200
        assert st.json()["status"] == "initializing"
        assert st.json()["has_saved_session"] is True
        assert st.json()["qr_data_url"] is None


def test_codechef_one_login_per_chrome(monkeypatch):
    from app.routers import codechef_connect

    cleared_profiles: list[str] = []

    async def fake_clear(operator_key: str, profile_dir: str = ""):
        cleared_profiles.append(operator_key)
        return profile_dir

    async def fake_verify_or_login(*, operator_key: str, username: str, password: str, profile_dir: str = "", mode_override=None):
        return {
            "success": True,
            "connected": True,
            "mode": "mock",
            "username": username,
            "profile_dir": profile_dir,
            "message": f"Connected {username}",
        }

    monkeypatch.setattr(codechef_connect.codechef_service, "clear_profile_session", fake_clear)
    monkeypatch.setattr(codechef_connect.codechef_service, "verify_or_login", fake_verify_or_login)

    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9123456789", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        # Connect first CodeChef login
        c1 = client.post(
            "/api/codechef/connect",
            headers=headers,
            json={"codechef_username": "admin_one", "codechef_password": "pw1"},
        )
        assert c1.status_code == 200
        d1 = c1.json()
        assert d1["codechef_username"] == "admin_one"
        assert d1["codechef_connected"] is True
        assert d1["chrome_profile_key"] == "user_9123456789"
        assert "pw1" not in str(d1)
        assert cleared_profiles == []

        # Switching CodeChef account clears the previous Chrome profile login first
        c2 = client.post(
            "/api/codechef/connect",
            headers=headers,
            json={"codechef_username": "admin_two", "codechef_password": "pw2"},
        )
        assert c2.status_code == 200
        assert c2.json()["codechef_username"] == "admin_two"
        assert cleared_profiles == ["user_9123456789"]

        # Disconnect clears profile and credentials
        disc = client.post("/api/codechef/disconnect", headers=headers)
        assert disc.status_code == 200
        assert disc.json()["codechef_connected"] is False
        assert disc.json()["has_credentials"] is False


def test_temporary_codechef_test_unblock_endpoint(monkeypatch):
    from app.automation.codechef import AutomationResult
    from app.routers import codechef_connect

    async def fake_verify_or_login(*, operator_key: str, username: str, password: str, profile_dir: str = "", mode_override=None):
        return {
            "success": True,
            "connected": True,
            "mode": "mock",
            "username": username,
            "profile_dir": profile_dir,
            "message": "OK",
        }

    async def fake_unblock_and_verify(**kwargs):
        assert kwargs["mode_override"] == "live"
        assert kwargs["assessment_code"] == "MITJAVA01"
        assert kwargs["username"] == "madhura1"
        return AutomationResult(
            success=True,
            mode="live",
            assessment_code="MITJAVA01",
            manage_url="https://www.codechef.com/manage/MITJAVA01?tab=assessment_users",
            username="madhura1",
            student_status="unblocked",
            before_status="blocked",
            after_status="unblocked",
            message="Successfully unblocked and verified 'madhura1' in MITJAVA01.",
        )

    monkeypatch.setattr(codechef_connect.codechef_service, "verify_or_login", fake_verify_or_login)
    monkeypatch.setattr(codechef_connect.codechef_service, "unblock_and_verify", fake_unblock_and_verify)

    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9158244041", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        client.post(
            "/api/codechef/connect",
            headers=headers,
            json={"codechef_username": "nileshpatil123", "codechef_password": "pw"},
        )

        res = client.post(
            "/api/codechef/test-unblock",
            headers=headers,
            json={"assessment_code": "MITJAVA01", "username": "madhura1", "action": "unblock"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["before_status"] == "blocked"
        assert body["after_status"] == "unblocked"


def test_whatsapp_group_checkbox_access_selection(monkeypatch):
    from app.routers import whatsapp_connect

    async def fake_get_groups(self, operator_key: str):
        return [
            {"group_jid": "111@g.us", "group_name": "MITWPU Support", "participants_count": 12},
            {"group_jid": "222@g.us", "group_name": "Family Group", "participants_count": 8},
            {"group_jid": "333@g.us", "group_name": "SVERI Support", "participants_count": 20},
        ]

    monkeypatch.setattr(whatsapp_connect.WhatsAppGatewayClient, "get_groups", fake_get_groups)

    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9158244041", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        # Initially nothing selected
        res1 = client.get("/api/whatsapp/groups", headers=headers)
        assert res1.status_code == 200
        assert res1.json()["selected_count"] == 0
        assert len(res1.json()["groups"]) == 3

        # Save 2 selected groups via checkboxes
        save = client.put(
            "/api/whatsapp/groups",
            headers=headers,
            json={
                "selected_groups": [
                    {"group_jid": "111@g.us", "group_name": "MITWPU Support"},
                    {"group_jid": "333@g.us", "group_name": "SVERI Support"},
                ]
            },
        )
        assert save.status_code == 200
        assert save.json()["saved_count"] == 2

        # Re-fetching marks only those 2 as selected
        res2 = client.get("/api/whatsapp/groups", headers=headers)
        assert res2.status_code == 200
        assert res2.json()["selected_count"] == 2
        by_jid = {g["group_jid"]: g["is_selected"] for g in res2.json()["groups"]}
        assert by_jid == {"111@g.us": True, "222@g.us": False, "333@g.us": True}

        sel = client.get("/api/whatsapp/groups/selected", headers=headers)
        assert sel.status_code == 200
        assert len(sel.json()["selected_groups"]) == 2


def test_daily_contest_codes_textarea_save_and_fetch():
    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"mobile_number": "9158244041", "password": "secret"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}

        # Save multi-line contest codes (with duplicates & whitespace)
        save = client.put(
            "/api/codechef/contest-codes",
            headers=headers,
            json={"raw_text": " mitjava01 \nsvfymcajava\nMITJAVA01\nrcpit01 "},
        )
        assert save.status_code == 200
        body = save.json()
        assert body["saved_count"] == 3
        assert body["contest_codes"] == ["MITJAVA01", "SVFYMCAJAVA", "RCPIT01"]
        assert body["raw_text"] == "MITJAVA01\nSVFYMCAJAVA\nRCPIT01"
        assert body["manage_urls"][0] == "https://www.codechef.com/manage/MITJAVA01?tab=assessment_users"

        fetched = client.get("/api/codechef/contest-codes", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["count"] == 3
        assert fetched.json()["contest_codes"] == ["MITJAVA01", "SVFYMCAJAVA", "RCPIT01"]






