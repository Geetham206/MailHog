"""Ownership endpoints (Session 3): GET /cases/{id}/follow-ups, GET /cases/{id}/validations,
POST /cases/{id}/confirm-resolution {resolved, comment} (requester; false reopens, true passes and closes)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.core.enums import AuthorType, CaseStatus, Role
from resolve.core.models import FollowUp, User, Validation
from resolve.ownership import followups, validation

router = APIRouter(tags=["ownership"])


class ConfirmIn(BaseModel):
    resolved: bool
    comment: str | None = None


@router.get("/cases/{case_id}/follow-ups")
def list_follow_ups(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(select(FollowUp).where(FollowUp.case_id == case.id).order_by(FollowUp.created_at)).scalars()
    return [followups.follow_up_dict(db, f) for f in rows]


@router.get("/cases/{case_id}/validations")
def list_validations(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(select(Validation).where(Validation.case_id == case.id).order_by(Validation.created_at)).scalars()
    return [{"id": str(v.id), "kind": v.kind, "result": v.result, "details": v.details,
             "created_at": v.created_at.isoformat() if v.created_at else None} for v in rows]


@router.post("/cases/{case_id}/confirm-resolution")
def confirm_resolution(case_id: UUID, body: ConfirmIn, db: Session = Depends(get_db, scope="function"),
                       user: User = Depends(current_user)) -> dict:
    case = get_case_or_404(db, case_id, user)
    if user.id != case.requester_id and user.role != Role.admin.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the requester can confirm the resolution")
    if case.status in (CaseStatus.new.value, CaseStatus.gathering.value):
        raise HTTPException(status.HTTP_409_CONFLICT, f"nothing to confirm while the case is {case.status}")
    return validation.record_confirmation(db, case, resolved=body.resolved, comment=body.comment, user_id=user.id,
                                          actor_type=AuthorType.user.value)
