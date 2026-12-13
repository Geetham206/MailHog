"""WorkspaceAdapter (CONTRACTS §5.2, Session 2): one git worktree per fix attempt.

    create(case_id, attempt_no) → git worktree add /workspaces/<case_number>/attempt-<n>
                                   -b resolve/case-<number>-attempt-<n> origin/main

Writes are confined to the worktree (no absolute paths, no `..`, nothing under `.git/`).
`push()` only pushes the attempt's own `resolve/...` branch to Gitea — never `main`, never a merge.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from resolve.core.db import session_scope
from resolve.core.models import Case
from resolve.core.settings import get_settings
from resolve.integrations.code_repo import PathOutsideRepo, _lock, ensure_mirror, safe_rel
from resolve.integrations.gitutil import GitError, git

MAX_FILE_BYTES = 400_000
BRANCH_PREFIX = "resolve/"


@dataclass
class Workspace:
    case_id: UUID
    case_number: int
    attempt_no: int
    branch: str
    path: Path
    base_sha: str
    meta: dict = field(default_factory=dict)

    # -- files
    def _target(self, rel_path: str) -> Path:
        rel = safe_rel(rel_path)
        target = (self.path / rel).resolve()
        root = self.path.resolve()
        if root not in target.parents:
            raise PathOutsideRepo(f"path escapes the worktree: {rel_path!r}")
        return target

    def write_file(self, rel_path: str, content: str) -> dict:
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"file too large ({len(data)} bytes > {MAX_FILE_BYTES})")
        target = self._target(rel_path)
        existed = target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"path": safe_rel(rel_path), "bytes": len(data), "created": not existed}

    def read_file(self, rel_path: str) -> str:
        return self._target(rel_path).read_text(encoding="utf-8", errors="replace")

    # -- git
    def diff(self, max_chars: int = 60000) -> str:
        git(self.path, "add", "-A")
        out = git(self.path, "diff", "--cached", self.base_sha)
        return out if len(out) <= max_chars else out[:max_chars] + "\n… (diff truncated)"

    def diff_stat(self) -> str:
        git(self.path, "add", "-A")
        return git(self.path, "diff", "--cached", "--stat", self.base_sha)

    def commit(self, message: str) -> str:
        git(self.path, "add", "-A")
        status = git(self.path, "status", "--porcelain")
        if status.strip():
            git(self.path, "commit", "-q", "-m", message)
        return git(self.path, "rev-parse", "HEAD").strip()

    def push(self) -> dict:
        if not self.branch.startswith(BRANCH_PREFIX) or self.branch in ("main", "master"):
            raise GitError(f"refusing to push branch {self.branch!r}: only {BRANCH_PREFIX}* branches are pushed")
        git(self.path, "push", "-q", "origin", f"HEAD:refs/heads/{self.branch}", auth=True)
        return {"branch": self.branch, "sha": git(self.path, "rev-parse", "HEAD").strip()}


def branch_name(case_number: int, attempt_no: int) -> str:
    return f"{BRANCH_PREFIX}case-{case_number}-attempt-{attempt_no}"


def worktree_path(case_number: int, attempt_no: int) -> Path:
    return Path(get_settings().workspaces_dir) / str(case_number) / f"attempt-{attempt_no}"


class GitWorkspaceAdapter:
    def _case_number(self, case_id: UUID) -> int:
        with session_scope() as db:
            case = db.get(Case, case_id)
            if case is None:
                raise ValueError(f"case {case_id} not found")
            return case.number

    def create(self, case_id: UUID, attempt_no: int) -> Workspace:
        number = self._case_number(case_id)
        mirror = ensure_mirror(force_fetch=True)
        path = worktree_path(number, attempt_no)
        branch = branch_name(number, attempt_no)
        with _lock:
            if path.exists():  # a crashed earlier run of the same attempt: start it clean
                git(mirror, "worktree", "remove", "--force", str(path), check=False)
                shutil.rmtree(path, ignore_errors=True)
            git(mirror, "worktree", "prune", check=False)
            git(mirror, "branch", "-D", branch, check=False)
            path.parent.mkdir(parents=True, exist_ok=True)
            git(mirror, "worktree", "add", "-q", "-b", branch, str(path), "origin/main")
        base = git(path, "rev-parse", "HEAD").strip()
        return Workspace(case_id=case_id, case_number=number, attempt_no=attempt_no, branch=branch, path=path,
                         base_sha=base)

    def open(self, case_id: UUID, attempt_no: int) -> Workspace:
        """Re-attach to an existing attempt worktree (e.g. after a checkpoint resume)."""
        number = self._case_number(case_id)
        path = worktree_path(number, attempt_no)
        if not (path / ".git").exists():
            raise FileNotFoundError(f"worktree for attempt {attempt_no} does not exist; start a new attempt")
        base = git(path, "merge-base", "HEAD", "origin/main").strip()
        return Workspace(case_id=case_id, case_number=number, attempt_no=attempt_no,
                         branch=branch_name(number, attempt_no), path=path, base_sha=base)
