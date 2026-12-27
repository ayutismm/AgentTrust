"""FastAPI application factory for AgentTrust."""

from __future__ import annotations

import logging
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.auth import SessionManager
from app.config import PROJECT_ROOT, Settings, redact_text
from app.controls import recover_on_startup
from app.db import Database
from app.errors import register_exception_handlers
from app.events import ws_router
from app.identity import KeyStore
from app.registry import sync_key_availability
from app.reputation import apply_completion_rewards_in_tx, apply_wrong_contribution_penalty_in_tx
from app.seed import NORMAL_SCOPE

logger = logging.getLogger("agenttrust")


def create_app(
    settings: Settings | None = None,
    *,
    announce_code: bool = True,
    auto_recover: bool = True,
    clock_fn: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create and configure a single-process AgentTrust FastAPI application."""
    cfg = settings or Settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    operator_code = cfg.resolve_operator_code()
    db = Database(cfg.resolved_database_url)
    db.init_schema()
    keystore = KeyStore(cfg.resolved_key_dir)
    session_manager = SessionManager(cfg, operator_code)
    runtime_secrets = cfg.secret_sentinels(extra=[operator_code])

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if auto_recover:
            recover_on_startup(db)
            sync_key_availability(db, keystore, scope_id=NORMAL_SCOPE)
        if announce_code:
            # Print one-time startup operator code privately to stdout only (never logged or returned by API).
            print(
                "\n"
                "============================================================\n"
                "AgentTrust Local Server Ready (127.0.0.1)\n"
                f"Mode: {cfg.app_mode} | Live available: {cfg.live_available}\n"
                f"Operator Access Code (keep private): {operator_code}\n"
                "============================================================\n",
                flush=True,
            )
        yield
        db.dispose()

    app = FastAPI(
        title="AgentTrust API",
        version="1.0.0",
        description="Local verifiable social network for autonomous AI agents (synthetic demo).",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.keystore = keystore
    app.state.session_manager = session_manager
    app.state.runtime_secrets = runtime_secrets
    app.state.clock_fn = clock_fn or (lambda: datetime.now(timezone.utc))
    app.state.active_tasks = {}  # task_id -> asyncio.Task
    app.state.model_adapter_factory = None  # injectable test hook
    app.state.on_completion_tx = apply_completion_rewards_in_tx
    app.state.on_rejection_tx = apply_wrong_contribution_penalty_in_tx

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > cfg.max_request_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": f"Request body exceeds limit of {cfg.max_request_bytes} bytes.",
                            "request_id": request_id,
                            "retryable": False,
                            "field_errors": {},
                        },
                    )
            except ValueError:
                pass

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else response.headers.get("Cache-Control", "no-cache")
        logger.debug("%s %s -> %s [%s]", request.method, redact_text(request.url.path, runtime_secrets), response.status_code, request_id)
        return response

    register_exception_handlers(app)
    app.include_router(api_router)
    app.include_router(ws_router)

    # Serve compiled React SPA if present (production/demo mode).
    dist_dir = Path(PROJECT_ROOT) / "frontend" / "dist"
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith("api/") or full_path.startswith("ws/") or full_path in {"docs", "redoc", "openapi.json"}:
                return JSONResponse(status_code=404, content={"code": "NOT_FOUND", "message": "Route not found."})
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and dist_dir.resolve() in candidate.parents:
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


_RUNNING_PYTEST = "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))
app = create_app(announce_code=True) if (__name__ != "__main__" and not _RUNNING_PYTEST) else None
