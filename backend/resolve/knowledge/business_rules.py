"""Business rule registry: load knowledge/business_rules.yaml into `business_rules` and mirror each
rule as a `knowledge_items` row of kind business_rule (authority 100)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from resolve.core.enums import KnowledgeKind, Role
from resolve.core.models import BusinessRule
from resolve.core.settings import get_settings
from resolve.knowledge.search import upsert_item


def get_rule(db: Session, code: str) -> BusinessRule | None:
    return db.execute(select(BusinessRule).where(BusinessRule.code == code)).scalar_one_or_none()


def rules_for_domain(db: Session, domain: str, as_of: date | None = None) -> list[BusinessRule]:
    stmt = select(BusinessRule).where(BusinessRule.domain == domain)
    if as_of is not None:
        stmt = stmt.where(
            BusinessRule.effective_from <= as_of,
            or_(BusinessRule.effective_to.is_(None), BusinessRule.effective_to >= as_of),
        )
    return list(db.execute(stmt.order_by(BusinessRule.code)).scalars())


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def rule_knowledge_text(rule: BusinessRule) -> str:
    params = "\n".join(f"- {k}: {v}" for k, v in (rule.params or {}).items())
    return (
        f"Business rule {rule.code} (v{rule.version}, domain: {rule.domain}, owner: {rule.owner_role}, "
        f"tags: {', '.join(rule.tags or [])})\n\n{rule.statement}\n\nParameters:\n{params or '- none'}"
    )


def load_business_rules(db: Session, path: Path | None = None) -> list[str]:
    path = Path(path or Path(get_settings().knowledge_dir) / "business_rules.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    codes = []
    for raw in data.get("rules", []):
        code = raw["code"]
        Role(raw["owner_role"])  # validate
        rule = get_rule(db, code)
        if rule is None:
            rule = BusinessRule(code=code)
            db.add(rule)
        elif rule.statement != raw["statement"] or (rule.params or {}) != (raw.get("params") or {}):
            raw.setdefault("version", (rule.version or 1) + 1)
        rule.title = raw["title"]
        rule.statement = raw["statement"]
        rule.domain = raw["domain"]
        rule.params = raw.get("params") or {}
        rule.tags = list(raw.get("tags") or [])
        rule.owner_role = raw["owner_role"]
        rule.version = int(raw.get("version") or rule.version or 1)
        rule.effective_from = _date(raw.get("effective_from")) or date(2024, 1, 1)
        rule.effective_to = _date(raw.get("effective_to"))
        db.flush()
        upsert_item(
            db,
            kind=KnowledgeKind.business_rule,
            title=f"{rule.code}: {rule.title}",
            content=rule_knowledge_text(rule),
            source=f"business_rule:{rule.code}",
            authority=100,
            owner=rule.owner_role,
            effective_from=rule.effective_from,
            effective_to=rule.effective_to,
            meta={"code": rule.code, "domain": rule.domain, "tags": rule.tags, "version": rule.version},
        )
        codes.append(code)
    return codes
