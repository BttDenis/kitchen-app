"""Kitchen app: FastAPI (/health) + MCP-сервер на /mcp (см. mcp_server.py)."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import db
from .mcp_server import mcp, mcp_gateway


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.migrate()
    async with mcp.session_manager.run():
        yield


api = FastAPI(title="Kitchen", version="0.2.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@api.get("/health")
def health():
    conn = db.connect()
    try:
        conn.execute("SELECT 1").fetchone()
        migrations = [r["name"] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
    finally:
        conn.close()
    return {"status": "ok", "migrations": migrations}


async def app(scope, receive, send):
    """Корневое ASGI-приложение: /mcp и /mcp/... → MCP, остальное → FastAPI."""
    if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
        await mcp_gateway(scope, receive, send)
    else:
        await api(scope, receive, send)
