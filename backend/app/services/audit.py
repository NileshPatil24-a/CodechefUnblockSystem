import json
from typing import Any
from sqlalchemy.orm import Session

from app.models import AuditLog


def record_audit(
    db: Session,
    *,
    action: str,
    actor: str = "system",
    request_id: int | None = None,
    operator_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Persist a structured audit log entry."""
    entry = AuditLog(
        request_id=request_id,
        operator_id=operator_id,
        actor=actor,
        action=action,
        details=json.dumps(details or {}, default=str),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
