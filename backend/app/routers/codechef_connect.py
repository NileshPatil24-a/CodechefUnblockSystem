import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.automation.codechef import codechef_service
from app.database import get_db
from app.models import User, UserContestCode, get_assessment_url
from app.services.auth import get_current_user
from app.services.secrets import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/api/codechef", tags=["CodeChef Login"])


class CodeChefCredentialsPayload(BaseModel):
    codechef_username: str = Field(min_length=2, max_length=120)
    codechef_password: str = Field(min_length=1, max_length=128)


class ContestCodesPayload(BaseModel):
    raw_text: str = ""


class CodeChefTestUnblockPayload(BaseModel):
    assessment_code: str = Field(min_length=2, max_length=64)
    username: str = Field(min_length=1, max_length=120)
    action: str = "unblock"  # "check" | "unblock"


def _profile_key(user: User) -> str:
    return f"user_{user.mobile_number}"


def _serialize_codechef_status(user: User, message: str = "") -> dict:
    profile_key = _profile_key(user)
    profile_path = user.codechef_chrome_profile or str(codechef_service._profile_dir(profile_key))
    return {
        "codechef_username": user.codechef_username,
        "has_credentials": bool(user.codechef_username and user.codechef_password_enc),
        "codechef_connected": user.codechef_connected,
        "chrome_profile_key": profile_key,
        "chrome_profile_dir": profile_path,
        "message": message,
    }


@router.get("/status")
def get_codechef_status(current_user: User = Depends(get_current_user)):
    """Return this support admin's CodeChef login status and dedicated Chrome profile info."""
    return _serialize_codechef_status(current_user)


@router.post("/connect")
async def connect_codechef(
    payload: CodeChefCredentialsPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save CodeChef username/password and bind one exclusive login to this admin's Chrome."""
    username = payload.codechef_username.strip()
    password = payload.codechef_password
    profile_key = _profile_key(current_user)

    # Enforce one CodeChef login per Chrome: if username changed, clear old Chrome cookies/profile
    if current_user.codechef_username and current_user.codechef_username.lower() != username.lower():
        await codechef_service.clear_profile_session(
            profile_key, current_user.codechef_chrome_profile
        )

    profile_dir = str(
        codechef_service._profile_dir(profile_key, current_user.codechef_chrome_profile)
    )
    current_user.codechef_username = username
    current_user.codechef_password_enc = encrypt_secret(password)
    current_user.codechef_chrome_profile = profile_dir

    result = await codechef_service.verify_or_login(
        operator_key=profile_key,
        username=username,
        password=password,
        profile_dir=profile_dir,
    )
    current_user.codechef_connected = bool(result.get("connected"))
    db.commit()
    db.refresh(current_user)

    if not result.get("success"):
        raise HTTPException(
            status_code=400,
            detail=result.get("message", "Could not verify CodeChef login."),
        )

    return _serialize_codechef_status(current_user, message=result.get("message", ""))


@router.post("/verify")
async def verify_codechef(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify the saved CodeChef session inside this admin's dedicated Chrome profile."""
    if not current_user.codechef_username or not current_user.codechef_password_enc:
        raise HTTPException(status_code=400, detail="Enter your CodeChef username and password first.")

    profile_key = _profile_key(current_user)
    password = decrypt_secret(current_user.codechef_password_enc)
    result = await codechef_service.verify_or_login(
        operator_key=profile_key,
        username=current_user.codechef_username,
        password=password,
        profile_dir=current_user.codechef_chrome_profile,
    )
    current_user.codechef_connected = bool(result.get("connected"))
    db.commit()
    db.refresh(current_user)
    return _serialize_codechef_status(current_user, message=result.get("message", ""))


@router.post("/login-browser")
async def open_codechef_browser(current_user: User = Depends(get_current_user)):
    """Open this admin's isolated Chrome window at CodeChef login if manual/CAPTCHA login is needed."""
    profile_key = _profile_key(current_user)
    return await codechef_service.launch_login_browser(
        operator_key=profile_key,
        profile_dir=current_user.codechef_chrome_profile,
    )


@router.post("/disconnect")
async def disconnect_codechef(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Clear this admin's Chrome session and saved CodeChef credentials."""
    profile_key = _profile_key(current_user)
    await codechef_service.clear_profile_session(profile_key, current_user.codechef_chrome_profile)
    current_user.codechef_username = ""
    current_user.codechef_password_enc = ""
    current_user.codechef_connected = False
    db.commit()
    db.refresh(current_user)
    return _serialize_codechef_status(
        current_user,
        message="Disconnected CodeChef and cleared this Chrome profile.",
    )


@router.get("/contest-codes")
def get_contest_codes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return daily contest codes entered by this support engineer."""
    rows = (
        db.query(UserContestCode)
        .filter(UserContestCode.user_id == current_user.id)
        .order_by(UserContestCode.id.asc())
        .all()
    )
    codes = [r.contest_code for r in rows]
    return {
        "contest_codes": codes,
        "raw_text": "\n".join(codes),
        "count": len(codes),
        "manage_urls": [get_assessment_url(c) for c in codes],
    }


@router.put("/contest-codes")
def save_contest_codes(
    payload: ContestCodesPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save daily contest codes (one per line) for this support engineer."""
    tokens = re.split(r"[\r\n,;\s]+", payload.raw_text or "")
    seen: set[str] = set()
    codes: list[str] = []
    for tok in tokens:
        clean = tok.strip().upper()
        if len(clean) >= 2 and clean not in seen:
            seen.add(clean)
            codes.append(clean)

    db.query(UserContestCode).filter(UserContestCode.user_id == current_user.id).delete()
    for code in codes:
        db.add(UserContestCode(user_id=current_user.id, contest_code=code))
    db.commit()

    return {
        "saved_count": len(codes),
        "contest_codes": codes,
        "raw_text": "\n".join(codes),
        "manage_urls": [get_assessment_url(c) for c in codes],
    }


@router.post("/test-unblock")
async def test_codechef_unblock(
    payload: CodeChefTestUnblockPayload,
    current_user: User = Depends(get_current_user),
):
    """Temporary live test endpoint: check if a student is blocked and unblock them."""
    if not current_user.codechef_username or not current_user.codechef_password_enc:
        raise HTTPException(
            status_code=400,
            detail="Save your CodeChef username and password first.",
        )

    profile_key = _profile_key(current_user)
    password = decrypt_secret(current_user.codechef_password_enc)
    code = payload.assessment_code.strip().upper()
    student = payload.username.strip()

    if payload.action == "check":
        result = await codechef_service.search_student_and_check_status(
            assessment_code=code,
            username=student,
            operator_key=profile_key,
            profile_dir=current_user.codechef_chrome_profile,
            email=current_user.codechef_username,
            password=password,
            mode_override="live",
        )
    else:
        result = await codechef_service.unblock_and_verify(
            assessment_code=code,
            username=student,
            operator_key=profile_key,
            profile_dir=current_user.codechef_chrome_profile,
            email=current_user.codechef_username,
            password=password,
            mode_override="live",
        )

    return result.to_dict()
