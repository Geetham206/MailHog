"""Layer 3 fixtures: a dedicated API container (`resolve-api-test`) on the compose network, running the
working-tree backend against the isolated `resolve_test` database. No worker runs on the test DB, so jobs
enqueued by the API stay queued and can be asserted; no LLM key is given to the test API."""

from __future__ import annotations

import os
import time
import uuid

import docker
import httpx
import pytest
from sqlalchemy import create_engine, text

NAME = "resolve-api-test"
HOST_REPO = os.environ.get("HOST_REPO", "C:/project")
BASE = f"http://{NAME}:8000/api"
PASSWORD = os.environ.get("SEED_USER_PASSWORD", "resolve-dev-pass")
EMAILS = {
    "requester": "requester@resolve.local", "requester2": "requester2@resolve.local",
    "ops_manager": "opshead@resolve.local", "product_manager": "pm@resolve.local",
    "engineer": "engineer@resolve.local", "eng_lead": "englead@resolve.local",
    "compliance_officer": "compliance@resolve.local", "admin": "admin@resolve.local",
}


def _env() -> dict:
    keep = ("JWT_SECRET", "SEED_USER_PASSWORD", "COLLECTPRO_DATABASE_URL", "COLLECTPRO_DATABASE_URL_RO",
            "COLLECTPRO_BASE_URL", "COLLECTPRO_ADMIN_TOKEN", "COLLECTPRO_LOG_DIR", "GITEA_URL", "GITEA_REPO",
            "GITEA_TOKEN_FILE", "EMBEDDING_MODEL", "AGENT_MAX_STEPS_PER_JOB", "AGENT_MAX_FIX_ATTEMPTS",
            "CASE_COST_BUDGET_USD", "SMTP_HOST", "SMTP_PORT", "LLM_MODEL", "WORKSPACES_DIR")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"DATABASE_URL": os.environ["TEST_DATABASE_URL"], "ANTHROPIC_API_KEY": "",
                "POLICY_FILE": "/app/infra/policy.yaml", "KNOWLEDGE_DIR": "/app/knowledge"})
    return env


@pytest.fixture(scope="session")
def api_base():
    client = docker.from_env()
    try:
        client.containers.get(NAME).remove(force=True)
    except docker.errors.NotFound:
        pass
    c = client.containers.run(
        "resolve-backend:latest", name=NAME, detach=True, network="resolve_default", environment=_env(),
        command=["uvicorn", "resolve.api.main:app", "--host", "0.0.0.0", "--port", "8000"],
        volumes={f"{HOST_REPO}/backend": {"bind": "/app/backend", "mode": "ro"},
                 f"{HOST_REPO}/infra/policy.yaml": {"bind": "/app/infra/policy.yaml", "mode": "ro"},
                 "resolve_secrets": {"bind": "/data/secrets", "mode": "ro"},
                 "resolve_collectpro_logs": {"bind": "/data/collectpro/logs", "mode": "ro"}})
    deadline = time.time() + 90
    while True:
        try:
            if httpx.get(f"{BASE}/health", timeout=2).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if time.time() > deadline:
            logs = c.logs().decode()[-3000:]
            c.remove(force=True)
            raise RuntimeError(f"test API did not start:\n{logs}")
        time.sleep(1)
    yield BASE
    if os.environ.get("KEEP_TEST_API") != "1":
        c.remove(force=True)


@pytest.fixture(scope="session")
def tokens(api_base) -> dict[str, str]:
    out = {}
    for role, email in EMAILS.items():
        r = httpx.post(f"{api_base}/auth/login", json={"email": email, "password": PASSWORD}, timeout=20)
        r.raise_for_status()
        out[role] = r.json()["access_token"]
    return out


@pytest.fixture(scope="session")
def http(api_base, tokens):
    def call(method: str, path: str, role: str | None = None, **kw) -> httpx.Response:
        headers = kw.pop("headers", {})
        if role:
            headers["Authorization"] = f"Bearer {tokens[role]}"
        return httpx.request(method, f"{api_base}{path}", headers=headers, timeout=30, **kw)

    return call


@pytest.fixture(scope="session")
def testdb():
    eng = create_engine(os.environ["TEST_DATABASE_URL"])
    yield eng
    eng.dispose()


@pytest.fixture
def new_case(http):
    def make(role: str = "requester", text_: str | None = None) -> dict:
        r = http("POST", "/cases", role, json={"text": text_ or f"Integration case {uuid.uuid4().hex[:8]}"})
        assert r.status_code in (200, 201), r.text
        return r.json()

    return make


def q(testdb, sql: str, **params):
    with testdb.connect() as c:
        return c.execute(text(sql), params).all()
