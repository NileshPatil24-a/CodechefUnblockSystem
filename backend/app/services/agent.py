import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.automation.codechef import codechef_service
from app.models import Assessment, SupportOperator, UnblockRequest, WhatsAppGroup
from app.services.audit import record_audit
from app.services.secrets import decrypt_secret


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AgentStepRecord:
    step: str
    tool: str
    status: str  # "ok" | "skipped" | "needs_input" | "error"
    summary: str
    timestamp: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, str]:
        return {
            "step": self.step,
            "tool": self.tool,
            "status": self.status,
            "summary": self.summary,
            "timestamp": self.timestamp,
        }


def resolve_assessment_safely(
    db: Session,
    *,
    parsed_code: str,
    group: WhatsAppGroup | None,
) -> tuple[Assessment | None, str]:
    """Resolve assessment code without guessing across multiple active assessments."""
    if parsed_code:
        matched = (
            db.query(Assessment)
            .filter(Assessment.assessment_code.ilike(parsed_code.strip()))
            .first()
        )
        if matched:
            return matched, ""
        return None, f"Contest code '{parsed_code}' is not registered in the system."

    if group and group.default_assessment_id:
        default_assessment = (
            db.query(Assessment).filter(Assessment.id == group.default_assessment_id).first()
        )
        if default_assessment and default_assessment.is_active:
            return default_assessment, ""

    if group and group.college_id:
        active_assessments = (
            db.query(Assessment)
            .filter(Assessment.college_id == group.college_id, Assessment.is_active.is_(True))
            .all()
        )
        if len(active_assessments) == 1:
            return active_assessments[0], ""
        if len(active_assessments) > 1:
            codes = ", ".join(a.assessment_code for a in active_assessments)
            return None, (
                f"College has multiple active contests ({codes}) and no default or mentioned contest code."
            )
        return None, "No active contest code configured for this college."

    return None, "WhatsApp group is not mapped to a college or contest code yet."


class CodeChefSupportAgent:
    """Stateful tool-calling agent that handles WhatsApp unblock requests step by step."""

    async def run(
        self,
        db: Session,
        req: UnblockRequest,
        *,
        mode: str = "unblock",  # "check" | "unblock"
        reply_in_whatsapp: bool = True,
        custom_reply: str | None = None,
        actor: str = "unblock_agent",
        send_reply_fn=None,
    ) -> UnblockRequest:
        trace: list[dict[str, Any]] = []
        try:
            existing = json.loads(req.agent_trace or "[]")
            if isinstance(existing, list):
                trace.extend(existing)
        except Exception:
            pass

        def add_trace(step: str, tool: str, status: str, summary: str) -> None:
            trace.append(AgentStepRecord(step=step, tool=tool, status=status, summary=summary).to_dict())
            req.agent_trace = json.dumps(trace)

        operator = (
            db.query(SupportOperator).filter(SupportOperator.id == req.operator_id).first()
            if req.operator_id
            else None
        )
        group = (
            db.query(WhatsAppGroup).filter(WhatsAppGroup.id == req.group_id).first()
            if req.group_id
            else None
        )
        assessment = (
            db.query(Assessment).filter(Assessment.id == req.assessment_id).first()
            if req.assessment_id
            else None
        )

        # Step 1: Validate context (username + contest code)
        if not req.parsed_username:
            add_trace(
                "validate_inputs",
                "parser",
                "needs_input",
                "Missing CodeChef username in teacher message.",
            )
            req.status = "needs_clarification"
            req.error_message = "CodeChef username is required."
            db.commit()
            if reply_in_whatsapp and send_reply_fn and operator:
                await send_reply_fn(
                    db,
                    req=req,
                    operator=operator,
                    reply_text=(
                        "Please share the student's exact CodeChef username "
                        "(e.g. `CodeChef username: rahul_12`) so I can unblock them."
                    ),
                )
            db.refresh(req)
            return req

        if not assessment:
            assessment, err = resolve_assessment_safely(
                db, parsed_code=req.parsed_assessment_code, group=group
            )
            if assessment:
                req.assessment_id = assessment.id
                req.college_id = assessment.college_id

        if not assessment:
            add_trace(
                "resolve_contest",
                "assessment_registry",
                "needs_input",
                "Could not uniquely determine the active CodeChef contest code.",
            )
            req.status = "needs_clarification"
            req.error_message = "Select or specify a valid contest code."
            db.commit()
            if reply_in_whatsapp and send_reply_fn and operator:
                await send_reply_fn(
                    db,
                    req=req,
                    operator=operator,
                    reply_text=(
                        f"I found username `{req.parsed_username}`, please mention the contest code "
                        "(e.g. `MITJAVA01`) so I open the right assessment."
                    ),
                )
            db.refresh(req)
            return req

        add_trace(
            "resolve_contest",
            "assessment_registry",
            "ok",
            f"Resolved contest {assessment.assessment_code} for student '{req.parsed_username}'.",
        )

        req.status = "processing"
        req.error_message = ""
        db.commit()

        operator_key = operator.operator_key if operator else "default"
        profile_dir = operator.codechef_profile_dir if operator else ""
        admin_email = operator.codechef_email if operator else ""
        admin_password = decrypt_secret(operator.codechef_password_enc) if operator else ""

        # Step 2: Open CodeChef assessment page
        open_res = await codechef_service.open_assessment(
            assessment_code=assessment.assessment_code,
            operator_key=operator_key,
            profile_dir=profile_dir,
            email=admin_email,
            password=admin_password,
        )
        if not open_res.get("success"):
            add_trace(
                "open_assessment",
                "open_assessment",
                "error",
                open_res.get("message", "Failed to open CodeChef assessment page."),
            )
            req.status = "failed"
            req.error_message = open_res.get("message", "Failed to open assessment.")
            db.commit()
            db.refresh(req)
            return req

        add_trace(
            "open_assessment",
            "open_assessment",
            "ok",
            f"Opened {open_res.get('manage_url')} ({open_res.get('mode')} mode).",
        )

        # Step 3: Search student & check status
        check_res = await codechef_service.search_student_and_check_status(
            assessment_code=assessment.assessment_code,
            username=req.parsed_username,
            operator_key=operator_key,
            profile_dir=profile_dir,
            email=admin_email,
            password=admin_password,
        )
        req.before_status = check_res.before_status

        if check_res.student_status == "not_found":
            add_trace(
                "check_student",
                "search_student_and_check_status",
                "error",
                f"Student '{req.parsed_username}' not found in {assessment.assessment_code}.",
            )
            req.after_status = "not_found"
            req.status = "not_found"
            req.error_message = check_res.message
            db.commit()
            reply_msg = (
                f"Checked `{assessment.assessment_code}`: student `{req.parsed_username}` was not found. "
                "Please double-check the CodeChef username."
            )
            if reply_in_whatsapp and send_reply_fn and operator:
                await send_reply_fn(db, req=req, operator=operator, reply_text=custom_reply or reply_msg)
            db.refresh(req)
            return req

        if not check_res.success:
            add_trace(
                "check_student",
                "search_student_and_check_status",
                "error",
                check_res.message,
            )
            req.status = "failed"
            req.error_message = check_res.message
            db.commit()
            db.refresh(req)
            return req

        add_trace(
            "check_student",
            "search_student_and_check_status",
            "ok",
            f"Current status for '{req.parsed_username}' is '{check_res.student_status}'.",
        )

        # Step 4: Decide whether to unblock or report status
        if mode == "check":
            req.after_status = check_res.student_status
            req.status = "pending_review"
            reply_msg = (
                f"Status for `{req.parsed_username}` in `{assessment.assessment_code}`: "
                f"*{check_res.student_status}*."
            )
        elif check_res.student_status == "unblocked":
            add_trace(
                "unblock_student",
                "unblock_student",
                "skipped",
                f"Student '{req.parsed_username}' is already unblocked.",
            )
            req.after_status = "unblocked"
            req.status = "already_unblocked"
            reply_msg = (
                f"Checked `{req.parsed_username}` in `{assessment.assessment_code}` — "
                "student is not blocked. Please ask the student to refresh the page."
            )
        else:
            unblock_res = await codechef_service.unblock_and_verify(
                assessment_code=assessment.assessment_code,
                username=req.parsed_username,
                operator_key=operator_key,
                profile_dir=profile_dir,
                email=admin_email,
                password=admin_password,
            )
            req.after_status = unblock_res.after_status
            if not unblock_res.success:
                add_trace(
                    "unblock_student",
                    "unblock_student",
                    "error",
                    unblock_res.message,
                )
                req.status = "failed"
                req.error_message = unblock_res.message
                db.commit()
                db.refresh(req)
                return req

            add_trace(
                "unblock_student",
                "unblock_student",
                "ok",
                f"Unblocked '{req.parsed_username}' and verified status = '{unblock_res.after_status}'.",
            )
            req.status = "unblocked"
            reply_msg = (
                f"Unblocked `{req.parsed_username}` in `{assessment.assessment_code}`. "
                "Please ask the student to refresh the page."
            )

        db.commit()
        record_audit(
            db,
            request_id=req.id,
            operator_id=req.operator_id,
            actor=actor,
            action=f"agent_{mode}_completed",
            details={"status": req.status, "trace": trace},
        )

        # Step 5: Reply on WhatsApp via assigned operator's session
        if reply_in_whatsapp and send_reply_fn and operator:
            sent_ok = await send_reply_fn(
                db,
                req=req,
                operator=operator,
                reply_text=custom_reply or reply_msg,
            )
            add_trace(
                "reply_whatsapp",
                "whatsapp_gateway.send_message",
                "ok" if sent_ok else "error",
                (
                    f"Replied in '{req.group_name or req.group_jid}' using {operator.operator_key}'s WhatsApp."
                    if sent_ok
                    else "Could not send WhatsApp reply (check operator connection)."
                ),
            )
            db.commit()

        db.refresh(req)
        return req


unblock_agent = CodeChefSupportAgent()
