from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_assessment_url(assessment_code: str) -> str:
    """Build the CodeChef assessment users management URL."""
    code = assessment_code.strip()
    return f"https://www.codechef.com/manage/{code}?tab=assessment_users"


class User(Base):
    """Registered support engineer account authenticated by mobile number and password."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    mobile_number: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    codechef_username: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    codechef_password_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    codechef_connected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    codechef_chrome_profile: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class UserAllowedGroup(Base):
    """WhatsApp groups explicitly selected by a support engineer for bot access."""

    __tablename__ = "user_allowed_groups"
    __table_args__ = (UniqueConstraint("user_id", "group_jid", name="uq_user_group_jid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_jid: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    group_name: Mapped[str] = mapped_column(String(180), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class UserContestCode(Base):
    """Daily CodeChef contest codes entered by a support engineer (auto-purged after 24h)."""

    __tablename__ = "user_contest_codes"
    __table_args__ = (UniqueConstraint("user_id", "contest_code", name="uq_user_contest_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contest_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
