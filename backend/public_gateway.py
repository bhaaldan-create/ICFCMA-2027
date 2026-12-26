from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from backend.public_paths import is_public_path, normalize_public_path

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}
MAX_BODY_BYTES = 2 * 1024 * 1024
ORIGIN_DEFAULT = "http://127.0.0.1:8080"


def origin_base() -> str:
    return os.environ.get("ICFCMA_ORIGIN_URL", ORIGIN_DEFAULT).rstrip("/")


def create_gateway(origin: str | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    target = (origin or origin_base()).rstrip("/")
    owned_client = client is None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.http is None:
            app.state.http = httpx.AsyncClient(timeout=60.0, follow_redirects=False)
        yield
        if owned_client and app.state.http is not None:
            await app.state.http.aclose()

    app = FastAPI(title="ICFCMA public MCP gateway", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.http = client
    app.state.origin = target

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    async def proxy(full_path: str, request: Request) -> Response:
        path = normalize_public_path("/" + full_path if full_path else request.url.path)
        if not path or not is_public_path(path):
            return JSONResponse({"detail": "Not found"}, status_code=404)

        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Payload too large"}, status_code=413)

        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in HOP_BY_HOP
        }
        origin_host = target.split("://", 1)[-1]
        headers["host"] = origin_host
        headers["x-forwarded-host"] = request.headers.get("host", "")
        incoming_proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        headers["x-forwarded-proto"] = incoming_proto
        connecting_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")
        if connecting_ip:
            headers["x-forwarded-for"] = connecting_ip
            headers["cf-connecting-ip"] = connecting_ip

        url = f"{target}{path}"
        if request.url.query:
            url = f"{url}?{request.url.query}"

        http: httpx.AsyncClient = request.app.state.http
        try:
            upstream = await http.request(request.method, url, headers=headers, content=body)
        except httpx.HTTPError:
            return JSONResponse({"detail": "Origin unavailable"}, status_code=502)

        response = Response(content=upstream.content, status_code=upstream.status_code)
        for key, value in upstream.headers.multi_items():
            if key.lower() not in HOP_BY_HOP:
                response.headers.append(key, value)
        return response

    @app.get("/")
    async def root_denied() -> JSONResponse:
        return JSONResponse({"detail": "Not found"}, status_code=404)

    return app


app = create_gateway()
