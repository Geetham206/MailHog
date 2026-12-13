"""GET /approvals?status=&mine=true, POST /approvals/{id}/decision."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_db
from resolve.api.schemas import ApprovalOut, DecisionIn, DecisionOut
from resolve.core import approvals as approvals_core
from resolve.core.enums import Role
from resolve.core.models import Approval, Case, User
from resolve.core.rbac import can_view_case, has_perm, require

router = APIRouter(tags=["approvals"])


@router.get("/approvals", response_model=list[ApprovalOut])
def list_approvals(
    status_: str | None = Query(default=None, alias="status"),
    mine: bool = False,
    case_id: UUID | None = None,
    limit: int = Query(default=200, le=1000),
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(current_user),
) -> list[ApprovalOut]:
    stmt = select(Approval)
    if status_:
        stmt = stmt.where(Approval.status == status_)
    if case_id:
        stmt = stmt.where(Approval.case_id == case_id)
    if mine and user.role != Role.admin.value:
        stmt = stmt.where(Approval.required_role == user.role)
    rows = db.execute(stmt.order_by(Approval.created_at.desc()).limit(limit)).scalars().all()
    if not (mine or has_perm(user, "case.read.all")):
        visible: dict[UUID, bool] = {}
        out = []
        for r in rows:
            if r.case_id not in visible:
                visible[r.case_id] = can_view_case(user, db.get(Case, r.case_id))
            if visible[r.case_id]:
                out.append(r)
        rows = out
    return [ApprovalOut.model_validate(r) for r in rows]


@router.post("/approvals/{approval_id}/decision", response_model=DecisionOut)
def decide(
    approval_id: UUID,
    body: DecisionIn,
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(require("approval.decide")),
) -> DecisionOut:
    try:
        approvals_core.decide(db, approval_id, user, body.decision, body.comment)
    except approvals_core.ApprovalForbidden as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except approvals_core.ApprovalError as exc:
        code = status.HTTP_404_NOT_FOUND if "not found" in str(exc) else status.HTTP_409_CONFLICT
        raise HTTPException(code, str(exc)) from exc
    row = db.get(Approval, approval_id)
    return DecisionOut(approval=ApprovalOut.model_validate(row),
                       group_outcome=approvals_core.group_outcome(db, row.group_id))
