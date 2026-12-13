"""Eval stack: a dedicated worker container (`resolve-eval-worker`) running the working-tree backend with the
real Claude API against the isolated `resolve_test` database. The eval runner drives cases through the same
code paths the API uses (demo loaders) and reads results from the test DB. Suite-specific env overrides (step
limit, per-case budget) are applied by restarting the worker."""

from __future__ import annotations

import os
import time

import docker

NAME = "resolve-eval-worker"
HOST_REPO = os.environ.get("HOST_REPO", "C:/project")
PASS_ENV = ("ANTHROPIC_API_KEY", "LLM_MODEL", "JWT_SECRET", "SEED_USER_PASSWORD", "COLLECTPRO_DATABASE_URL",
            "COLLECTPRO_DATABASE_URL_RO", "COLLECTPRO_BASE_URL", "COLLECTPRO_ADMIN_TOKEN", "COLLECTPRO_LOG_DIR",
            "GITEA_URL", "GITEA_ADMIN_USER", "GITEA_ADMIN_PASSWORD", "GITEA_TOKEN_FILE", "GITEA_REPO",
            "WORKSPACES_DIR", "WORKSPACES_VOLUME", "TEST_RUNNER_IMAGE", "TEST_RUNNER_TIMEOUT_S", "SMTP_HOST",
            "SMTP_PORT", "EMBEDDING_MODEL", "AGENT_MAX_STEPS_PER_JOB", "AGENT_MAX_FIX_ATTEMPTS",
            "CASE_COST_BUDGET_USD")


def worker_env(overrides: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env.update({"DATABASE_URL": os.environ["TEST_DATABASE_URL"], "POLICY_FILE": "/app/infra/policy.yaml",
                "KNOWLEDGE_DIR": "/app/knowledge", "COLLECTPRO_SOURCE_DIR": "/app/sandbox/collectpro",
                "WORKER_CONCURRENCY": "4", "SCHEDULER_TICK_SECONDS": "30", "PUBLIC_WEB_URL": "http://localhost:8080"})
    env.update({k: str(v) for k, v in (overrides or {}).items()})
    return env


def start(overrides: dict | None = None) -> None:
    client = docker.from_env()
    stop()
    client.containers.run(
        "resolve-backend:latest", name=NAME, detach=True, network="resolve_default", environment=worker_env(overrides),
        command=["python", "-m", "resolve.worker.main"],
        volumes={f"{HOST_REPO}/backend": {"bind": "/app/backend", "mode": "ro"},
                 f"{HOST_REPO}/infra/policy.yaml": {"bind": "/app/infra/policy.yaml", "mode": "ro"},
                 "/var/run/docker.sock": {"bind": "/var/run/docker.sock", "mode": "rw"},
                 "resolve_workspaces": {"bind": "/workspaces", "mode": "rw"},
                 "resolve_secrets": {"bind": "/data/secrets", "mode": "rw"},
                 "resolve_collectpro_logs": {"bind": "/data/collectpro/logs", "mode": "ro"}})
    time.sleep(8)
    c = client.containers.get(NAME)
    c.reload()
    if c.status != "running":
        raise RuntimeError("eval worker failed to start:\n" + c.logs().decode()[-3000:])


def stop() -> None:
    client = docker.from_env()
    try:
        client.containers.get(NAME).remove(force=True)
    except docker.errors.NotFound:
        pass


def logs(tail: int = 200) -> str:
    try:
        return docker.from_env().containers.get(NAME).logs(tail=tail).decode(errors="replace")
    except docker.errors.NotFound:
        return ""
