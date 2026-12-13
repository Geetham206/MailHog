"""Job handler `ingest_knowledge` — payload {path} (file or directory under KNOWLEDGE_DIR)
or {item: {markdown, source}}."""

from __future__ import annotations

from pathlib import Path

from resolve.core import audit
from resolve.core.enums import AuthorType
from resolve.core.jobs import JobContext, NonRetryableJobError, job_handler
from resolve.core.settings import get_settings
from resolve.knowledge.business_rules import load_business_rules
from resolve.knowledge.ingest import ingest_dir, ingest_file, ingest_markdown


@job_handler("ingest_knowledge")
def ingest_knowledge(ctx: JobContext) -> None:
    payload = ctx.job.payload or {}
    root = Path(get_settings().knowledge_dir).resolve()
    with ctx.session() as db:
        if "item" in payload:
            item = payload["item"] or {}
            try:
                item_id = ingest_markdown(db, item["markdown"], default_source=item.get("source") or "upload:api")
            except (KeyError, ValueError) as exc:
                raise NonRetryableJobError(f"invalid knowledge item: {exc}") from exc
            ids = [str(item_id)]
        elif "path" in payload:
            target = (root / payload["path"]).resolve()
            if root not in target.parents and target != root:
                raise NonRetryableJobError("path must be inside KNOWLEDGE_DIR")
            if target.is_dir():
                ids = [str(i) for i in ingest_dir(db, target)]
                if (target / "business_rules.yaml").exists():
                    load_business_rules(db, target / "business_rules.yaml")
            elif target.name == "business_rules.yaml":
                ids = load_business_rules(db, target)
            else:
                item_id = ingest_file(db, target, root=root)
                ids = [str(item_id)] if item_id else []
        else:
            raise NonRetryableJobError("payload needs 'path' or 'item'")
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="knowledge.ingested",
                     payload={"job_id": str(ctx.job.id), "items": ids[:100], "count": len(ids)})
