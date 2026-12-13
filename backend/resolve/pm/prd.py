"""PRD model: immutable versions, deep-merge patches, markdown rendering, diff (D-8, D-12).

Content follows the frozen schema in CONTRACTS §9.2. Every change creates a **new** `prd_versions` row;
earlier rows are never updated.

Patch semantics (`new_version(..., patch)`):
- top-level keys must be §9.2 sections; dict sections merge recursively;
- list sections whose items have an identity (see `IDENTITY`) merge item-by-item: an item with a known
  identity updates that item, an unknown one is appended (ids such as FR-n / US-n / AC-n / NFR-n are
  assigned when missing), and `{"<identity>": ..., "_delete": true}` removes it;
- plain string lists (goals, edge_cases, …) are unioned (order kept);
- `{"_replace": value}` at any level replaces the value wholesale.

Agreed-decision protection: a patch may not change content locked by an `agreed` (or `contested`)
decision. Locks come from `functional_requirements[].decision_codes` and from `decisions.section`, which
names a section (`proposed_solution`) or one item (`functional_requirements/FR-3`). For a list section a
lock freezes the existing items (new items may still be added); for a text section a non-empty value is
frozen. Violations raise `AgreedDecisionViolation` listing the decision codes; the only way to change such
content is a conflict resolution / supersede with approval (decisions.supersede), after which the old
decision no longer locks anything.
"""

from __future__ import annotations

import copy
import difflib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

from jinja2 import Environment, FileSystemLoader
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from resolve.core import audit, events
from resolve.core.enums import AuthorType, DecisionStatus, PrdStatus
from resolve.core.models import Case, Decision, Prd, PrdVersion, User

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

EMPTY_CONTENT: dict[str, Any] = {
    "problem": "", "goals": [], "non_goals": [], "personas": [],
    "current_state": {"description": "", "baseline_metrics": []},
    "proposed_solution": "", "alternatives": [], "user_stories": [], "functional_requirements": [],
    "non_functional_requirements": [], "edge_cases": [], "open_questions": [], "dependencies": [], "risks": [],
    "acceptance_criteria": [], "success_metrics": [], "rollout": "", "assumptions": [],
}
SECTIONS = list(EMPTY_CONTENT)
SECTION_TITLES = {
    "problem": "Problem", "goals": "Goals", "non_goals": "Non-goals", "personas": "Users and personas",
    "current_state": "Current state and baseline", "proposed_solution": "Proposed solution",
    "alternatives": "Alternatives considered", "user_stories": "User stories",
    "functional_requirements": "Functional requirements",
    "non_functional_requirements": "Non-functional requirements", "edge_cases": "Edge cases",
    "open_questions": "Open questions", "dependencies": "Dependencies", "risks": "Risks",
    "acceptance_criteria": "Acceptance criteria", "success_metrics": "Success metrics", "rollout": "Rollout plan",
    "assumptions": "Assumptions",
}
IDENTITY = {
    "personas": "name", "alternatives": "option", "user_stories": "id", "functional_requirements": "id",
    "non_functional_requirements": "id", "acceptance_criteria": "id", "success_metrics": "name",
    "open_questions": "q", "assumptions": "text", "baseline_metrics": "name",
}
ID_PREFIX = {"user_stories": "US", "functional_requirements": "FR", "non_functional_requirements": "NFR",
             "acceptance_criteria": "AC"}
LOCKING_STATUSES = (DecisionStatus.agreed.value, DecisionStatus.contested.value)


class PrdError(ValueError):
    pass


class AgreedDecisionViolation(PrdError):
    def __init__(self, codes: list[str], details: list[str]):
        self.codes = sorted(set(codes), key=_code_num)
        self.details = details
        super().__init__(
            f"the change touches content locked by agreed decision(s) {', '.join(self.codes)}: "
            + "; ".join(details)
            + ". Agreed decisions cannot be edited: raise a conflict or propose a decision change "
              "(supersede through approval)."
        )


def _code_num(code: str) -> int:
    m = re.search(r"(\d+)$", code or "")
    return int(m.group(1)) if m else 0


# ---------------------------------------------------------------- merge
def _is_replace(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"_replace"}


def _assign_id(section: str, items: list[dict], item: dict) -> None:
    prefix = ID_PREFIX.get(section)
    if not prefix or item.get("id"):
        return
    used = [_code_num(str(i.get("id"))) for i in items if str(i.get("id") or "").startswith(prefix + "-")]
    item["id"] = f"{prefix}-{max(used, default=0) + 1}"


def _merge_list(section: str, base: list, patch: list) -> list:
    key = IDENTITY.get(section)
    out = copy.deepcopy(base)
    if key is None or not all(isinstance(p, dict) for p in patch):
        for p in patch:  # union of plain values
            if isinstance(p, dict) and p.get("_delete") is not None and set(p) <= {"value", "_delete"}:
                out = [o for o in out if o != p.get("value")]
            elif p not in out:
                out.append(p)
        return out
    for p in patch:
        p = dict(p)
        ident = p.get(key)
        idx = next((i for i, o in enumerate(out) if isinstance(o, dict) and ident is not None
                    and o.get(key) == ident), None)
        if p.pop("_delete", False):
            if idx is not None:
                out.pop(idx)
            continue
        if idx is None:
            _assign_id(section, out, p)
            out.append(p)
        else:
            out[idx] = _merge_value(section, out[idx], p)
    return out


def _merge_value(section: str, base: Any, patch: Any) -> Any:
    if _is_replace(patch):
        return copy.deepcopy(patch["_replace"])
    if isinstance(base, dict) and isinstance(patch, dict):
        out = copy.deepcopy(base)
        for k, v in patch.items():
            out[k] = _merge_value(k, out.get(k), v) if k in out else (
                copy.deepcopy(v["_replace"]) if _is_replace(v) else copy.deepcopy(v))
        return out
    if isinstance(base, list) and isinstance(patch, list):
        return _merge_list(section, base, patch)
    return copy.deepcopy(patch)


def normalize(content: dict | None) -> dict:
    out = copy.deepcopy(EMPTY_CONTENT)
    for k, v in (content or {}).items():
        if k in out:
            out[k] = v
    return out


def merge(content: dict, patch: dict) -> dict:
    unknown = [k for k in patch if k not in EMPTY_CONTENT]
    if unknown:
        raise PrdError(f"unknown PRD section(s) {unknown}; valid sections: {', '.join(SECTIONS)}")
    out = normalize(content)
    for k, v in patch.items():
        out[k] = _merge_value(k, out[k], v)
    return out


# ---------------------------------------------------------------- locks
def _item(content: dict, section: str, ident: str) -> Any:
    key = IDENTITY.get(section, "id")
    for it in content.get(section) or []:
        if isinstance(it, dict) and str(it.get(key)) == ident:
            return it
    return None


def _canon(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=str)


def locking_decisions(db: Session, prd_id: UUID) -> list[Decision]:
    return list(db.execute(select(Decision).where(Decision.prd_id == prd_id,
                                                  Decision.status.in_(LOCKING_STATUSES))).scalars())


def check_locks(old: dict, new: dict, decisions: list[Decision]) -> None:
    by_code = {d.code: d for d in decisions}
    codes: list[str] = []
    details: list[str] = []
    # (a) requirements tagged with agreed decision codes
    for fr in old.get("functional_requirements") or []:
        if not isinstance(fr, dict):
            continue
        locked = [c for c in fr.get("decision_codes") or [] if c in by_code]
        if not locked:
            continue
        cur = _item(new, "functional_requirements", str(fr.get("id")))
        if cur is None:
            codes += locked
            details.append(f"{fr.get('id')} would be removed")
            continue
        if (cur.get("text") or "").strip() != (fr.get("text") or "").strip():
            codes += locked
            details.append(f"{fr.get('id')} text would change")
        missing = [c for c in locked if c not in (cur.get("decision_codes") or [])]
        if missing:
            codes += missing
            details.append(f"{fr.get('id')} would drop decision code(s) {', '.join(missing)}")
    # (b) sections / items named by decisions.section
    for d in decisions:
        if not d.section:
            continue
        section, _, ident = d.section.strip().partition("/")
        section = section.strip()
        if section not in EMPTY_CONTENT:
            continue
        if ident:
            before = _item(old, section, ident.strip())
            if before is not None and _canon(before) != _canon(_item(new, section, ident.strip())):
                codes.append(d.code)
                details.append(f"{section}/{ident.strip()} is covered by {d.code}")
            continue
        before, after = old.get(section), new.get(section)
        if isinstance(before, list):
            key = IDENTITY.get(section)
            for it in before:
                ident_v = it.get(key) if (key and isinstance(it, dict)) else None
                still = (_item(new, section, str(ident_v)) if ident_v is not None else (it if it in after else None))
                if still is None or _canon(still) != _canon(it):
                    codes.append(d.code)
                    details.append(f"existing {section} entries are covered by {d.code}")
                    break
        elif before not in (None, "", {}, []) and _canon(before) != _canon(after):
            codes.append(d.code)
            details.append(f"section {section} is covered by {d.code}")
    if codes:
        raise AgreedDecisionViolation(codes, details)


def locked_sections(db: Session, prd_id: UUID) -> dict[str, list[str]]:
    """{section or section/item: [decision codes]} for UI banners and the 409 response."""
    out: dict[str, list[str]] = {}
    decisions = locking_decisions(db, prd_id)
    prd = db.get(Prd, prd_id)
    content = current_content(db, prd) if prd else EMPTY_CONTENT
    codes = {d.code for d in decisions}
    for fr in content.get("functional_requirements") or []:
        for c in (fr.get("decision_codes") or []) if isinstance(fr, dict) else []:
            if c in codes:
                out.setdefault(f"functional_requirements/{fr.get('id')}", []).append(c)
    for d in decisions:
        if d.section:
            out.setdefault(d.section.strip(), []).append(d.code)
    return out


# ---------------------------------------------------------------- render
@lru_cache(maxsize=1)
def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=False, trim_blocks=True,
                      lstrip_blocks=True, keep_trailing_newline=True)
    env.filters["or_dash"] = lambda v: v if v not in (None, "", []) else "—"
    return env


def decision_rows(db: Session, prd_id: UUID) -> list[dict]:
    rows = db.execute(select(Decision).where(Decision.prd_id == prd_id)).scalars().all()
    rows = sorted(rows, key=lambda d: _code_num(d.code))
    names: dict[UUID, str] = {}

    def name(uid: UUID | None) -> str | None:
        if uid is None:
            return None
        if uid not in names:
            u = db.get(User, uid)
            names[uid] = u.name if u else str(uid)
        return names[uid]

    code_of = {d.id: d.code for d in rows}
    return [{"code": d.code, "section": d.section, "statement": d.statement, "status": d.status,
             "proposed_by": name(d.proposed_by_user_id),
             "agreed_by": [name(u) for u in d.agreed_by or []],
             "agreed_at": d.agreed_at.strftime("%Y-%m-%d %H:%M UTC") if d.agreed_at else None,
             "supersedes": code_of.get(d.supersedes_id), "superseded_by": code_of.get(d.superseded_by_id)}
            for d in rows]


def render_markdown(db: Session, prd: Prd, version: int, content: dict, change_reason: str | None) -> str:
    case = db.get(Case, prd.case_id)
    decisions = decision_rows(db, prd.id)
    return _env().get_template("prd.md.j2").render(
        prd=prd, version=version, c=normalize(content), titles=SECTION_TITLES, change_reason=change_reason,
        case_label=f"CASE-{case.number}" if case else None, decisions=decisions,
        contested=[d for d in decisions if d["status"] == DecisionStatus.contested.value],
    )


# ---------------------------------------------------------------- versions
def _lock_prd(db: Session, prd_id: UUID) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(7003, hashtext(:k))"), {"k": str(prd_id)})


def get_version(db: Session, prd_id: UUID, version: int) -> PrdVersion | None:
    return db.execute(select(PrdVersion).where(PrdVersion.prd_id == prd_id, PrdVersion.version == version)
                      ).scalar_one_or_none()


def current_content(db: Session, prd: Prd) -> dict:
    v = get_version(db, prd.id, prd.current_version)
    return normalize(v.content if v else None)


def prd_for_case(db: Session, case_id: UUID) -> Prd | None:
    return db.execute(select(Prd).where(Prd.case_id == case_id, Prd.status != PrdStatus.superseded.value)
                      .order_by(Prd.created_at.desc()).limit(1)).scalar_one_or_none()


def _publish(db: Session, prd: Prd, change: str, **extra) -> None:
    events.publish(db, prd.case_id, "prd.updated", {"prd_id": str(prd.id), "version": prd.current_version,
                                                    "status": prd.status, "change": change, **extra})


def create_prd(db: Session, case_id: UUID, title: str, *, author_type: str = AuthorType.agent.value,
               author_id: UUID | None = None) -> Prd:
    """Version 1 with the empty §9.2 schema. Returns the case's existing active PRD if there is one."""
    existing = prd_for_case(db, case_id)
    if existing is not None:
        return existing
    prd = Prd(case_id=case_id, title=title[:300], current_version=1, status=PrdStatus.draft.value)
    db.add(prd)
    db.flush()
    content = copy.deepcopy(EMPTY_CONTENT)
    db.add(PrdVersion(prd_id=prd.id, version=1, content=content,
                      markdown=render_markdown(db, prd, 1, content, "PRD created"), change_reason="PRD created",
                      author_type=author_type, author_id=author_id))
    db.flush()
    audit.record(db, actor_type=author_type, actor_id=author_id, action="prd.created", case_id=case_id,
                 payload={"prd_id": str(prd.id), "title": prd.title})
    _publish(db, prd, "created")
    return prd


def new_version(db: Session, prd_id: UUID, patch: dict, change_reason: str, author: User | None = None, *,
                author_type: str | None = None, allow_codes: set[str] | None = None) -> PrdVersion:
    """Deep-merge `patch` into the current content as a new immutable version (see module doc).

    `allow_codes` is used only by conflict resolution: the decision that was just agreed through the
    approved resolution may reshape the content it covers in the same step."""
    _lock_prd(db, prd_id)
    # Re-read after the lock: the caller's session may hold this row from before another writer committed,
    # and a stale current_version would collide on (prd_id, version) (TF-7). Flush first so the caller's own
    # pending changes (e.g. approved_version) are kept, not overwritten by the re-read.
    db.flush()
    prd = db.get(Prd, prd_id, populate_existing=True)
    if prd is None:
        raise PrdError("PRD not found")
    if prd.status == PrdStatus.superseded.value:
        raise PrdError("this PRD is superseded; edit the current PRD instead")
    if not isinstance(patch, dict) or not patch:
        raise PrdError("patch must be a non-empty object of section updates")
    old = current_content(db, prd)
    new = merge(old, patch)
    check_locks(old, new, [d for d in locking_decisions(db, prd.id) if d.code not in (allow_codes or set())])
    if _canon(new) == _canon(old):
        raise PrdError("the patch does not change the PRD")
    a_type = author_type or (AuthorType.user.value if author is not None else AuthorType.agent.value)
    version = prd.current_version + 1
    row = PrdVersion(prd_id=prd.id, version=version, content=new,
                     markdown=render_markdown(db, prd, version, new, change_reason), change_reason=change_reason,
                     author_type=a_type, author_id=author.id if author else None)
    db.add(row)
    prd.current_version = version
    if prd.status in (PrdStatus.approved.value, PrdStatus.in_review.value):
        prd.status = PrdStatus.draft.value  # a changed PRD needs a fresh approval; approved_version stays
    db.flush()
    changed = [k for k in SECTIONS if _canon(old.get(k)) != _canon(new.get(k))]
    audit.record(db, actor_type=a_type, actor_id=author.id if author else None, action="prd.version_created",
                 case_id=prd.case_id, payload={"prd_id": str(prd.id), "version": version,
                                               "change_reason": change_reason, "sections": changed})
    _publish(db, prd, "version_created", sections=changed)
    return row


def rerender_current(db: Session, prd: Prd, change_reason: str, *, author_type: str = AuthorType.system.value,
                     author_id: UUID | None = None) -> PrdVersion:
    """New version with unchanged content (e.g. the decision log or a contested banner changed)."""
    _lock_prd(db, prd.id)
    db.flush()
    db.refresh(prd)   # see new_version (TF-7)
    content = current_content(db, prd)
    version = prd.current_version + 1
    row = PrdVersion(prd_id=prd.id, version=version, content=content,
                     markdown=render_markdown(db, prd, version, content, change_reason), change_reason=change_reason,
                     author_type=author_type, author_id=author_id)
    db.add(row)
    prd.current_version = version
    db.flush()
    audit.record(db, actor_type=author_type, actor_id=author_id, action="prd.version_created", case_id=prd.case_id,
                 payload={"prd_id": str(prd.id), "version": version, "change_reason": change_reason,
                          "sections": []})
    _publish(db, prd, "version_created", sections=[])
    return row


# ---------------------------------------------------------------- diff
def _section_diff(section: str, a: Any, b: Any) -> dict:
    if _canon(a) == _canon(b):
        return {"section": section, "change": "unchanged"}
    if a in (None, "", [], {}) or (isinstance(a, dict) and not any(a.values())):
        change = "added"
    elif b in (None, "", [], {}) or (isinstance(b, dict) and not any(b.values())):
        change = "removed"
    else:
        change = "changed"
    out: dict[str, Any] = {"section": section, "change": change}
    key = IDENTITY.get(section)
    if isinstance(a, list) and isinstance(b, list):
        def ident(it):
            return str(it.get(key)) if key and isinstance(it, dict) else _canon(it)

        amap = {ident(i): i for i in a}
        bmap = {ident(i): i for i in b}
        out["items"] = (
            [{"item": k, "change": "added", "to": bmap[k]} for k in bmap if k not in amap]
            + [{"item": k, "change": "removed", "from": amap[k]} for k in amap if k not in bmap]
            + [{"item": k, "change": "changed", "from": amap[k], "to": bmap[k]}
               for k in amap if k in bmap and _canon(amap[k]) != _canon(bmap[k])]
        )
    else:
        out["from"], out["to"] = a, b
    return out


def diff(db: Session, prd_id: UUID, from_v: int, to_v: int) -> dict:
    a, b = get_version(db, prd_id, from_v), get_version(db, prd_id, to_v)
    if a is None or b is None:
        raise PrdError(f"version {from_v if a is None else to_v} not found")
    ca, cb = normalize(a.content), normalize(b.content)
    sections = [_section_diff(s, ca.get(s), cb.get(s)) for s in SECTIONS]
    unified = "".join(difflib.unified_diff(a.markdown.splitlines(keepends=True), b.markdown.splitlines(keepends=True),
                                           fromfile=f"v{from_v}", tofile=f"v{to_v}"))
    return {"prd_id": str(prd_id), "from": from_v, "to": to_v,
            "changed_sections": [s["section"] for s in sections if s["change"] != "unchanged"],
            "sections": [s for s in sections if s["change"] != "unchanged"], "markdown_diff": unified}
