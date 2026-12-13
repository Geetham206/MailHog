"""PRD endpoints (Session 3, CONTRACTS §11).

GET  /cases/{id}/prd                      current PRD: content, markdown, decisions, locked sections, conflicts
GET  /prds/{id}/versions[/{v}]            immutable version history
GET  /prds/{id}/diff?from=&to=            section-level structured diff + unified markdown diff
PATCH /prds/{id}/sections/{section}       PM edit (prd.edit) → new version through pm.prd.new_version; content
                                          locked by an agreed decision → 409 with the decision codes; an edit by
                                          someone who did not agree a decision is checked with conflicts.detect
                                          and a contradiction raises a conflict instead of editing (409)
GET/POST /prds/{id}/comments              section comments on a version (prd_comments)
GET  /prds/{id}/decisions, /prds/{id}/conflicts
POST /conflicts/{id}/resolve              conflict.resolve permission
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.core import audit
from resolve.core.enums import AuthorType, DecisionStatus
from resolve.core.models import Conflict, Decision, Prd, PrdVersion, User
from resolve.core.rbac import require
from resolve.ownership.models import PrdComment
from resolve.pm import conflicts, decisions
from resolve.pm import prd as prdmod

router = APIRouter(tags=["prd"])


class SectionPatchIn(BaseModel):
    value: Any = Field(description="The new value of the section (replaces it), following CONTRACTS §9.2.")
    change_reason: str


class CommentIn(BaseModel):
    section: str
    body: str
    version: int | None = None


class ResolveConflictIn(BaseModel):
    option: str
    rationale: str
    new_statement: str | None = None


def _prd_or_404(db: Session, prd_id: UUID, user: User) -> Prd:
    p = db.get(Prd, prd_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "PRD not found")
    get_case_or_404(db, p.case_id, user)
    return p


def _version_out(v: PrdVersion, *, full: bool = True) -> dict:
    out = {"id": str(v.id), "prd_id": str(v.prd_id), "version": v.version, "change_reason": v.change_reason,
           "author_type": v.author_type, "author_id": str(v.author_id) if v.author_id else None,
           "created_at": v.created_at.isoformat() if v.created_at else None}
    if full:
        out.update({"content": prdmod.normalize(v.content), "markdown": v.markdown})
    return out


def prd_out(db: Session, p: Prd) -> dict:
    v = prdmod.get_version(db, p.id, p.current_version)
    open_conflicts = db.execute(select(Conflict).where(Conflict.prd_id == p.id).order_by(Conflict.created_at)).scalars()
    return {"id": str(p.id), "case_id": str(p.case_id), "title": p.title, "status": p.status,
            "current_version": p.current_version, "approved_version": p.approved_version,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "version": _version_out(v) if v else None,
            "decisions": [decisions.decision_dict(db, d) for d in _decisions(db, p.id)],
            "locked_sections": prdmod.locked_sections(db, p.id),
            "conflicts": [conflicts.conflict_dict(db, c) for c in open_conflicts]}


def _decisions(db: Session, prd_id: UUID) -> list[Decision]:
    rows = db.execute(select(Decision).where(Decision.prd_id == prd_id)).scalars().all()
    return sorted(rows, key=lambda d: prdmod._code_num(d.code))


@router.get("/cases/{case_id}/prd")
def get_case_prd(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> dict:
    case = get_case_or_404(db, case_id, user)
    p = prdmod.prd_for_case(db, case.id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this case has no PRD")
    return prd_out(db, p)


@router.get("/prds/{prd_id}/versions")
def list_versions(prd_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    p = _prd_or_404(db, prd_id, user)
    rows = db.execute(select(PrdVersion).where(PrdVersion.prd_id == p.id).order_by(PrdVersion.version)).scalars()
    return [_version_out(v, full=False) for v in rows]


@router.get("/prds/{prd_id}/versions/{version}")
def get_version(prd_id: UUID, version: int, db: Session = Depends(get_db, scope="function"),
                user: User = Depends(current_user)) -> dict:
    p = _prd_or_404(db, prd_id, user)
    v = prdmod.get_version(db, p.id, version)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "version not found")
    return _version_out(v)


@router.get("/prds/{prd_id}/diff")
def diff(prd_id: UUID, from_: int = Query(alias="from"), to: int = Query(), db: Session = Depends(get_db, scope="function"),
         user: User = Depends(current_user)) -> dict:
    p = _prd_or_404(db, prd_id, user)
    try:
        return prdmod.diff(db, p.id, from_, to)
    except prdmod.PrdError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.patch("/prds/{prd_id}/sections/{section}")
def patch_section(prd_id: UUID, section: str, body: SectionPatchIn, db: Session = Depends(get_db, scope="function"),
                  user: User = Depends(require("prd.edit"))):
    p = _prd_or_404(db, prd_id, user)
    if section not in prdmod.EMPTY_CONTENT:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"unknown section {section!r}; valid: {', '.join(prdmod.SECTIONS)}")
    patch = {section: {"_replace": body.value}}
    # Fail fast on decision locks (same protection as the agent path), before any LLM call.
    old = prdmod.current_content(db, p)
    try:
        prdmod.check_locks(old, prdmod.merge(old, patch), prdmod.locking_decisions(db, p.id))
    except prdmod.AgreedDecisionViolation as exc:
        audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="prd.edit_refused",
                     case_id=p.case_id, payload={"prd_id": str(p.id), "section": section, "codes": exc.codes})
        return JSONResponse(status_code=status.HTTP_409_CONFLICT,
                            content={"detail": str(exc), "decision_codes": exc.codes, "locked": exc.details})
    # Edits by someone who did not agree the decisions are checked for contradictions (S-4).
    others = [d for d in prdmod.locking_decisions(db, p.id) + list(db.execute(select(Decision).where(
        Decision.prd_id == p.id, Decision.status == DecisionStatus.proposed.value)).scalars())
              if user.id not in (d.agreed_by or [])]
    if others:
        statement = f"PRD section {section} set to: {json.dumps(body.value, ensure_ascii=False, default=str)[:3000]}"
        try:
            results = conflicts.detect(db, p.id, statement, user.id)
        except conflicts.ConflictError as exc:
            results = []
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="conflict.check_skipped",
                         case_id=p.case_id, payload={"prd_id": str(p.id), "section": section, "error": str(exc)[:300]})
        other_ids = {str(d.id) for d in others}
        hits = [r for r in results if r["contradiction"] and r["decision_id"] in other_ids]
        if hits:
            raised = []
            for r in hits:
                c = conflicts.raise_conflict(db, prd_id=p.id, decision_id=UUID(r["decision_id"]), statement=statement,
                                             raised_by_user_id=user.id, explanation=r["explanation"],
                                             knowledge=r.get("knowledge"), actor_type=AuthorType.user.value)
                raised.append(conflicts.conflict_dict(db, c))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=json.loads(json.dumps({
                "detail": "the edit contradicts PRD decision(s); a conflict was raised instead of editing",
                "decision_codes": [r["code"] for r in hits], "conflicts": raised}, default=str)))
    try:
        v = prdmod.new_version(db, p.id, patch, body.change_reason, user)
    except prdmod.AgreedDecisionViolation as exc:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT,
                            content={"detail": str(exc), "decision_codes": exc.codes, "locked": exc.details})
    except prdmod.PrdError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"prd": prd_out(db, p), "version": _version_out(v, full=False)}


@router.get("/prds/{prd_id}/decisions")
def list_decisions(prd_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    p = _prd_or_404(db, prd_id, user)
    return [decisions.decision_dict(db, d) for d in _decisions(db, p.id)]


@router.get("/prds/{prd_id}/conflicts")
def list_conflicts(prd_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    p = _prd_or_404(db, prd_id, user)
    rows = db.execute(select(Conflict).where(Conflict.prd_id == p.id).order_by(Conflict.created_at)).scalars()
    return [conflicts.conflict_dict(db, c) for c in rows]


@router.post("/conflicts/{conflict_id}/resolve")
def resolve_conflict(conflict_id: UUID, body: ResolveConflictIn, db: Session = Depends(get_db, scope="function"),
                     user: User = Depends(require("conflict.resolve"))) -> dict:
    c = db.get(Conflict, conflict_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conflict not found")
    _prd_or_404(db, c.prd_id, user)
    try:
        return conflicts.resolve(db, c.id, body.option, body.rationale, user, new_statement=body.new_statement)
    except conflicts.ConflictPermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except (conflicts.ConflictError, decisions.DecisionError, prdmod.PrdError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/prds/{prd_id}/comments")
def list_comments(prd_id: UUID, version: int | None = None, db: Session = Depends(get_db, scope="function"),
                  user: User = Depends(current_user)) -> list[dict]:
    p = _prd_or_404(db, prd_id, user)
    q = select(PrdComment).where(PrdComment.prd_id == p.id)
    if version is not None:
        q = q.where(PrdComment.version == version)
    rows = db.execute(q.order_by(PrdComment.created_at)).scalars()
    return [{"id": str(c.id), "version": c.version, "section": c.section, "user_id": str(c.user_id),
             "body": c.body, "created_at": c.created_at.isoformat() if c.created_at else None} for c in rows]


@router.post("/prds/{prd_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(prd_id: UUID, body: CommentIn, db: Session = Depends(get_db, scope="function"),
                user: User = Depends(current_user)) -> dict:
    p = _prd_or_404(db, prd_id, user)
    if body.section not in prdmod.EMPTY_CONTENT and body.section != "decision_log":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"unknown section {body.section!r}")
    c = PrdComment(prd_id=p.id, version=body.version or p.current_version, section=body.section, user_id=user.id,
                   body=body.body.strip())
    db.add(c)
    db.flush()
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="prd.commented", case_id=p.case_id,
                 payload={"prd_id": str(p.id), "version": c.version, "section": c.section, "body": c.body[:500]})
    from resolve.core import events

    events.publish(db, p.case_id, "prd.updated", {"prd_id": str(p.id), "change": "commented", "section": c.section})
    return {"id": str(c.id), "version": c.version, "section": c.section}
