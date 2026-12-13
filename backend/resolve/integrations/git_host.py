"""GitHostAdapter (CONTRACTS §5.2, Session 2): Gitea pull requests.

`open_pull_request` is idempotent per branch (an existing PR for the head branch is returned).
`get_pull_request` lets Session 3 track delivery. There is no merge function, by design: merging is
a human decision made in Gitea.
"""

from __future__ import annotations

import httpx

from resolve.core.settings import get_settings
from resolve.integrations.gitutil import read_token
from resolve.integrations.workspace import BRANCH_PREFIX


class GitHostError(RuntimeError):
    pass


def _pr_out(pr: dict) -> dict:
    return {
        "number": pr["number"],
        "url": pr.get("html_url") or pr.get("url"),
        "state": pr.get("state"),
        "merged": bool(pr.get("merged")),
        "merged_at": pr.get("merged_at"),
        "head": (pr.get("head") or {}).get("ref"),
        "base": (pr.get("base") or {}).get("ref"),
    }


class GiteaGitHost:
    def __init__(self, timeout_s: float = 20.0):
        s = get_settings()
        self.base = s.gitea_url.rstrip("/") + "/api/v1"
        self.owner, self.repo = s.gitea_repo.split("/", 1)
        self.timeout_s = timeout_s

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base, timeout=self.timeout_s,
                            headers={"Authorization": f"token {read_token()}", "Accept": "application/json"})

    def _find_by_head(self, client: httpx.Client, branch: str) -> dict | None:
        for page in range(1, 20):
            r = client.get(f"/repos/{self.owner}/{self.repo}/pulls",
                           params={"state": "all", "page": page, "limit": 50})
            r.raise_for_status()
            items = r.json() or []
            for pr in items:
                if (pr.get("head") or {}).get("ref") == branch:
                    return pr
            if len(items) < 50:
                return None
        return None

    def open_pull_request(self, *, branch: str, title: str, body: str) -> dict:
        if not branch.startswith(BRANCH_PREFIX):
            raise GitHostError(f"PRs are only opened from {BRANCH_PREFIX}* branches")
        with self._client() as client:
            existing = self._find_by_head(client, branch)
            if existing is not None and existing.get("state") == "open":
                return {**_pr_out(existing), "existing": True}
            r = client.post(f"/repos/{self.owner}/{self.repo}/pulls",
                            json={"head": branch, "base": "main", "title": title[:250], "body": body})
            if r.status_code == 409:  # raced with another opener
                found = self._find_by_head(client, branch)
                if found is not None:
                    return {**_pr_out(found), "existing": True}
            if r.status_code >= 400:
                raise GitHostError(f"Gitea refused the PR ({r.status_code}): {r.text[:500]}")
            return {**_pr_out(r.json()), "existing": False}

    def get_pull_request(self, number: int) -> dict:
        with self._client() as client:
            r = client.get(f"/repos/{self.owner}/{self.repo}/pulls/{int(number)}")
            if r.status_code == 404:
                raise GitHostError(f"PR #{number} not found")
            r.raise_for_status()
            return _pr_out(r.json())
