from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings

from backend.config import ROOT, get_settings
from backend.db import Base, get_engine, get_session_factory
from backend.mcp_app import build_mcp
from backend.migrate import ensure_schema
from backend.models import *  # noqa: F401,F403
from backend.routers import admin, approvals, auth, automation, gmail_oauth, health, inbox, integrations, oauth, ops, public, submissions, test_mode
from backend.seed import seed_if_needed
from backend.services.automation import ensure_defaults, scheduler_loop
from backend.services.gmail_monitor import acquire_monitor_lock, release_monitor_lock

STATIC = Path(__file__).resolve().parent / "static"


def _transport_security() -> TransportSecuritySettings:
    settings = get_settings()
    hosts = [
        "127.0.0.1",
        "127.0.0.1:*",
        "localhost",
        "localhost:*",
        "[::1]",
        "[::1]:*",
        "testserver",
        "testserver:*",
    ]
    origins = [
        "http://127.0.0.1",
        "http://127.0.0.1:*",
        "http://localhost",
        "http://localhost:*",
        "http://testserver",
        "https://chatgpt.com",
        "https://chat.openai.com",
    ]
    parsed = urlparse(settings.icfcma_public_base_url)
    if parsed.hostname:
        hosts.extend([parsed.hostname, f"{parsed.hostname}:*"])
        if parsed.scheme and parsed.hostname:
            origins.append(f"{parsed.scheme}://{parsed.hostname}")
            origins.append(f"{parsed.scheme}://{parsed.hostname}:*")
    extra = [item.strip() for item in settings.icfcma_allowed_hosts.split(",") if item.strip()]
    hosts.extend(extra)
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)


def create_app() -> FastAPI:
    mcp = build_mcp()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        settings = get_settings()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        engine = get_engine()
        Base.metadata.create_all(engine)
        ensure_schema(engine)
        db = get_session_factory()()
        try:
            seed_if_needed(db)
            ensure_defaults(db)
        finally:
            db.close()
        stop = asyncio.Event()
        scheduler_task = None
        monitor_locked = False
        if os.environ.get("ICFCMA_DISABLE_SCHEDULER") != "1":
            monitor_locked = acquire_monitor_lock()
            scheduler_task = asyncio.create_task(scheduler_loop(stop))
        async with mcp.session_manager.run():
            yield
        stop.set()
        if scheduler_task:
            await scheduler_task
        if monitor_locked:
            release_monitor_lock()

    app = FastAPI(title="ICFCMA 2027", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.include_router(auth.router)
    app.include_router(public.router)
    app.include_router(admin.router)
    app.include_router(submissions.router)
    app.include_router(integrations.router)
    app.include_router(gmail_oauth.router)
    app.include_router(approvals.router)
    app.include_router(automation.router)
    app.include_router(ops.router)
    app.include_router(inbox.router)
    app.include_router(test_mode.router)
    app.include_router(health.router)
    app.include_router(oauth.router)

    @app.get("/api/health")
    def api_health():
        return {"ok": True}

    def _public_file(name: str) -> FileResponse:
        path = ROOT / name
        if not path.exists():
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @app.get("/", response_class=HTMLResponse)
    def home():
        return _public_file("index.html")

    @app.get("/index.html")
    def home_index():
        return _public_file("index.html")

    @app.get("/ar.html")
    def home_ar():
        return _public_file("ar.html")

    @app.get("/style.css")
    def style():
        return _public_file("style.css")

    @app.get("/logo.png")
    def logo():
        return _public_file("logo.png")

    @app.get("/campus.jpg")
    def campus():
        return _public_file("campus.jpg")

    @app.get("/enhance.js")
    def enhance():
        return FileResponse(STATIC / "public" / "enhance.js", headers={"Cache-Control": "no-cache"})

    @app.get("/admin")
    @app.get("/admin/")
    def admin_page():
        return FileResponse(STATIC / "admin" / "index.html")

    @app.get("/portal")
    @app.get("/portal/")
    def portal_page():
        return FileResponse(STATIC / "portal" / "index.html")

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    app.mount(
        "/",
        mcp.streamable_http_app(
            transport_security=_transport_security(),
            stateless_http=True,
            json_response=True,
        ),
    )
    app.state.mcp = mcp
    return app


app = create_app()
