from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.services.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    normalize_mobile,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Auth"])


class AuthCredentials(BaseModel):
    mobile_number: str = Field(min_length=8, max_length=24)
    password: str = Field(min_length=4, max_length=128)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mobile_number: str
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(payload: AuthCredentials, db: Session = Depends(get_db)):
    mobile = normalize_mobile(payload.mobile_number)
    if len(mobile) < 8:
        raise HTTPException(status_code=400, detail="Enter a valid mobile number (at least 8 digits).")

    existing = db.query(User).filter(User.mobile_number == mobile).first()
    if existing:
        raise HTTPException(status_code=409, detail="Mobile number is already registered.")

    user = User(
        mobile_number=mobile,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    return AuthResponse(access_token=token, user=UserRead.model_validate(user))


@router.post("/login", response_model=AuthResponse)
def login(payload: AuthCredentials, db: Session = Depends(get_db)):
    mobile = normalize_mobile(payload.mobile_number)
    user = db.query(User).filter(User.mobile_number == mobile).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile number or password.",
        )

    token = create_access_token(user)
    return AuthResponse(access_token=token, user=UserRead.model_validate(user))


@router.get("/me", response_model=UserRead)
def me(current_user: User = Depends(get_current_user)):
    return UserRead.model_validate(current_user)
