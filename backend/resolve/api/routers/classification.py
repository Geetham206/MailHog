"""GET /cases/{id}/classifications; POST /cases/{id}/classifications/override (Session 2).

An override writes a new classification version (created_by=user), a `feedback` row (target
classification, verdict correction) for later learning, and enqueues an agent turn so the agent adapts.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas_agent import ClassificationOut, OverrideIn
from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType, CaseType, FeedbackVerdict
from resolve.core.models import Classification, Feedback, Message, User
from resolve.core.rbac import require

router = APIRouter(tags=["classification"])


@router.get("/cases/{case_id}/classifications", response_model=list[ClassificationOut])
def list_classifications(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)):
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(select(Classification).where(Classification.case_id == case.id)
                      .order_by(Classification.version)).scalars().all()
    return [ClassificationOut.model_validate(r) for r in rows]


@router.post("/cases/{case_id}/classifications/override", response_model=ClassificationOut,
             status_code=status.HTTP_201_CREATED)
def override_classification(case_id: UUID, body: OverrideIn, db: Session = Depends(get_db, scope="function"),
                            user: User = Depends(require("classification.override"))):
    case = get_case_or_404(db, case_id, user)
    prev = db.execute(select(Classification).where(Classification.case_id == case.id)
                      .order_by(Classification.version.desc()).limit(1)).scalar_one_or_none()
    version = (db.execute(select(func.max(Classification.version)).where(Classification.case_id == case.id))
               .scalar() or 0) + 1
    row = Classification(case_id=case.id, version=version, label=body.label, confidence=1.0,
                         rationale=f"Human override by {user.name} ({user.role}): {body.reason}", evidence_ids=[],
                         alternatives=[], created_by="user", created_by_user_id=user.id)
    db.add(row)
    case.type = CaseType(body.label).value
    db.flush()
    fb = Feedback(case_id=case.id, target_type="classification", target_id=row.id,
                  verdict=FeedbackVerdict.correction.value,
                  correction=f"{prev.label if prev else 'undetermined'} → {body.label}: {body.reason}", user_id=user.id)
    db.add(fb)
    msg = Message(case_id=case.id, author_type=AuthorType.system.value, author_id=None,
                  body=f"{user.name} reclassified this case as {body.label}: {body.reason}",
                  meta={"kind": "classification_override", "version": version})
    db.add(msg)
    db.flush()
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="classification.overridden",
                 case_id=case.id, payload={"version": version, "label": body.label, "previous_label":
                                           prev.label if prev else None, "reason": body.reason,
                                           "feedback_id": str(fb.id)})
    events.publish(db, case.id, "classification.updated", {"version": version, "label": body.label,
                                                           "created_by": "user", "previous_label":
                                                           prev.label if prev else None})
    events.publish(db, case.id, "message.created", {"id": str(msg.id), "author_type": msg.author_type,
                                                    "body": msg.body})
    jobs.enqueue(db, "agent_turn", case_id=case.id,
                 payload={"trigger": "classification_override", "label": body.label, "reason": body.reason,
                          "acting_user_id": str(user.id), "version": version},
                 idempotency_key=f"override:{row.id}")
    return ClassificationOut.model_validate(row)
