"""Code investigation tools over a read-only clone of the CollectPro repository (C-4, C-5)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.agent.tools.observability import _evidence
from resolve.core.enums import EvidenceKind, ToolTier
from resolve.integrations.code_repo import PathOutsideRepo


def _repo(ctx: ToolContext):
    if ctx.adapters.code_repo is None:
        raise ToolError("code repository adapter is not configured")
    return ctx.adapters.code_repo


class SearchCodeIn(BaseModel):
    pattern: str = Field(description="Regex (ripgrep syntax), e.g. 'def collected_for_day|DATE\\('.")
    path_glob: str | None = Field(description="Optional glob, e.g. 'collectpro/services/*.py'.")
    max_hits: int = Field(ge=1, le=200, description="Default 50.")


@tool(name="search_code", tier=ToolTier.read, input_model=SearchCodeIn,
      description="Search the CollectPro source (main branch) with ripgrep.")
def search_code(ctx: ToolContext, inp: SearchCodeIn) -> ToolResult:
    hits = _repo(ctx).search(inp.pattern, path_glob=inp.path_glob, max_hits=inp.max_hits)
    ev = _evidence(ctx, EvidenceKind.code, f"Code search /{inp.pattern[:80]}/: {len(hits)} hits in "
                   + ", ".join(sorted({h['path'] for h in hits})[:6]), {"pattern": inp.pattern, "hits": hits})
    return ToolResult(content={"hits": hits, "evidence_id": str(ev.id)}, evidence_id=ev.id)


class ReadFileIn(BaseModel):
    path: str = Field(description="Repo-relative path.")
    start: int = Field(ge=1, description="First line (1-based).")
    end: int | None = Field(description="Last line (max 400 lines per call).")


@tool(name="read_file", tier=ToolTier.read, input_model=ReadFileIn,
      description="Read a file from the CollectPro repo (main branch), up to 400 numbered lines per call.")
def read_file(ctx: ToolContext, inp: ReadFileIn) -> ToolResult:
    try:
        text = _repo(ctx).read_file(inp.path, inp.start, inp.end)
    except (PathOutsideRepo, FileNotFoundError) as exc:
        raise ToolError(str(exc)) from exc
    first_line = text.split("\n", 1)[0]
    ev = _evidence(ctx, EvidenceKind.code, f"Read {first_line.lstrip('# ')}", {"path": inp.path, "start": inp.start,
                                                                              "end": inp.end})
    return ToolResult(content=text, evidence_id=ev.id)


class ListFilesIn(BaseModel):
    path_glob: str | None = Field(description="e.g. 'collectpro/**/*.py'; null = all files.")


@tool(name="list_files", tier=ToolTier.read, input_model=ListFilesIn,
      description="List tracked files in the CollectPro repo.")
def list_files(ctx: ToolContext, inp: ListFilesIn) -> ToolResult:
    return ToolResult(content={"files": _repo(ctx).list_files(inp.path_glob)})


class GitLogIn(BaseModel):
    path: str | None = Field(description="Limit to a path; null = whole repo.")
    n: int = Field(ge=1, le=100, description="Number of commits (default 20).")


@tool(name="git_log", tier=ToolTier.read, input_model=GitLogIn,
      description="Recent commits (sha, author, date, subject, files), optionally for one path.")
def git_log(ctx: ToolContext, inp: GitLogIn) -> ToolResult:
    commits = _repo(ctx).log(inp.path, inp.n)
    ev = _evidence(ctx, EvidenceKind.code, f"git log {inp.path or '(repo)'}: "
                   + "; ".join(f"{c['short']} {c['date'][:10]} {c['subject'][:60]}" for c in commits[:5]),
                   {"path": inp.path, "commits": commits})
    return ToolResult(content={"commits": commits, "evidence_id": str(ev.id)}, evidence_id=ev.id)


class GitBlameIn(BaseModel):
    path: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)


@tool(name="git_blame", tier=ToolTier.read, input_model=GitBlameIn,
      description="Blame a line range: which commit/author last changed each line.")
def git_blame(ctx: ToolContext, inp: GitBlameIn) -> ToolResult:
    try:
        rows = _repo(ctx).blame(inp.path, inp.start, inp.end)
    except PathOutsideRepo as exc:
        raise ToolError(str(exc)) from exc
    commits = sorted({(r.get("short"), r.get("summary")) for r in rows if r.get("short")})
    ev = _evidence(ctx, EvidenceKind.code, f"git blame {inp.path}:{inp.start}-{inp.end}: commits "
                   + "; ".join(f"{s} {m}" for s, m in commits[:5]), {"path": inp.path, "rows": rows})
    return ToolResult(content={"lines": rows, "evidence_id": str(ev.id)}, evidence_id=ev.id)


class GitShowIn(BaseModel):
    sha: str = Field(description="Commit id (≥ 6 hex chars).")
    path: str | None = Field(description="Limit the diff to one path.")


@tool(name="git_show", tier=ToolTier.read, input_model=GitShowIn,
      description="Show a commit's message, stat and diff.")
def git_show(ctx: ToolContext, inp: GitShowIn) -> ToolResult:
    try:
        text = _repo(ctx).show(inp.sha, inp.path)
    except (PathOutsideRepo, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    head = " ".join(text.split("\n", 6)[:5])[:300]
    ev = _evidence(ctx, EvidenceKind.code, f"git show {inp.sha[:10]}: {head}", {"sha": inp.sha, "path": inp.path,
                                                                                "diff": text})
    return ToolResult(content=text, evidence_id=ev.id)
