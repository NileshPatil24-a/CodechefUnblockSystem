from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.models import UserContestCode

CONTEST_CODE_TTL_HOURS = 24


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def purge_expired_contest_codes(
    db: Session,
    *,
    user_id: int | None = None,
    ttl_hours: int = CONTEST_CODE_TTL_HOURS,
) -> int:
    """Delete contest codes older than 24 hours."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=ttl_hours)
    query = db.query(UserContestCode)
    if user_id is not None:
        query = query.filter(UserContestCode.user_id == user_id)

    deleted = 0
    for row in query.all():
        if _as_utc(row.updated_at) <= cutoff:
            db.delete(row)
            deleted += 1

    if deleted:
        db.commit()
    return deleted


def get_active_contest_codes(
    db: Session,
    user_id: int,
    *,
    ttl_hours: int = CONTEST_CODE_TTL_HOURS,
) -> list[UserContestCode]:
    """Purge expired codes first, then return active contest code rows for a user."""
    purge_expired_contest_codes(db, user_id=user_id, ttl_hours=ttl_hours)
    return (
        db.query(UserContestCode)
        .filter(UserContestCode.user_id == user_id)
        .order_by(UserContestCode.id.asc())
        .all()
    )
