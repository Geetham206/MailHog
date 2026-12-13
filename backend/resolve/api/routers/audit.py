"""GET /cases/{id}/audit, GET /audit/verify."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas import AuditEventOut, AuditVerifyOut
from resolve.core import audit as audit_core
from resolve.core.models import AuditEvent, User
from resolve.core.rbac import require

router = APIRouter(tags=["audit"])


@router.get("/cases/{case_id}/audit", response_model=list[AuditEventOut])
def case_audit(
    case_id: UUID,
    limit: int = Query(default=1000, le=5000),
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(current_user),
) -> list[AuditEventOut]:
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(
        select(AuditEvent).where(AuditEvent.case_id == case.id).order_by(AuditEvent.id.asc()).limit(limit)
    ).scalars()
    return [AuditEventOut.model_validate(r) for r in rows]


@router.get("/audit/verify", response_model=AuditVerifyOut)
def verify(db: Session = Depends(get_db, scope="function"), _user: User = Depends(require("audit.verify"))) -> AuditVerifyOut:
    ok, bad = audit_core.verify_chain(db)
    count = db.execute(select(func.count()).select_from(AuditEvent)).scalar_one()
    return AuditVerifyOut(ok=ok, first_bad_id=bad, count=count)
