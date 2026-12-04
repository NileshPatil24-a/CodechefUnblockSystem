from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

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
    """Daily CodeChef contest codes entered by a support engineer (one per line)."""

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


class SupportOperator(Base):
    """A support team member who owns a dedicated WhatsApp session."""

    __tablename__ = "support_operators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    operator_key: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    phone_number: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    role: Mapped[str] = mapped_column(String(64), default="Support Engineer", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    whatsapp_status: Mapped[str] = mapped_column(String(32), default="disconnected", nullable=False)
    codechef_profile_dir: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    codechef_email: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    codechef_password_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    assigned_groups: Mapped[list["WhatsAppGroup"]] = relationship(
        back_populates="assigned_operator",
        cascade="all, delete-orphan",
    )
    requests: Mapped[list["UnblockRequest"]] = relationship(back_populates="operator")


class College(Base):
    """College or institution participating in CodeChef assessments."""

    __tablename__ = "colleges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    short_code: Mapped[str] = mapped_column(String(48), unique=True, index=True, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    assessments: Mapped[list["Assessment"]] = relationship(
        back_populates="college",
        cascade="all, delete-orphan",
        order_by="desc(Assessment.created_at)",
    )
    whatsapp_groups: Mapped[list["WhatsAppGroup"]] = relationship(back_populates="college")


class Assessment(Base):
    """CodeChef assessment belonging to a college (a college can have multiple)."""

    __tablename__ = "assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    college_id: Mapped[int] = mapped_column(ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True)
    assessment_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    college: Mapped["College"] = relationship(back_populates="assessments")

    @property
    def manage_url(self) -> str:
        return get_assessment_url(self.assessment_code)


class WhatsAppGroup(Base):
    """Maps a WhatsApp group JID to a college, active assessment, and primary support operator."""

    __tablename__ = "whatsapp_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    group_jid: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    group_name: Mapped[str] = mapped_column(String(180), nullable=False)
    college_id: Mapped[int | None] = mapped_column(ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True)
    default_assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assessments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assigned_operator_id: Mapped[int | None] = mapped_column(
        ForeignKey("support_operators.id", ondelete="SET NULL"), nullable=True, index=True
    )
    auto_execute: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    college: Mapped["College | None"] = relationship(back_populates="whatsapp_groups")
    default_assessment: Mapped["Assessment | None"] = relationship()
    assigned_operator: Mapped["SupportOperator | None"] = relationship(back_populates="assigned_groups")


class UnblockRequest(Base):
    """Tracks every student unblock or status check request from WhatsApp or dashboard."""

    __tablename__ = "unblock_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey("support_operators.id", ondelete="SET NULL"), nullable=True, index=True
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("whatsapp_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    college_id: Mapped[int | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assessments.id", ondelete="SET NULL"), nullable=True, index=True
    )

    whatsapp_message_id: Mapped[str] = mapped_column(String(128), default="", index=True, nullable=False)
    group_jid: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    group_name: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    sender_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    sender_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_message: Mapped[str] = mapped_column(Text, nullable=False)

    intent: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    parsed_username: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    parsed_assessment_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), default="low", nullable=False)
    parse_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)

    status: Mapped[str] = mapped_column(String(32), default="pending_review", index=True, nullable=False)
    before_status: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    after_status: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    reply_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reply_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    agent_trace: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    operator: Mapped["SupportOperator | None"] = relationship(back_populates="requests")
    group: Mapped["WhatsAppGroup | None"] = relationship()
    college: Mapped["College | None"] = relationship()
    assessment: Mapped["Assessment | None"] = relationship()


class AuditLog(Base):
    """Immutable audit trail of every parsing, browser, and WhatsApp action."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("unblock_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey("support_operators.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor: Mapped[str] = mapped_column(String(120), default="system", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    details: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
