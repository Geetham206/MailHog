"""POST /feedback (Session 3, F-6): thumbs up/down and corrections. Classification corrections become
few-shot examples ("Lessons from past corrections"); down-votes are surfaced in metrics (S4)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from resolve.api.deps import get_case_or_404, get_db
from resolve.core.enums import FeedbackVerdict
from resolve.core.models import User
from resolve.core.rbac import require
from resolve.knowledge.feedback_examples import FeedbackError, store_feedback

router = APIRouter(tags=["feedback"])


class FeedbackIn(BaseModel):
    case_id: UUID | None = None
    target_type: str
    target_id: UUID | None = None
    verdict: FeedbackVerdict
    correction: str | None = None


@router.post("/feedback", status_code=status.HTTP_201_CREATED)
def give_feedback(body: FeedbackIn, db: Session = Depends(get_db, scope="function"),
                  user: User = Depends(require("feedback.give"))) -> dict:
    if body.case_id:
        get_case_or_404(db, body.case_id, user)
    try:
        fb = store_feedback(db, user=user, target_type=body.target_type, verdict=body.verdict.value,
                            case_id=body.case_id, target_id=body.target_id, correction=body.correction)
    except FeedbackError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"id": str(fb.id), "target_type": fb.target_type, "verdict": fb.verdict}
