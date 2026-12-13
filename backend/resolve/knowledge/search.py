"""Hybrid knowledge search (CONTRACTS §5.1): 0.6 * cosine (pgvector) + 0.4 * ts_rank (full text).

- `as_of` excludes items whose effective window [effective_from, effective_to] does not contain it.
- `stale` = review_due_at < today OR effective_to < today. Stale items are still returned (flagged),
  so the agent can surface outdated/conflicting sources instead of silently dropping them.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from resolve.core.enums import KnowledgeKind
from resolve.core.models import KnowledgeItem
from resolve.knowledge.embed import embed

W_VECTOR = 0.6
W_TEXT = 0.4


class KnowledgeHit(BaseModel):
    id: UUID
    kind: str
    title: str
    snippet: str
    source: str
    authority: int
    effective_from: date | None = None
    effective_to: date | None = None
    stale: bool
    score: float
    owner: str | None = None
    review_due_at: date | None = None


def is_stale(review_due_at: date | None, effective_to: date | None, today: date | None = None) -> bool:
    today = today or date.today()
    return bool((review_due_at and review_due_at < today) or (effective_to and effective_to < today))


def _vec_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


_SQL = """
WITH q AS (
    SELECT CAST(:emb AS vector) AS e, websearch_to_tsquery('english', :q) AS tq
)
SELECT k.id, k.kind, k.title, k.source, k.authority, k.owner, k.effective_from, k.effective_to,
       k.review_due_at,
       ts_headline('english', k.content, q.tq,
                   'MaxWords=45, MinWords=15, MaxFragments=2, FragmentDelimiter=" … "') AS snippet,
       left(k.content, 300) AS head,
       COALESCE(1 - (k.embedding <=> q.e), 0) AS cos,
       ts_rank(k.tsv, q.tq, 32) AS tr
FROM knowledge_items k, q
WHERE (CAST(:kinds AS text[]) IS NULL OR k.kind = ANY(CAST(:kinds AS text[])))
  AND (CAST(:as_of AS date) IS NULL OR (k.effective_from <= CAST(:as_of AS date)
       AND (k.effective_to IS NULL OR k.effective_to >= CAST(:as_of AS date))))
ORDER BY (:wv * COALESCE(1 - (k.embedding <=> q.e), 0) + :wt * ts_rank(k.tsv, q.tq, 32)) DESC
LIMIT :k
"""


def search(
    db: Session,
    query: str,
    *,
    kinds: list[KnowledgeKind] | None = None,
    as_of: date | None = None,
    k: int = 8,
) -> list[KnowledgeHit]:
    query = (query or "").strip()
    if not query:
        return []
    vec = embed([query])[0]
    rows = db.execute(
        text(_SQL),
        {
            "emb": _vec_literal(vec),
            "q": query,
            "kinds": [str(KnowledgeKind(x)) for x in kinds] if kinds else None,
            "as_of": as_of,
            "wv": W_VECTOR,
            "wt": W_TEXT,
            "k": int(k),
        },
    ).mappings()
    today = date.today()
    hits = []
    for r in rows:
        snippet = r["snippet"] if r["tr"] and r["tr"] > 0 else r["head"]
        hits.append(
            KnowledgeHit(
                id=r["id"],
                kind=r["kind"],
                title=r["title"],
                snippet=(snippet or "").replace("\n", " ").strip(),
                source=r["source"],
                authority=r["authority"],
                effective_from=r["effective_from"],
                effective_to=r["effective_to"],
                stale=is_stale(r["review_due_at"], r["effective_to"], today),
                score=round(W_VECTOR * float(r["cos"]) + W_TEXT * float(r["tr"]), 6),
                owner=r["owner"],
                review_due_at=r["review_due_at"],
            )
        )
    return hits


def _embedding_text(title: str, content: str) -> str:
    return f"{title}\n\n{content}"[:4000]


def upsert_item(
    db: Session,
    *,
    kind: KnowledgeKind | str,
    title: str,
    content: str,
    source: str,
    authority: int,
    owner: str | None,
    effective_from: date | None,
    effective_to: date | None = None,
    meta: dict | None = None,
    review_due_at: date | None = None,
) -> UUID:
    """Embed and store a knowledge item. `source` is the identity: same source → update in place."""
    kind = KnowledgeKind(kind)
    meta = dict(meta or {})
    vector = embed([_embedding_text(title, content)])[0]
    last_verified = meta.pop("last_verified_at", None)
    item = db.execute(select(KnowledgeItem).where(KnowledgeItem.source == source)).scalar_one_or_none()
    if item is None:
        item = KnowledgeItem(source=source)
        db.add(item)
    item.kind = kind.value
    item.title = title
    item.content = content
    item.authority = int(authority)
    item.owner = owner
    item.effective_from = effective_from or date.today()
    item.effective_to = effective_to
    item.review_due_at = review_due_at
    item.last_verified_at = _as_date(last_verified) or date.today()
    item.embedding = vector
    item.meta = meta
    db.flush()
    return item.id


def _as_date(v) -> date | None:
    if v is None or isinstance(v, date):
        return v
    return date.fromisoformat(str(v))
