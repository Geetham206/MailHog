"""Markdown ingestion. Files carry YAML front-matter:

    ---
    kind: doc
    title: Dashboard metrics (v1)
    source: docs/dashboard_metrics_v1.md   # optional; defaults to the path relative to KNOWLEDGE_DIR
    authority: 60
    owner: product_manager
    effective_from: 2024-03-01
    effective_to:                          # optional
    review_due_at: 2025-03-01              # optional
    ---
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID

import yaml
from sqlalchemy.orm import Session

from resolve.core.enums import KnowledgeKind
from resolve.core.logging import get_logger
from resolve.core.settings import get_settings
from resolve.knowledge.search import upsert_item

log = get_logger(__name__)

DEFAULT_AUTHORITY = {
    KnowledgeKind.business_rule: 100,
    KnowledgeKind.prd: 80,
    KnowledgeKind.doc: 60,
    KnowledgeKind.runbook: 50,
    KnowledgeKind.resolved_bug: 40,
    KnowledgeKind.feedback: 20,
}
FRONT_MATTER_KEYS = {"kind", "title", "source", "authority", "owner", "effective_from", "effective_to",
                     "review_due_at", "last_verified_at"}
NEVER_INGEST = {"GROUND_TRUTH.md"}
MARKDOWN_DIRS = ("docs", "runbooks", "resolved_bugs", "prds")


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


def parse_markdown(markdown: str, *, default_source: str) -> dict:
    text = markdown.lstrip("\ufeff")
    if not text.startswith("---"):
        raise ValueError("markdown must start with YAML front-matter (---)")
    try:
        _, fm, body = text.split("---", 2)
    except ValueError as exc:
        raise ValueError("unterminated YAML front-matter") from exc
    meta = yaml.safe_load(fm) or {}
    if not isinstance(meta, dict):
        raise ValueError("front-matter must be a mapping")
    for required in ("kind", "title"):
        if not meta.get(required):
            raise ValueError(f"front-matter is missing '{required}'")
    try:
        kind = KnowledgeKind(meta["kind"])
    except ValueError as exc:
        raise ValueError(f"unknown kind {meta['kind']!r}") from exc
    extra = {k: v for k, v in meta.items() if k not in FRONT_MATTER_KEYS}
    if meta.get("last_verified_at"):
        extra["last_verified_at"] = str(_date(meta["last_verified_at"]))
    return {
        "kind": kind,
        "title": str(meta["title"]).strip(),
        "content": body.strip(),
        "source": str(meta.get("source") or default_source),
        "authority": int(meta.get("authority") or DEFAULT_AUTHORITY[kind]),
        "owner": meta.get("owner"),
        "effective_from": _date(meta.get("effective_from")),
        "effective_to": _date(meta.get("effective_to")),
        "review_due_at": _date(meta.get("review_due_at")),
        "meta": {k: (str(v) if isinstance(v, date) else v) for k, v in extra.items()},
    }


def ingest_markdown(db: Session, markdown: str, *, default_source: str) -> UUID:
    item = parse_markdown(markdown, default_source=default_source)
    return upsert_item(db, **item)


def ingest_file(db: Session, path: Path, *, root: Path | None = None) -> UUID | None:
    if path.name in NEVER_INGEST:
        log.warning("refusing to ingest protected file", extra={"path": str(path)})
        return None
    root = root or Path(get_settings().knowledge_dir)
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = path.name
    return ingest_markdown(db, path.read_text(encoding="utf-8"), default_source=rel)


def ingest_dir(db: Session, root: Path | None = None) -> list[UUID]:
    """Ingest the standard sub-folders of the knowledge root, or every *.md under any other folder."""
    kroot = Path(get_settings().knowledge_dir)
    root = Path(root or kroot)
    if any((root / sub).is_dir() for sub in MARKDOWN_DIRS):
        paths = [p for sub in MARKDOWN_DIRS for p in sorted((root / sub).rglob("*.md"))]
        rel_root = root
    else:
        paths = sorted(root.rglob("*.md"))
        rel_root = kroot if kroot.resolve() in root.resolve().parents else root
    ids: list[UUID] = []
    for path in paths:
        item_id = ingest_file(db, path, root=rel_root)
        if item_id:
            ids.append(item_id)
            log.info("knowledge ingested", extra={"path": str(path)})
    return ids
