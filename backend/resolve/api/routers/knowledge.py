"""GET /knowledge?kind=&q=, POST /knowledge (markdown upload → ingest job), GET /business-rules."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_db
from resolve.api.schemas import BusinessRuleOut, KnowledgeItemOut, KnowledgeUploadIn, KnowledgeUploadOut
from resolve.core import audit, jobs
from resolve.core.enums import AuthorType, KnowledgeKind
from resolve.core.models import BusinessRule, KnowledgeItem, User
from resolve.core.rbac import require

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge", response_model=list[KnowledgeItemOut])
def list_knowledge(
    kind: KnowledgeKind | None = None,
    q: str | None = None,
    as_of: date | None = None,
    k: int = Query(default=20, le=100),
    db: Session = Depends(get_db, scope="function"),
    _user: User = Depends(current_user),
) -> list[KnowledgeItemOut]:
    from resolve.knowledge.search import is_stale, search

    if q:
        hits = search(db, q, kinds=[kind] if kind else None, as_of=as_of, k=k)
        return [KnowledgeItemOut(**h.model_dump()) for h in hits]
    stmt = select(KnowledgeItem)
    if kind:
        stmt = stmt.where(KnowledgeItem.kind == kind.value)
    rows = db.execute(stmt.order_by(KnowledgeItem.authority.desc(), KnowledgeItem.title).limit(k)).scalars()
    return [
        KnowledgeItemOut(
            id=r.id, kind=r.kind, title=r.title, snippet=r.content[:300], source=r.source, authority=r.authority,
            owner=r.owner, effective_from=r.effective_from, effective_to=r.effective_to,
            review_due_at=r.review_due_at, stale=is_stale(r.review_due_at, r.effective_to), score=None,
        )
        for r in rows
    ]


@router.post("/knowledge", response_model=KnowledgeUploadOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_knowledge(
    request: Request,
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(require("knowledge.write")),
) -> KnowledgeUploadOut:
    """Accepts either multipart (`file`, a .md with YAML front-matter) or JSON {markdown, source}."""
    if file is not None:
        markdown = (await file.read()).decode("utf-8")
        source = f"upload:{file.filename}"
    else:
        try:
            body = KnowledgeUploadIn.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "expected a markdown file or JSON body") from exc
        markdown, source = body.markdown, body.source or "upload:api"
    from resolve.knowledge.ingest import parse_markdown

    try:
        parse_markdown(markdown, default_source=source)  # validate front-matter before queueing
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    job_id = jobs.enqueue(db, "ingest_knowledge", payload={"item": {"markdown": markdown, "source": source}})
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="knowledge.upload",
                 payload={"source": source, "job_id": str(job_id), "bytes": len(markdown)})
    return KnowledgeUploadOut(job_id=job_id)


@router.get("/business-rules", response_model=list[BusinessRuleOut])
def list_business_rules(
    domain: str | None = None, db: Session = Depends(get_db, scope="function"), _user: User = Depends(current_user)
) -> list[BusinessRuleOut]:
    stmt = select(BusinessRule)
    if domain:
        stmt = stmt.where(BusinessRule.domain == domain)
    return [BusinessRuleOut.model_validate(r) for r in db.execute(stmt.order_by(BusinessRule.code)).scalars()]
