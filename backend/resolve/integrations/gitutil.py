"""Shared git helpers for the code repo, workspace and git host adapters (Session 2).

The Gitea bot token is never written into git config: every networked git command gets it as a
one-off `http.extraHeader` (Basic auth with the token as password, which Gitea accepts).
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

from resolve.core.settings import get_settings

GIT_TIMEOUT_S = 120


class GitError(RuntimeError):
    pass


def read_token() -> str:
    path = Path(get_settings().gitea_token_file)
    if not path.exists():
        raise GitError(f"Gitea token file not found at {path} (did bootstrap run?)")
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise GitError("Gitea token file is empty")
    return token


def repo_url() -> str:
    s = get_settings()
    return f"{s.gitea_url.rstrip('/')}/{s.gitea_repo}.git"


def auth_args() -> list[str]:
    s = get_settings()
    raw = f"{s.gitea_bot_user}:{read_token()}".encode()
    return ["-c", f"http.extraHeader=Authorization: Basic {base64.b64encode(raw).decode()}"]


def git(cwd: Path | str | None, *args: str, auth: bool = False, timeout: int = GIT_TIMEOUT_S, check: bool = True) -> str:
    cmd = ["git", *(auth_args() if auth else []), *args]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {args[0]} timed out after {timeout}s") from exc
    if check and res.returncode != 0:
        # never echo the auth header back
        raise GitError(f"git {' '.join(args[:3])} failed: {res.stderr.strip()[:1500]}")
    return res.stdout
