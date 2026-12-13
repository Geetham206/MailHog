"""Shared pytest configuration for the testing phase.

Tests run inside the `resolve-tests` image (see `scripts/test.ps1`), with the repo mounted at /src, on the
compose network so `postgres`, `gitea`, `collectpro`, `api` resolve by name.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Point the platform code at the isolated test DB before anything imports resolve.core.db.
# The live DB stays reachable as LIVE_DATABASE_URL (Layer 1 checks the live knowledge base).
os.environ.setdefault("LIVE_DATABASE_URL", os.environ.get("DATABASE_URL", ""))
if os.environ.get("TEST_DATABASE_URL") and os.environ.get("USE_LIVE_DB") != "1":
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

# Tests mock the Claude SDK; keep them on that path whatever provider infra/.env selects.
os.environ["LLM_MODEL"] = "claude-opus-5-5"

REPO = Path(os.environ.get("REPO_ROOT", "/src"))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO
