"""FastAPI app factory. Routers are registered here (extension point: one line per router)."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from resolve.core.case_state import IllegalTransition
from resolve.core.db import engine
from resolve.core.logging import configure_logging
from resolve.core.policy import ProductionWriteForbidden
from resolve.core.tracing import init_tracing

API_PREFIX = "/api"


def create_app() -> FastAPI:
    configure_logging()
    init_tracing("resolve-api")
    app = FastAPI(
        title="Resolve API",
        version="0.1.0",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://localhost:8080"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(IllegalTransition)
    async def _illegal(_req, exc: IllegalTransition):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ProductionWriteForbidden)
    async def _prod(_req, exc: ProductionWriteForbidden):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.get(f"{API_PREFIX}/health", tags=["health"])
    def health() -> dict:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(503, f"database unavailable: {exc.__class__.__name__}") from exc
        return {"status": "ok"}

    from resolve.api.routers import approvals, audit, auth, cases, events, knowledge, messages, users

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(users.router, prefix=API_PREFIX)
    app.include_router(cases.router, prefix=API_PREFIX)
    app.include_router(messages.router, prefix=API_PREFIX)
    app.include_router(events.router, prefix=API_PREFIX)
    app.include_router(audit.router, prefix=API_PREFIX)
    app.include_router(approvals.router, prefix=API_PREFIX)
    app.include_router(knowledge.router, prefix=API_PREFIX)
    # Session 2
    from resolve.api.routers import classification, investigation, understanding, usage

    app.include_router(understanding.router, prefix=API_PREFIX)
    app.include_router(classification.router, prefix=API_PREFIX)
    app.include_router(investigation.router, prefix=API_PREFIX)
    app.include_router(usage.router, prefix=API_PREFIX)
    # Session 3
    from resolve.api.routers import feedback, followups, notifications, prd, tickets

    app.include_router(prd.router, prefix=API_PREFIX)
    app.include_router(tickets.router, prefix=API_PREFIX)
    app.include_router(notifications.router, prefix=API_PREFIX)
    app.include_router(feedback.router, prefix=API_PREFIX)
    app.include_router(followups.router, prefix=API_PREFIX)
    # Session 4
    from resolve.api.routers import metrics

    app.include_router(metrics.router, prefix=API_PREFIX)
    return app


app = create_app()
