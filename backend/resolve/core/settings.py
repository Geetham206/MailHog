"""Application settings: every env var in CONTRACTS §2.1 (plus a few S1 operational extras)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, case_sensitive=False, extra="ignore")

    # --- CONTRACTS §2.1 ---
    anthropic_api_key: str = ""
    gemini_api_key: str = ""  # used when llm_model starts with "gemini"
    llm_model: str = "claude-opus-5-5"
    jwt_secret: str = "dev-only-change-me"
    seed_user_password: str = "resolve-dev-pass"
    database_url: str = "postgresql+psycopg://resolve:resolve@postgres:5432/resolve"
    collectpro_database_url: str = "postgresql+psycopg://collectpro:collectpro@postgres:5432/collectpro"
    collectpro_database_url_ro: str = (
        "postgresql+psycopg://collectpro_ro:collectpro_ro@postgres:5432/collectpro"
    )
    collectpro_base_url: str = "http://collectpro:8100"
    collectpro_admin_token: str = "dev-admin-token"
    collectpro_log_dir: str = "/data/collectpro/logs"
    gitea_url: str = "http://gitea:3000"
    gitea_admin_user: str = "resolve-admin"
    gitea_admin_password: str = "resolve-admin-dev"
    gitea_token_file: str = "/data/secrets/gitea_token"
    gitea_repo: str = "resolve-bot/collectpro"
    workspaces_dir: str = "/workspaces"
    workspaces_volume: str = "resolve_workspaces"
    test_runner_image: str = "collectpro-test:latest"
    test_runner_timeout_s: int = 300
    smtp_host: str = "mailhog"
    smtp_port: int = 1025
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    agent_max_steps_per_job: int = 25
    agent_max_fix_attempts: int = 3
    case_cost_budget_usd: float = 5.00
    scheduler_tick_seconds: int = 60

    # --- S1 operational extras (additive) ---
    policy_file: str = "/app/infra/policy.yaml"
    knowledge_dir: str = "/app/knowledge"
    collectpro_source_dir: str = "/app/sandbox/collectpro"
    fastembed_cache_path: str | None = None
    worker_concurrency: int = 4
    otel_exporter: str = "none"  # none | console | otlp
    log_level: str = "INFO"
    jwt_expiry_hours: int = 12
    gitea_bot_user: str = "resolve-bot"
    gitea_bot_password: str = "resolve-bot-dev-pass"

    # --- S2 operational extras (additive) ---
    public_web_url: str = "http://localhost:8080"  # used for case links in PR bodies / reports

    # --- S4 operational extras (additive) ---
    # JSON object purpose → effort, e.g. {"investigation": "medium", "conversation": "low"}; overrides EFFORT_ROUTES.
    llm_effort_overrides: str = ""
    # Fraction of CASE_COST_BUDGET_USD at which a cost alert notification goes to eng leads (once per case).
    case_cost_alert_fraction: float = 0.8

    @field_validator("*", mode="before")
    @classmethod
    def _strip_inline_comment(cls, v):
        # .env files copied verbatim may carry "value   # comment" — strip it defensively.
        if isinstance(v, str) and " #" in v:
            v = v.split(" #", 1)[0]
        return v.strip() if isinstance(v, str) else v


@lru_cache
def get_settings() -> Settings:
    return Settings()
