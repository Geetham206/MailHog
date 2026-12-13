"""CodeRepoAdapter (CONTRACTS §5.2, Session 2): read-only view of GITEA_REPO.

Keeps a clone at `${WORKSPACES_DIR}/_mirror` (fetched from Gitea before use, at most every
FETCH_MIN_INTERVAL_S seconds) whose working tree tracks `origin/main`. The agent only reads from it:
`search` (ripgrep), `read_file` (≤ 400 lines per call), `log`, `blame`, `show`.
Fix attempts get their own git worktrees from this clone (see workspace.py).
"""

from __future__ import annotations

import fnmatch
import subprocess
import threading
import time
from pathlib import Path

from resolve.core.settings import get_settings
from resolve.integrations.gitutil import GitError, git, repo_url

MAX_READ_LINES = 400
FETCH_MIN_INTERVAL_S = 20
EXCLUDES = (".results/", "__pycache__/", ".pytest_cache/", "*.pyc")

_lock = threading.RLock()
_last_fetch = 0.0


class PathOutsideRepo(ValueError):
    pass


def mirror_path() -> Path:
    return Path(get_settings().workspaces_dir) / "_mirror"


def ensure_mirror(force_fetch: bool = False) -> Path:
    """Clone on first use, then fetch + reset the mirror's own checkout to origin/main."""
    global _last_fetch
    path = mirror_path()
    with _lock:
        if not (path / ".git").exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            git(path.parent, "clone", "-q", repo_url(), str(path), auth=True, timeout=300)
            exclude = path / ".git" / "info" / "exclude"
            exclude.parent.mkdir(parents=True, exist_ok=True)
            exclude.write_text("\n".join(EXCLUDES) + "\n", encoding="utf-8")
            _last_fetch = time.monotonic()
        elif force_fetch or time.monotonic() - _last_fetch > FETCH_MIN_INTERVAL_S:
            git(path, "fetch", "-q", "--prune", "origin", auth=True)
            git(path, "checkout", "-q", "--detach", "origin/main")
            git(path, "reset", "-q", "--hard", "origin/main")
            git(path, "worktree", "prune", check=False)
            _last_fetch = time.monotonic()
    return path


def safe_rel(path: str) -> str:
    p = (path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    if not p or p.startswith("/") or ".." in Path(p).parts or p == ".git" or p.startswith(".git/"):
        raise PathOutsideRepo(f"path must be relative to the repo root and stay inside it: {path!r}")
    return p


class GitCodeRepoAdapter:
    def _root(self) -> Path:
        return ensure_mirror()

    def search(self, pattern: str, *, path_glob: str | None = None, max_hits: int = 50) -> list[dict]:
        root = self._root()
        max_hits = max(1, min(int(max_hits), 200))
        cmd = ["rg", "--line-number", "--no-heading", "--color", "never", "--max-columns", "300",
               "--max-count", "20", "-g", "!.git", "-g", "!.results"]
        if path_glob:
            cmd += ["-g", path_glob]
        cmd += ["-e", pattern, "."]
        res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=60)
        if res.returncode not in (0, 1):
            raise GitError(f"ripgrep failed: {res.stderr.strip()[:500]}")
        hits: list[dict] = []
        for line in res.stdout.splitlines():
            parts = line.split(":", 2)
            if len(parts) < 3 or not parts[1].isdigit():
                continue
            hits.append({"path": parts[0].removeprefix("./"), "line": int(parts[1]), "text": parts[2].strip()})
            if len(hits) >= max_hits:
                break
        return hits

    def read_file(self, path: str, start: int = 1, end: int | None = None) -> str:
        root = self._root()
        rel = safe_rel(path)
        target = (root / rel).resolve()
        if root.resolve() not in target.parents:
            raise PathOutsideRepo(f"path escapes the repo: {path!r}")
        if not target.is_file():
            raise FileNotFoundError(f"no such file in repo: {rel}")
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(start or 1))
        end = len(lines) if end is None else min(int(end), len(lines))
        end = min(end, start + MAX_READ_LINES - 1)
        body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1)) if lines else ""
        more = f"\n… ({len(lines) - end} more lines; read again with start={end + 1})" if end < len(lines) else ""
        return f"# {rel} (lines {start}-{end} of {len(lines)})\n{body}{more}"

    def list_files(self, path_glob: str | None = None, limit: int = 300) -> list[str]:
        root = self._root()
        files = git(root, "ls-files").splitlines()
        if path_glob:
            files = [f for f in files if fnmatch.fnmatch(f, path_glob)]
        return files[:limit]

    def log(self, path: str | None = None, n: int = 20) -> list[dict]:
        root = self._root()
        n = max(1, min(int(n), 100))
        args = ["log", f"-n{n}", "--date=iso-strict", "--name-only", "--format=\x1e%H\x1f%an\x1f%ad\x1f%s"]
        if path:
            args += ["--", safe_rel(path)]
        out = git(root, *args)
        commits = []
        for rec in out.split("\x1e"):
            rec = rec.strip("\n")
            if not rec:
                continue
            head, _, files = rec.partition("\n")
            sha, author, date, subject = (head.split("\x1f") + ["", "", "", ""])[:4]
            commits.append({"sha": sha, "short": sha[:8], "author": author, "date": date, "subject": subject,
                            "files": [f for f in files.splitlines() if f.strip()]})
        return commits

    def blame(self, path: str, start: int, end: int) -> list[dict]:
        root = self._root()
        rel = safe_rel(path)
        start = max(1, int(start))
        end = max(start, min(int(end), start + MAX_READ_LINES - 1))
        out = git(root, "blame", "--line-porcelain", "-L", f"{start},{end}", "--", rel)
        rows: list[dict] = []
        cur: dict = {}
        for line in out.splitlines():
            if line.startswith("\t"):
                cur["text"] = line[1:]
                rows.append(cur)
                cur = {}
            elif not cur:
                parts = line.split()
                cur = {"sha": parts[0], "short": parts[0][:8], "line": int(parts[2]) if len(parts) > 2 else None}
            elif line.startswith("author "):
                cur["author"] = line[len("author "):]
            elif line.startswith("author-time "):
                cur["author_time"] = int(line.split()[1])
            elif line.startswith("summary "):
                cur["summary"] = line[len("summary "):]
        return rows

    def show(self, sha: str, path: str | None = None, max_chars: int = 20000) -> str:
        root = self._root()
        if not sha or not all(c in "0123456789abcdefABCDEF" for c in sha) or len(sha) < 6:
            raise ValueError("sha must be a hex commit id (≥ 6 chars)")
        args = ["show", "--stat", "--patch", "--format=commit %H%nAuthor: %an%nDate: %ad%n%n%s%n%n%b", sha]
        if path:
            args += ["--", safe_rel(path)]
        out = git(root, *args)
        return out if len(out) <= max_chars else out[:max_chars] + "\n… (truncated)"
