# Resolve — Autonomous AI Product & Engineering Agent

> Stub README (Session 1). The final README is written in Session 4.

Resolve turns a free-text complaint into a durable **Case** and works it to a verified outcome.
The platform runs as a docker-compose stack together with **CollectPro**, a fictional
debt-collection sandbox app with realistic seeded issues.

## Prerequisites
- Docker Desktop (or Docker Engine) with Compose v2
- ~6 GB free disk (images + embedding model)
- An Anthropic API key (needed from Session 2 on, for the agent)

## Run
```powershell
copy infra\.env.example infra\.env
docker compose -f infra/docker-compose.yml up --build
```

| Service | URL |
|---|---|
| API (OpenAPI) | http://localhost:8000/api/openapi.json |
| CollectPro | http://localhost:8100/health |
| Gitea | http://localhost:3000 |
| MailHog | http://localhost:8025 |

Seed users are listed in `backend/resolve/seed/users.yaml`; their password is `SEED_USER_PASSWORD`.

See `docs/handoff/` for per-session notes.
