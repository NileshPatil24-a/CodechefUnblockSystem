from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Assessment, College, SupportOperator, WhatsAppGroup
from app.schemas import (
    AssessmentCreate,
    AssessmentRead,
    AssessmentUpdate,
    CollegeCreate,
    CollegeRead,
    CollegeUpdate,
    WhatsAppGroupCreate,
    WhatsAppGroupRead,
    WhatsAppGroupUpdate,
)

router = APIRouter(prefix="/api", tags=["Registry"])


def _serialize_assessment(assessment: Assessment) -> AssessmentRead:
    return AssessmentRead(
        id=assessment.id,
        college_id=assessment.college_id,
        assessment_code=assessment.assessment_code,
        title=assessment.title,
        is_active=assessment.is_active,
        manage_url=assessment.manage_url,
        created_at=assessment.created_at,
        college_name=assessment.college.name if assessment.college else "",
        college_short_code=assessment.college.short_code if assessment.college else "",
    )


def _serialize_group(group: WhatsAppGroup) -> WhatsAppGroupRead:
    return WhatsAppGroupRead(
        id=group.id,
        group_jid=group.group_jid,
        group_name=group.group_name,
        college_id=group.college_id,
        default_assessment_id=group.default_assessment_id,
        assigned_operator_id=group.assigned_operator_id,
        auto_execute=group.auto_execute,
        is_active=group.is_active,
        created_at=group.created_at,
        college_name=group.college.name if group.college else "",
        assessment_code=group.default_assessment.assessment_code if group.default_assessment else "",
        operator_name=group.assigned_operator.name if group.assigned_operator else "",
        operator_key=group.assigned_operator.operator_key if group.assigned_operator else "",
    )


# --- Colleges ---


@router.get("/colleges", response_model=list[CollegeRead])
def list_colleges(db: Session = Depends(get_db)):
    return db.query(College).order_by(College.name.asc()).all()


@router.post("/colleges", response_model=CollegeRead, status_code=201)
def create_college(payload: CollegeCreate, db: Session = Depends(get_db)):
    short_code = payload.short_code.strip().upper()
    if db.query(College).filter(College.short_code == short_code).first():
        raise HTTPException(status_code=409, detail="College short code already exists.")

    college = College(
        name=payload.name.strip(),
        short_code=short_code,
        notes=payload.notes.strip(),
    )
    db.add(college)
    db.commit()
    db.refresh(college)
    return college


@router.patch("/colleges/{college_id}", response_model=CollegeRead)
def update_college(college_id: int, payload: CollegeUpdate, db: Session = Depends(get_db)):
    college = db.query(College).filter(College.id == college_id).first()
    if not college:
        raise HTTPException(status_code=404, detail="College not found.")
    data = payload.model_dump(exclude_unset=True)
    if "short_code" in data and data["short_code"]:
        data["short_code"] = data["short_code"].strip().upper()
    for k, v in data.items():
        setattr(college, k, v)
    db.commit()
    db.refresh(college)
    return college


@router.delete("/colleges/{college_id}")
def delete_college(college_id: int, db: Session = Depends(get_db)):
    college = db.query(College).filter(College.id == college_id).first()
    if not college:
        raise HTTPException(status_code=404, detail="College not found.")
    db.delete(college)
    db.commit()
    return {"deleted": True, "id": college_id}


# --- Assessments ---


@router.get("/assessments", response_model=list[AssessmentRead])
def list_assessments(
    college_id: int | None = None,
    active_only: bool = False,
    db: Session = Depends(get_db),
):
    query = db.query(Assessment)
    if college_id is not None:
        query = query.filter(Assessment.college_id == college_id)
    if active_only:
        query = query.filter(Assessment.is_active.is_(True))
    items = query.order_by(Assessment.created_at.desc()).all()
    return [_serialize_assessment(a) for a in items]


@router.post("/assessments", response_model=AssessmentRead, status_code=201)
def create_assessment(payload: AssessmentCreate, db: Session = Depends(get_db)):
    college = db.query(College).filter(College.id == payload.college_id).first()
    if not college:
        raise HTTPException(status_code=404, detail="College not found.")

    code = payload.assessment_code.strip().upper()
    if db.query(Assessment).filter(Assessment.assessment_code == code).first():
        raise HTTPException(status_code=409, detail="Assessment code already exists.")

    assessment = Assessment(
        college_id=college.id,
        assessment_code=code,
        title=payload.title.strip() or f"{college.short_code} - {code}",
        is_active=payload.is_active,
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return _serialize_assessment(assessment)


@router.patch("/assessments/{assessment_id}", response_model=AssessmentRead)
def update_assessment(assessment_id: int, payload: AssessmentUpdate, db: Session = Depends(get_db)):
    assessment = db.query(Assessment).filter(Assessment.id == assessment_id).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(assessment, k, v)
    db.commit()
    db.refresh(assessment)
    return _serialize_assessment(assessment)


@router.delete("/assessments/{assessment_id}")
def delete_assessment(assessment_id: int, db: Session = Depends(get_db)):
    assessment = db.query(Assessment).filter(Assessment.id == assessment_id).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found.")
    db.delete(assessment)
    db.commit()
    return {"deleted": True, "id": assessment_id}


# --- WhatsApp Groups ---


@router.get("/groups", response_model=list[WhatsAppGroupRead])
def list_groups(db: Session = Depends(get_db)):
    items = db.query(WhatsAppGroup).order_by(WhatsAppGroup.created_at.desc()).all()
    return [_serialize_group(g) for g in items]


@router.post("/groups", response_model=WhatsAppGroupRead, status_code=201)
def upsert_or_create_group(payload: WhatsAppGroupCreate, db: Session = Depends(get_db)):
    existing = db.query(WhatsAppGroup).filter(WhatsAppGroup.group_jid == payload.group_jid.strip()).first()
    if existing:
        existing.group_name = payload.group_name.strip()
        existing.college_id = payload.college_id
        existing.default_assessment_id = payload.default_assessment_id
        existing.assigned_operator_id = payload.assigned_operator_id
        existing.auto_execute = payload.auto_execute
        existing.is_active = payload.is_active
        db.commit()
        db.refresh(existing)
        return _serialize_group(existing)

    if payload.assigned_operator_id:
        op = db.query(SupportOperator).filter(SupportOperator.id == payload.assigned_operator_id).first()
        if not op:
            raise HTTPException(status_code=404, detail="Assigned operator not found.")

    group = WhatsAppGroup(
        group_jid=payload.group_jid.strip(),
        group_name=payload.group_name.strip(),
        college_id=payload.college_id,
        default_assessment_id=payload.default_assessment_id,
        assigned_operator_id=payload.assigned_operator_id,
        auto_execute=payload.auto_execute,
        is_active=payload.is_active,
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


@router.patch("/groups/{group_id}", response_model=WhatsAppGroupRead)
def update_group(group_id: int, payload: WhatsAppGroupUpdate, db: Session = Depends(get_db)):
    group = db.query(WhatsAppGroup).filter(WhatsAppGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="WhatsApp group not found.")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(group, k, v)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, db: Session = Depends(get_db)):
    group = db.query(WhatsAppGroup).filter(WhatsAppGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="WhatsApp group not found.")
    db.delete(group)
    db.commit()
    return {"deleted": True, "id": group_id}
