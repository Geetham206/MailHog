"""GET /cases/{id}/understanding (Session 2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas_agent import AssumptionOut, FactOut, QuestionOut, UnderstandingOut
from resolve.core.models import Assumption, Fact, OpenQuestion, User

router = APIRouter(tags=["understanding"])


@router.get("/cases/{case_id}/understanding", response_model=UnderstandingOut)
def get_understanding(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)):
    case = get_case_or_404(db, case_id, user)
    facts = db.execute(select(Fact).where(Fact.case_id == case.id).order_by(Fact.created_at)).scalars().all()
    qs = db.execute(select(OpenQuestion).where(OpenQuestion.case_id == case.id)
                    .order_by(OpenQuestion.created_at)).scalars().all()
    asm = db.execute(select(Assumption).where(Assumption.case_id == case.id)
                     .order_by(Assumption.created_at)).scalars().all()
    return UnderstandingOut(facts=[FactOut.model_validate(f) for f in facts],
                            open_questions=[QuestionOut.model_validate(q) for q in qs],
                            assumptions=[AssumptionOut.model_validate(a) for a in asm],
                            sufficiency_score=case.sufficiency_score)
