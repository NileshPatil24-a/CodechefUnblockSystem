from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class SupportOperatorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    operator_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    phone_number: str = ""
    role: str = "Support Engineer"
    codechef_profile_dir: str = ""
    codechef_email: str = ""
    codechef_password: str = ""


class SupportOperatorUpdate(BaseModel):
    name: str | None = None
    phone_number: str | None = None
    role: str | None = None
    is_active: bool | None = None
    codechef_profile_dir: str | None = None
    codechef_email: str | None = None
    codechef_password: str | None = None


class SupportOperatorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    operator_key: str
    phone_number: str
    role: str
    is_active: bool
    whatsapp_status: str
    codechef_profile_dir: str
    codechef_email: str = ""
    has_codechef_password: bool = False
    created_at: datetime


class CollegeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    short_code: str = Field(min_length=2, max_length=48)
    notes: str = ""


class CollegeUpdate(BaseModel):
    name: str | None = None
    short_code: str | None = None
    notes: str | None = None


class CollegeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    short_code: str
    notes: str
    created_at: datetime


class AssessmentCreate(BaseModel):
    college_id: int
    assessment_code: str = Field(min_length=2, max_length=64)
    title: str = ""
    is_active: bool = True


class AssessmentUpdate(BaseModel):
    title: str | None = None
    is_active: bool | None = None


class AssessmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    college_id: int
    assessment_code: str
    title: str
    is_active: bool
    manage_url: str
    created_at: datetime
    college_name: str = ""
    college_short_code: str = ""


class WhatsAppGroupCreate(BaseModel):
    group_jid: str = Field(min_length=3, max_length=128)
    group_name: str = Field(min_length=1, max_length=180)
    college_id: int | None = None
    default_assessment_id: int | None = None
    assigned_operator_id: int | None = None
    auto_execute: bool = False
    is_active: bool = True


class WhatsAppGroupUpdate(BaseModel):
    group_name: str | None = None
    college_id: int | None = None
    default_assessment_id: int | None = None
    assigned_operator_id: int | None = None
    auto_execute: bool | None = None
    is_active: bool | None = None


class WhatsAppGroupRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    group_jid: str
    group_name: str
    college_id: int | None
    default_assessment_id: int | None
    assigned_operator_id: int | None
    auto_execute: bool
    is_active: bool
    created_at: datetime
    college_name: str = ""
    assessment_code: str = ""
    operator_name: str = ""
    operator_key: str = ""


class IncomingWhatsAppPayload(BaseModel):
    operator_key: str = "default"
    message: str
    sender: str = ""
    sender_name: str = ""
    is_group: bool = True
    group_name: str = ""
    group_id: str = ""
    message_id: str = ""


class LegacyWhatsAppMessage(BaseModel):
    """Backwards-compatible payload for the original /process-message endpoint."""

    message: str
    sender: str
    is_group: bool = True
    group_name: str = ""
    group_id: str = ""
    operator_key: str = "default"


class SimulateMessagePayload(BaseModel):
    operator_id: int | None = None
    group_id: int | None = None
    sender_name: str = "Prof. Demo"
    sender_phone: str = "919999999999"
    message: str


class RequestActionPayload(BaseModel):
    assessment_id: int | None = None
    username: str | None = None
    reply_in_whatsapp: bool = True
    custom_reply: str | None = None
    actor: str = "dashboard_operator"


class UnblockRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    operator_id: int | None
    group_id: int | None
    college_id: int | None
    assessment_id: int | None
    whatsapp_message_id: str
    group_jid: str
    group_name: str
    sender_name: str
    sender_phone: str
    raw_message: str
    intent: str
    parsed_username: str
    parsed_assessment_code: str
    confidence: str
    parse_reason: str
    status: str
    before_status: str
    after_status: str
    reply_sent: bool
    reply_text: str
    error_message: str
    agent_trace: list[dict] = []
    created_at: datetime
    updated_at: datetime
    operator_name: str = ""
    college_name: str = ""
    assessment_code: str = ""


class QuickAgentSetupPayload(BaseModel):
    """One-step onboarding: support operator + college + contest code + WhatsApp group."""

    operator_id: int
    college_name: str = Field(min_length=1, max_length=180)
    college_short_code: str = Field(min_length=2, max_length=48)
    assessment_code: str = Field(min_length=2, max_length=64)
    assessment_title: str = ""
    group_jid: str = Field(min_length=3, max_length=128)
    group_name: str = Field(min_length=1, max_length=180)
    auto_execute: bool = True


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: int | None
    operator_id: int | None
    actor: str
    action: str
    details: str
    created_at: datetime


class ManualCodeChefCheckPayload(BaseModel):
    assessment_code: str
    username: str
    operator_key: str = "default"
    action: str = "check"  # "check" or "unblock"
