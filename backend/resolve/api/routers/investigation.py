"""GET /cases/{id}/investigation (Session 2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas_agent import (
    EscalationOut,
    EvidenceOut,
    FixAttemptOut,
    HypothesisOut,
    InvestigationOut,
)
from resolve.core.models import Escalation, Evidence, FixAttempt, Hypothesis, User

router = APIRouter(tags=["investigation"])


@router.get("/cases/{case_id}/investigation", response_model=InvestigationOut)
def get_investigation(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)):
    case = get_case_or_404(db, case_id, user)
    hyps = db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id)
                      .order_by(Hypothesis.created_at)).scalars().all()
    ev = db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.created_at)).scalars().all()
    fixes = db.execute(select(FixAttempt).where(FixAttempt.case_id == case.id)
                       .order_by(FixAttempt.attempt_no)).scalars().all()
    esc = db.execute(select(Escalation).where(Escalation.case_id == case.id)
                     .order_by(Escalation.created_at)).scalars().all()
    return InvestigationOut(hypotheses=[HypothesisOut.model_validate(h) for h in hyps],
                            evidence=[EvidenceOut.model_validate(e) for e in ev],
                            fix_attempts=[FixAttemptOut.model_validate(f) for f in fixes],
                            escalations=[EscalationOut.model_validate(e) for e in esc])
