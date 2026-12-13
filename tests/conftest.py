"""Shared pytest configuration for the testing phase.

Tests run inside the `resolve-tests` image (see `scripts/test.ps1`), with the repo mounted at /src, on the
compose network so `postgres`, `gitea`, `collectpro`, `api` resolve by name.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO = Path(os.environ.get("REPO_ROOT", "/src"))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO
