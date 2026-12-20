"""Kitchen app: FastAPI (/health) + MCP-сервер на /mcp (см. mcp_server.py)."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .api import router
from .mcp_server import mcp, mcp_gateway

STATIC = Path(__file__).resolve().parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.migrate()
    async with mcp.session_manager.run():
        yield


api = FastAPI(title="Kitchen", version="0.3.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@api.get("/health")
def health():
    conn = db.connect()
    try:
        conn.execute("SELECT 1").fetchone()
        migrations = [r["name"] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
    finally:
        conn.close()
    return {"status": "ok", "migrations": migrations}


api.include_router(router)


@api.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)


@api.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers=NO_CACHE)


@api.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json", headers=NO_CACHE)


api.mount("/static", StaticFiles(directory=STATIC), name="static")


async def app(scope, receive, send):
    """Корневое ASGI-приложение: /mcp и /mcp/... → MCP, остальное → FastAPI."""
    if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
        await mcp_gateway(scope, receive, send)
    else:
        await api(scope, receive, send)
